"""Live: one conversation that hears a request while it is typed, reads the code, drafts the edits, and lands them at Enter.

What the experiments (experiments/explore.py, repos.py; CLAUDE.md "The user's typing as the model's own reasoning") left
standing, as something a page can use. No splitting into thoughts, no lanes, no merging: the typed words reach one model
conversation as tool results (the `listen` tool), append-only, so everything before the newest words is a cache read.
  while typing   the model searches and reads, then edits a DRAFT: an overlay kept here, nothing on disk changes
  a pause        ("Enter may be next") the model is shown its draft's diff and makes it complete for what was said
  Enter          the draft is written into the folder at once; if the model had not heard the last words, or had not
                 finished, it gets the whole request and its diff, fixes only what differs, and those edits land as made
A session is one folder and one conversation; after a request lands the next one continues it (the cache stays warm).

    s = open_session(agent, "/path/to/folder")      s.typed("add a ...")  s.typed("add a ... flag", pause=True)
    s.enter("add a ... flag to the cli")             s.poll(after=0)  ->  events

Hosted agent only (agent.AnthropicAgent). What leaves the machine: what is typed, while it is typed, and every file the
model reads. Nothing is run. Served by serve.py under /live/*; used by the VS Code panel and by /chat."""
import os, re, time, uuid, difflib, pathlib, threading, subprocess
import stream as S

MODEL = os.environ.get("LIVE_MODEL", S.MID)
OPTS = {"chunk": 12,            # words that must be new before the model is interrupted with them (a pause or Enter sends fewer)
        "first": 6,             # words before the conversation starts at all
        "confirm": "tail",      # at Enter: "tail" = a turn only if words are unheard or work is unfinished; "always" = always show the diff once more
        "pause_check": True,    # a pause shows the model its draft's diff
        "think_confirm": True,  # False: the turn at Enter runs with thinking off
        "effort": "low",
        "check": ""}            # a command of the user's (their tests or build), run in the folder after a request lands; a failure goes back to the model, twice at most
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target", ".hf", ".ollama", ".playwright", ".repos", ".kev", ".opencode"}
SYSTEM = (
    "You change code in the folder you are given for someone who thinks aloud while they type: no punctuation, fillers, changes of mind. Later words override earlier ones. "
    "They are still typing. What they type reaches you in tool results; the listen tool waits for more. They usually do not say which file: find the code with grep, list_files and read_file. "
    "Work in three stages.\n"
    "1. Find and read the code the request touches. Ask for every search and read you need in ONE turn, as several tool calls at once.\n"
    "2. As soon as a part of the request is clear and you have read the code for it, make that edit with edit_file (write_file for a new file). Edits go into a private draft that they do not see "
    "until they press Enter, so drafting costs nothing and an edit can be changed or undone by another edit when later words change it. Make all the edits you can in one turn. "
    "Draft everything that is settled before they finish; do not wait for the end of the request and do not invent what they have not said. A number or a name they have only just said is often "
    "corrected by their next few words: draft it once they have moved on.\n"
    "2b. A change is not done until what depends on it is done. Before you call listen with nothing left to do, search the whole folder once for everything that depends on what you changed or added "
    "and update it in the draft too: other callers and other copies or variants of the same code; tests that assert the old value or the old text; stubs, mocks and test harnesses that compile or "
    "imitate the file you changed (a function, constant or enum you start using there may need a stub or a definition where that file is built for tests); documentation that states the old value. "
    "Then call listen.\n"
    "3. When they pause, or press Enter, you may be shown the whole request and the diff of your draft. Compare the two: fix only what does not match what they finally said (undo what they took back), "
    "add what is missing. If the draft already matches, do not call any tool.\n"
    "After Enter, end with ONE short plain line saying what you changed (it is shown to them); if they asked a question, answer it there, briefly. Never ask a question back. "
    "Follow the conventions of the code around your edits; use exactly the names, argument orders and values they say; keep everything that exists working.")
P = lambda **k: {"type": "object", "properties": {n: {"type": t} for n, t in k.items()}}
TOOLS = [{"name": "grep", "description": "Search file contents with an extended regular expression. path is a file or folder, default the whole folder. At most 60 matching lines.", "input_schema": {**P(pattern="string", path="string"), "required": ["pattern"]}},
         {"name": "list_files", "description": "List one folder (folders end with /).", "input_schema": P(path="string")},
         {"name": "read_file", "description": "Read a file with line numbers. start and end are line numbers; at most 400 lines a call.", "input_schema": {**P(path="string", start="integer", end="integer"), "required": ["path"]}},
         {"name": "edit_file", "description": "Replace one exact piece of text in a file. old must occur exactly once.", "input_schema": {**P(path="string", old="string", new="string"), "required": ["path", "old", "new"]}},
         {"name": "write_file", "description": "Write a complete file, replacing it if it exists.", "input_schema": {**P(path="string", content="string"), "required": ["path", "content"]}},
         {"name": "listen", "description": "Wait for them to type more and return the new words.", "input_schema": P()}]
words = lambda t: len(t.split())
SESSIONS = {}; IDLE = 900


def open_session(agent, root, model=None, dry=False, **opts):
    if not hasattr(agent, "client"): raise ValueError("live needs a hosted agent (ANTHROPIC_API_KEY in .env)")
    root = pathlib.Path(root).expanduser().resolve()
    if not root.is_dir(): raise ValueError(f"not a folder: {root}")
    s = Session(agent.client, root, model if str(model or "").startswith("claude-") else MODEL, dry, {**OPTS, **{k: v for k, v in opts.items() if k in OPTS}})
    for old in [x for x in SESSIONS.values() if time.time() - x.seen > IDLE]: old.close()   # a page that was closed stops being polled
    SESSIONS[s.id] = s; return s


class Session:
    def __init__(self, client, root, model, dry, o):
        self.id, self.client, self.root, self.model, self.dry, self.o = uuid.uuid4().hex[:12], client, root, model, dry, o
        self.cv = threading.Condition(); self.events = []; self.msgs = []; self.usd = 0.0; self.closed = False; self.git = (root / ".git").exists()
        self.seen = time.time()
        self.last, self.disk, self.note, self.skipped = {}, {}, "", []      # what the last request landed (for undo); what was last written; a line for the model; files not written
        self.crlf = set(); self.over, self.orig = {}, {}                                    # the draft: path -> text (None = deleted); and what was on disk before
        self.reset(); threading.Thread(target=self.run, daemon=True).start()

    def reset(self):
        self.text = self.heard = ""; self.paused = self.entered = self.told = self.live = False; self.checked = None; self.at = self.t_enter = 0.0
        self.turns = self.drafted = self.fixed = self.checks = 0; self.landed = None; self.cost0 = self.usd; self.check_ms = 0

    # ---- what the page calls
    def typed(self, text, pause=False):
        with self.cv:
            if self.entered: return
            if text != self.text: self.at = time.time()
            self.text, self.paused = str(text), bool(pause); self.cv.notify_all()

    def enter(self, text=None):
        with self.cv:
            if self.entered: return
            if text is not None: self.text = str(text)
            self.entered, self.t_enter = True, time.time()
            self.apply(); self.cv.notify_all()                           # the draft lands now; anything after is written through

    def close(self):
        with self.cv: self.closed = True; self.cv.notify_all()
        SESSIONS.pop(self.id, None)

    def poll(self, after=0, wait=20.0):
        end = time.time() + wait; self.seen = end
        with self.cv:
            while len(self.events) <= after and not self.closed and time.time() < end: self.cv.wait(min(1.0, max(0.05, end - time.time())))
            return {"events": self.events[after:], "next": len(self.events), "closed": self.closed}

    def say(self, t, **k):
        with self.cv: self.events.append({"t": t, **k}); self.cv.notify_all()

    # ---- the draft
    def rel(self, p): return str(p.relative_to(self.root))
    def path(self, p):
        q = (self.root / str(p or ".").lstrip("/")).resolve()
        if q != self.root and self.root not in q.parents: raise ValueError("outside the folder")
        return q
    def rd(self, q):                                                     # a file with Windows line ends is shown to the model with plain ones, and written back as it was
        t = q.read_bytes().decode("utf-8", "replace")
        if "\r\n" in t: self.crlf.add(q); t = t.replace("\r\n", "\n")
        return t
    def wr(self, q, text): q.write_bytes((text.replace("\n", "\r\n") if q in self.crlf else text).encode("utf-8"))
    def read(self, q):
        if q in self.over:
            if self.over[q] is None: raise FileNotFoundError(self.rel(q))
            return self.over[q]
        return self.rd(q)

    def put(self, q, text):
        if q not in self.orig: self.orig[q] = self.rd(q) if q.is_file() else None
        before = self.over.get(q, self.orig[q]) or ""; self.over[q] = text
        d = [l for l in difflib.unified_diff(before.split("\n"), text.split("\n"), self.rel(q), self.rel(q), lineterm="", n=2)]
        add = sum(l.startswith("+") and not l.startswith("+++") for l in d); rem = sum(l.startswith("-") and not l.startswith("---") for l in d)
        if self.live: self.write(q); self.fixed += 1; self.landed = time.time()   # after Enter: it lands as it is made
        else: self.drafted += 1
        self.say("edit", path=self.rel(q), add=add, rem=rem, diff="\n".join(d)[:6000], draft=not self.live, new=self.orig[q] is None)

    def write(self, q):
        if self.dry or self.over[q] is None: return
        was = self.disk.get(q, self.orig[q]); now = self.rd(q) if q.is_file() else None
        if now != was and now != self.over[q] and now is not None:        # they edited this file while it was being drafted
            merged = None
            if was is not None:
                import tempfile
                with tempfile.TemporaryDirectory() as t:
                    a, b, c = (pathlib.Path(t) / n for n in ("theirs", "base", "draft")); a.write_text(now); b.write_text(was); c.write_text(self.over[q])
                    r = subprocess.run(["git", "merge-file", "-p", str(a), str(b), str(c)], capture_output=True, text=True)
                    if r.returncode == 0: merged = r.stdout
            if merged is None:
                if self.rel(q) not in self.skipped: self.skipped.append(self.rel(q)); self.events.append({"t": "conflict", "path": self.rel(q)})
                return
            self.over[q] = merged; self.orig[q] = now                     # undo goes back to THEIR version, with their edit in it
            self.events.append({"t": "merged", "path": self.rel(q)})
        q.parent.mkdir(parents=True, exist_ok=True); self.wr(q, self.over[q]); self.disk[q] = self.over[q]

    def apply(self):
        """Enter: the draft becomes the folder. Called with the lock held."""
        self.live = True
        for q in list(self.over):
            if self.over[q] != self.orig[q]: self.write(q)
        self.events.append({"t": "applied", "files": [self.rel(q) for q in self.over]})

    def diff(self):
        out = []
        for q, text in self.over.items():
            if self.orig[q] is None: out.append(f"new file {self.rel(q)}:\n{text}")
            elif text != self.orig[q]: out.append("\n".join(difflib.unified_diff(self.orig[q].split("\n"), text.split("\n"), self.rel(q), self.rel(q), lineterm="", n=2)))
        return "\n".join(out)[:40000] or "(the draft is empty: nothing has been edited yet)"

    # ---- the tools
    def tool(self, name, a):
        t = time.time()
        try:
            if name == "grep":
                where = self.rel(self.path(a.get("path"))) or "."
                cmd = (["git", "grep", "-nIE", "--untracked", "-e", a["pattern"], "--", where] if self.git else
                       ["grep", "-rnIE", *[f"--exclude-dir={x}" for x in SKIP], "-e", a["pattern"], where])
                r = [l[2:] if l.startswith("./") else l for l in subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=60).stdout.splitlines()]
                if self.over:                                            # the draft's files are searched as drafted
                    mine = {self.rel(q) for q in self.over}; r = [l for l in r if l.split(":", 1)[0] not in mine]
                    try:
                        pat = re.compile(a["pattern"])
                        for q, text in self.over.items():
                            if text is not None and (where == "." or self.rel(q).startswith(where)): r += [f"{self.rel(q)}:{i}:{l}" for i, l in enumerate(text.split("\n"), 1) if pat.search(l)]
                    except re.error: pass
                res = "\n".join(x[:220] for x in r[:60]) + (f"\n({len(r) - 60} more lines)" if len(r) > 60 else "") or "no matches"
                self.say("look", tool="grep", arg=a["pattern"] + (f"  in {where}" if where != "." else ""), n=len(r), ms=round((time.time() - t) * 1000))
            elif name == "list_files":
                d = self.path(a.get("path")); names = {x.name + ("/" if x.is_dir() else "") for x in d.iterdir() if x.name != ".git"} | {q.name for q, v in self.over.items() if q.parent == d and v is not None}
                res = "\n".join(sorted(names)[:300]); self.say("look", tool="list", arg=self.rel(d) or ".", n=len(names), ms=round((time.time() - t) * 1000))
            elif name == "read_file":
                q = self.path(a["path"]); lines = self.read(q).split("\n"); s = max(1, int(a.get("start") or 1)); e = min(len(lines), int(a.get("end") or s + 399), s + 399)
                res = "\n".join(f"{i}\t{lines[i - 1]}" for i in range(s, e + 1)) + (f"\n({len(lines)} lines in the file)" if e < len(lines) else "")
                self.say("look", tool="read", arg=self.rel(q) + (f":{s}-{e}" if s > 1 or e < len(lines) else ""), n=e - s + 1, ms=round((time.time() - t) * 1000))
            elif name == "write_file":
                with self.cv: self.put(self.path(a["path"]), str(a["content"]))
                res = "written"
            elif name == "edit_file":
                q = self.path(a["path"]); text = self.read(q); n = text.count(a["old"])
                if n != 1: return f"not done: old occurs {n} times, it must occur exactly once"
                with self.cv: self.put(q, text.replace(a["old"], a["new"]))
                res = "edited"
            else: res = "error: no such tool"
            return res
        except Exception as e:
            return f"error: {type(e).__name__}: {str(e)[:200]}"

    # ---- hearing
    def fresh(self):
        """(new words waiting, was it a rewrite). Lock held."""
        if self.text.startswith(self.heard): return words(self.text[len(self.heard):]), False
        return max(1, words(self.text)), True

    def take(self):
        """The words the model has not heard, as the text of a tool result. Lock held. Whole words only while they type."""
        full = self.text if self.entered or self.paused or self.text[-1:].isspace() else self.text[:max((m.end() for m in re.finditer(r"\s", self.text)), default=0)]
        if not full.strip() and self.heard.strip():                       # they cleared the box: that request is off
            self.over, self.orig, self.disk = {}, {}, {}; self.heard = full; self.events.append({"t": "dropped"})
            return "(They deleted everything they had typed. That request is off and your draft has been discarded: nothing was changed. Call listen.)"
        if full.startswith(self.heard): piece = full[len(self.heard):].strip()
        else: piece = "(They went back and changed what they typed. It now reads, in full:)\n" + full.strip()
        self.heard = full
        if piece: self.events.append({"t": "heard", "n": words(self.heard)})
        return piece

    def ready(self, least):
        n, rewrite = self.fresh()
        if self.entered: return True
        if rewrite: return self.paused or time.time() - self.at > 0.7
        if self.paused and self.text.strip() and (n or (self.o["pause_check"] and self.checked != self.text and self.over)): return True
        return n >= least

    def hear(self, block, least):
        """What to tell the model now, or None. block: wait for it (the listen tool). Returns (text, finished)."""
        with self.cv:
            while block and not self.closed and not self.ready(least): self.cv.wait(0.2)
            if self.closed: return None, True
            if not self.ready(least if block else max(8, least)): return None, False
            n, _ = self.fresh(); piece = self.take()
            if self.entered:
                self.told = True; tail = bool(piece)
                drafted = any(v != self.orig[q] for q, v in self.over.items())   # a question, or nothing drafted yet, always gets its turn
                if not tail and drafted and self.o["confirm"] == "tail" and block: return "(They pressed Enter. Nothing more was typed. Your draft is now in their folder.)", True
                if not tail and drafted and self.checked == self.text and block: return "(They pressed Enter. Nothing changed since you checked the draft. It is now in their folder.)", True
                return (piece + "\n\n" if piece else "") + "(They pressed Enter. That is everything. Your draft is now in their folder; further edits land at once.)\n\nTHE WHOLE REQUEST AS TYPED:\n" + self.text.strip() + \
                       "\n\nYOUR DRAFT:\n" + self.diff() + "\n\nFix only what does not match, add what is missing, in one turn. If it all matches, call no tool.", False
            if self.paused and self.o["pause_check"] and self.over and self.checked != self.text:
                self.checked = self.text
                return (piece + "\n\n" if piece else "") + "(They have paused; Enter may be next.)\n\nTHE REQUEST SO FAR:\n" + self.text.strip() + "\n\nYOUR DRAFT:\n" + self.diff() + \
                       "\n\nMake the draft complete and correct for everything said so far, in one turn, then call listen. If it already is, just call listen.", False
            return piece or "(nothing new yet)", False

    # ---- the conversation
    def call(self, think=True):
        last = self.msgs[-1]; c = last["content"]
        if isinstance(c, list): c[-1] = dict(c[-1], cache_control={"type": "ephemeral"})
        kw = dict(model=self.model, max_tokens=16000, system=[{"type": "text", "text": SYSTEM + f"\nYou are at the top of the folder (its name is {self.root.name}). Every path is relative to it: write kernel/x.c, never {self.root.name}/kernel/x.c.", "cache_control": {"type": "ephemeral"}}], tools=TOOLS, messages=self.msgs,
                  thinking={"type": "adaptive"} if think else {"type": "disabled"}, output_config={"effort": self.o["effort"]})
        t = time.time()
        try:
            with self.client.messages.stream(**kw) as s: r = s.get_final_message()
        except Exception as e:
            if think: raise
            kw["thinking"] = {"type": "adaptive"}                        # the API would not switch thinking off mid-conversation
            self.o["think_confirm"] = True
            with self.client.messages.stream(**kw) as s: r = s.get_final_message()
        if isinstance(c, list): c[-1] = {k: v for k, v in c[-1].items() if k != "cache_control"}
        u = r.usage; usd = S.cost(self.model, u.input_tokens, u.output_tokens, getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0)
        self.usd += usd; self.turns += 1
        self.say("turn", ms=round((time.time() - t) * 1000), usd=round(usd, 5), read=getattr(u, "cache_read_input_tokens", 0) or 0, write=getattr(u, "cache_creation_input_tokens", 0) or 0, fresh=u.input_tokens, out=u.output_tokens)
        self.msgs.append({"role": "assistant", "content": r.content}); return r

    def user(self, blocks):
        """Adds to the conversation as the user; joins a user message that is already last (a listen answered when a request ended)."""
        if self.msgs and self.msgs[-1]["role"] == "user" and isinstance(self.msgs[-1]["content"], list): self.msgs[-1]["content"] += blocks
        else: self.msgs.append({"role": "user", "content": blocks})

    def finish(self, line=""):
        now = time.time()
        with self.cv:                                                    # the done event and the reset are one step: text typed right after is the next request
            changed = [q for q in self.over if self.over[q] != self.orig[q] and self.rel(q) not in self.skipped]
            if not line and changed: line = "Changed " + ", ".join(self.rel(q) for q in changed[:6]) + (f" and {len(changed) - 6} more" if len(changed) > 6 else "") + "."
            if self.skipped: line += f" Not written, because you changed {'it' if len(self.skipped) == 1 else 'them'} meanwhile: " + ", ".join(self.skipped) + "."
            if not self.dry and changed: self.last = {q: (self.orig[q], self.over[q]) for q in changed}
            self.events.append(dict(t="done", text=line, check_ms=self.check_ms, skipped=list(self.skipped), wait_ms=round((now - self.t_enter) * 1000), landed_ms=round((self.landed - self.t_enter) * 1000) if self.landed else 0,
                                    usd=round(self.usd - self.cost0, 4), turns=self.turns, drafted=self.drafted, fixed=self.fixed, files=[self.rel(q) for q in self.over]))
            self.cv.notify_all()
            if not self.dry: self.over, self.orig, self.disk = {}, {}, {} # the folder is the truth now
            self.skipped = []
            self.reset()

    def undo(self):
        """Puts back what the last request changed, file by file, unless a file was changed again since."""
        with self.cv:
            back, kept = [], []
            for q, (old, new) in self.last.items():
                now = self.rd(q) if q.is_file() else None
                if now != new: kept.append(self.rel(q)); continue
                self.wr(q, old) if old is not None else q.unlink()
                back.append(self.rel(q))
            self.last = {}
            if back: self.note = "(They undid your last changes: " + ", ".join(back) + " are back as they were before.)\n"
            self.events.append({"t": "undone", "files": back, "kept": kept}); self.cv.notify_all()
            return {"files": back, "kept": kept}

    def verify(self):
        """After a request landed: run the user's check command. True if it failed and the model was told (the request goes on)."""
        cmd = str(self.o.get("check") or "").strip()
        if not cmd or self.dry or self.checks >= 2 or not any(self.over[q] != self.orig[q] for q in self.over): return False
        self.checks += 1; t = time.time()
        try:
            r = subprocess.run(cmd, shell=True, cwd=self.root, capture_output=True, text=True, timeout=300); ok, out = r.returncode == 0, (r.stdout + r.stderr)[-6000:]
        except subprocess.TimeoutExpired: ok, out = False, "the check did not finish in 5 minutes"
        ms = round((time.time() - t) * 1000); self.check_ms += ms
        self.say("check", cmd=cmd, ok=ok, ms=ms, out=out[-3000:] if not ok else "")
        if ok: return False
        self.user([{"type": "text", "text": f"(Your changes are in their folder. Their check `{cmd}` now fails:)\n{out}\n\n(If your changes caused it, fix it now: find what else depends on what you changed, "
                                            "tests and stubs included, and update it. If it is unrelated to your changes, say so in one line and call no tool.)"}])
        return True

    def run(self):
        while not self.closed:
            try: self.request()
            except Exception as e:
                self.say("error", text=f"{type(e).__name__}: {str(e)[:300]}")
                with self.cv:
                    if self.entered: self.events.append({"t": "done", "text": "", "wait_ms": round((time.time() - self.t_enter) * 1000), "landed_ms": 0, "usd": round(self.usd - self.cost0, 4), "turns": self.turns, "drafted": self.drafted, "fixed": self.fixed, "files": [], "failed": True})
                    self.msgs = []; self.reset(); self.cv.notify_all()   # a broken conversation is not continued
                time.sleep(0.5)

    def request(self):
        """One request, from its first words to the line that says what changed."""
        first, done = self.hear(True, self.o["first"])
        if first is None: return
        self.user([{"type": "text", "text": self.note + "(I am typing a request; this is what I have so far)\n" + first}]); self.note = ""
        if done: return self.finish()                                    # cannot happen on first words, kept for safety
        for _ in range(120):
            if self.closed: return
            r = self.call(think=not (self.told and not self.o["think_confirm"]))
            line = " ".join(b.text for b in r.content if b.type == "text").strip()
            if r.stop_reason != "tool_use":
                if self.told:
                    if self.verify(): continue
                    return self.finish(line)
                self.user([{"type": "text", "text": "(they are still typing: call listen)"}]); continue
            out, listened, ended = [], False, False
            for b in r.content:
                if b.type != "tool_use": continue
                if b.name == "listen":
                    if self.told: text, fin = "(Nothing more. They pressed Enter.)", True      # listening after Enter means it has nothing left to do
                    else: text, fin = self.hear(True, self.o["chunk"])
                    if text is None: return
                    listened = True; ended = ended or fin
                    out.append({"type": "tool_result", "tool_use_id": b.id, "content": text})
                else:
                    out.append({"type": "tool_result", "tool_use_id": b.id, "content": self.tool(b.name, b.input)})
            if not listened and not self.told:                            # what was typed while it worked rides along with the results
                text, _ = self.hear(False, self.o["chunk"])
                if text: out.append({"type": "text", "text": "(typed meanwhile) " + text})
            self.user(out)
            if ended:
                if self.verify(): continue
                return self.finish(line)
