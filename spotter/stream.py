"""The evaluated stream page (/stream): one living prompt on the left, a builder acting on every change to it on the right.

Two calls, both to the hosted agent model:
  split(agent, body)       a stretch of unsettled text -> the thoughts in it that are finished, each with a kind and a gist
  act(agent, folder, body) what changed in the prompt (thoughts added, thoughts deleted) -> a stream of terminal lines and
                           whole files, written into stream/<id>/ and committed there with git; the commit's diff follows

Unlike Skis itself, this page sends what you type to the hosted model WHILE you type (the split call), not only after
a thought lands. Without a hosted agent it still splits (on sentence ends and pauses) but nothing is built."""
import sys, json, os, pathlib, re, subprocess, time

KINDS = ["do", "ask", "rule", "idea", "aside"]
LEVELS = ["project", "part", "detail"]                              # what depends on what: the project, a part of it, one choice inside a part
AREAS = ["look", "behaviour", "data", "content", "setup"]            # lanes: thoughts in different areas are built side by side
TIERS = ["small", "mid", "big"]                                     # which builder a thought needs: the usual one, MID_MODEL, BIG_MODEL

SPLIT = """You read a person's live stream-of-consciousness typing about software they are building, and cut it into thoughts.
You get the thoughts already settled (context only) and TAIL: the text typed since. Return the finished thoughts at the START of TAIL, in order.

Each thought:
- text: copied exactly, character for character, from TAIL. The thoughts are consecutive: the first starts where TAIL starts, each next one starts where the one before ended. Never skip, fix or reword anything.
- kind: "do" (something to build, change, add, remove, fix, rename), "ask" (a question they want answered), "rule" (a standing constraint: always, never, must), "idea" (what they want it to be or feel like, a preference, a description, with no direct order), "aside" (filler, self-talk, hesitation, a false start: "hmm", "wait", "let me think", "okay so").
- note: the gist in at most four plain lower-case words.
- level: where the thought sits in the project. "project": what the whole thing is ("a weather app", "a command line tool for renaming photos"); everything else depends on it. "part": a feature, a screen, a quality of the whole ("it should look beautiful", "add a search box"). "detail": one specific choice inside a part ("make the title blue", "five day forecast not three").
- firm: true when they are very unlikely to take this back or change it by what they say next, so work can start at once: what the project is, a quality nobody reverses ("beautiful", "fast", "simple"), a plain feature stated without hesitation, a rule. false when it is a specific value people often revise (a colour, a size, a number, a name, exact wording), when they hedge ("maybe", "or something", "i think", "not sure"), or when the sentence sounds like it is about to be corrected.
- area: which part of the work this is, so that different parts can be built at the same time by different builders. "look": how it looks or feels: design, colours, layout, spacing, animation. "behaviour": what it does: features, logic, commands, interactions. "data": what it stores or reads and how: files, formats, saving, models. "content": words, copy, documentation, examples. "setup": what the project is, its tooling, how it is run. Pick the one that would own most of the change.
- tier: the smallest builder that will do this well. "small": a clear, contained change or addition, a simple question, an idea, an aside; most thoughts. "mid": a real feature with several moving parts, a bug to track down, a change that touches several files, a vague request that needs judgment ("make it work", "figure it out"), a question that needs reasoning about the whole project. "big": restructuring or re-architecting the project, a rewrite across most files, a hard design problem. When unsure between two, pick the smaller.

One thought is one complete idea, usually a clause or a sentence. People do not punctuate: cut where the meaning turns. Keep a correction ("no wait, make it blue instead") as one thought. Do not cut a thought into fragments.

STILL TYPING: the person has not stopped, and TAIL ends wherever they are right now. Cut all of TAIL as usual; the last thought you return is treated as unfinished and held back, so never shorten or split a thought to make it look finished.
PAUSED: the person stopped. Return everything in TAIL, the last thought included."""

SPLIT_FMT = {"type": "object", "properties": {"thoughts": {"type": "array", "items": {"type": "object", "properties": {
    "text": {"type": "string"}, "kind": {"type": "string", "enum": KINDS}, "note": {"type": "string"}, "tier": {"type": "string", "enum": TIERS}, "level": {"type": "string", "enum": LEVELS}, "firm": {"type": "boolean"}, "area": {"type": "string", "enum": AREAS}}}}}}

BUILD = """You are the builder behind a live prompting tool. A person writes ONE living prompt and you build it while they are still writing: there is no send button and no waiting. They add thoughts at the end, and they also go back and delete or rewrite earlier ones. You are called every time the prompt changes.

You get the project's files, EARLIER (thoughts from prompts they already cleared: built, still wanted), PROMPT NOW (the whole prompt as it stands, thought by thought) and CHANGED: the lines that are new (+) and the lines they deleted from the prompt (-).
A thought may be tagged project, part or detail: the project line is what everything depends on, a part belongs to it, a detail belongs to a part. Thoughts arrive in the order they were said, not in that order: if a part or a quality arrived before you knew what the project was, keep the work and fit it under the project once it is named.
Make the files match the prompt as it now stands:
- a + line: act on it now (see the kinds below).
- a - line: they no longer want it. Take out what it had asked for and put back what was there before it. A - next to a + is a replacement: do the new one instead of the old one.
- everything in PROMPT NOW that is not marked is already built. Leave it alone.

Reply in this exact line format and nothing else:

> text          one terminal line: what you are doing or decided, or the answer to a question. Short, lower-case, plain. No markdown.
=== path        starts a file. Every following line is that file's complete new content, until a line that is exactly: === end
--- path        deletes a file

The kinds:
- "do": make it real now. Write or rewrite whole files. Touch only what the change needs and keep every other file consistent with it.
- "ask": answer in one to three > lines, from the files as they are. Change nothing.
- "rule": follow it from now on; if the files break it, fix them. One > line saying so.
- "idea": if it changes what the files should be, apply it; otherwise one > line that you have it.
- Never ask a question back. Decide, and say what you decided in one > line.
- Be fast and small. Plain HTML, CSS and JavaScript with no build step and no dependencies unless they say otherwise; the entry is index.html. Small focused files in sensible folders.
- Start with one > line before the first file. One > line per step, no explanations, no summaries at the end.
- Never claim to have run, tested, installed or deployed anything: you only write files."""

# Inside the editor (the VS Code extension) there is a real terminal and any language goes.
IDE = BUILD.replace("- Be fast and small. Plain HTML, CSS and JavaScript with no build step and no dependencies unless they say otherwise; the entry is index.html. Small focused files in sensible folders.",
    "- Use the language and tools the request calls for: a command line tool is a script, a web page is HTML. When they do not say, pick the simplest thing that runs with nothing to install. Small focused files. Work with the files that are already there.") \
  .replace("- Never claim to have run, tested, installed or deployed anything: you only write files.",
    "- You cannot see a command's output now: it comes back as LAST RUNS the next time you are called. Never claim something ran or works unless LAST RUNS shows it. When LAST RUNS shows an error, fix it.") \
  .replace("--- path        deletes a file\n",
    "--- path        deletes a file\n$ command       asks the editor to run one shell command in the project folder: to try what you built, install something it needs, make a script executable. The person approves each one. Use it when running is the point, after the files it needs; at most three per reply; never anything destructive, never sudo, nothing that waits for input or runs forever.\n"
    "~~~ path        edits a file that already exists without rewriting it. Inside, one or more blocks:\n<<<<<<< SEARCH\n(lines exactly as they are in the file now, enough of them to be found in one place only)\n=======\n(what replaces them)\n>>>>>>> REPLACE\nand a last line: ~~~ end\n"
    "Use ~~~ edits for any change to an existing file that leaves most of it as it is: it is much cheaper and faster than writing the file again. Copy the SEARCH lines from FILES character for character. Write a whole file with === only when it is new or when most of it changes.\n")
assert IDE != BUILD and "$ command" in IDE and "~~~ path" in IDE

MID = os.environ.get("MID_MODEL", "claude-opus-5-5")                # a real feature, a bug hunt: switched to without asking
BIG = os.environ.get("BIG_MODEL", "claude-fable-5-2")               # restructuring: the page asks first

WORD = re.compile(r"\S+")


PRICE = {"haiku": (0.10, 0.50, 0.01), "sonnet": (2.0, 10.0, 0.10), "opus": (4.0, 20.0, 0.20), "fable": (8.0, 40.0, 0.20)}   # $ per million tokens: input, output, cached input read (2026-11); a cache write is 1.25 x input


def cost(model, i, o, read=0, write=0):
    a, b, c = next((v for k, v in PRICE.items() if k in model), PRICE["opus"])
    return round((i * a + o * b + read * c + write * a * 1.25) / 1e6, 6)


def spent(call, model, u, **more):
    """One line per model call in stream/usage.jsonl: how many tokens this way of working really uses."""
    try:
        g = lambda k: getattr(u, k, 0) or 0
        f = pathlib.Path(os.environ.get("STREAM_USAGE") or pathlib.Path(__file__).resolve().parent.parent / "stream" / "usage.jsonl")
        f.parent.mkdir(exist_ok=True)
        with f.open("a") as o:
            o.write(json.dumps(dict({"t": round(time.time(), 1), "call": call, "model": model, "in": g("input_tokens"), "out": g("output_tokens"), "read": g("cache_read_input_tokens"), "write": g("cache_creation_input_tokens"),
                                    "usd": cost(model, g("input_tokens"), g("output_tokens"), g("cache_read_input_tokens"), g("cache_creation_input_tokens"))}, **more)) + "\n")   # more may carry an engine's own counts and cost
    except Exception:
        pass


def offline(tail, final):
    """No hosted model: cut on sentence ends, and on a pause take the rest."""
    out, at = [], 0
    for m in re.finditer(r"[^.!?\n]+[.!?\n]+\s*", tail):
        out.append((m.group(0), m.end())); at = m.end()
    if final and tail[at:].strip():
        out.append((tail[at:], len(tail))); at = len(tail)
    def kind(t):
        t = t.strip().lower()
        return "ask" if t.endswith("?") or re.match(r"(what|why|how|is|does|can|should|where|when)\b", t) else "rule" if re.search(r"\b(always|never|must)\b", t) else \
            "do" if re.match(r"(please |okay |now |then |and )*(add|make|build|create|change|remove|delete|fix|rename|put|use|write)\b", t) else "aside" if len(WORD.findall(t)) < 3 else "idea"
    return {"thoughts": [{"text": t.strip(), "kind": kind(t), "note": " ".join(WORD.findall(t.lower())[:3]), "end": e} for t, e in out], "consumed": at}


def split(agent, body):
    tail, final = str(body.get("tail") or "")[:4000], bool(body.get("final"))
    if not tail.strip():
        return {"thoughts": [], "consumed": 0}
    if os.environ.get("READER") == "kev":                             # the local reader (kev.py): nothing typed leaves the machine; any failure -> the hosted one
        try:
            import kev
            return kev.split(tail, final)
        except Exception:
            pass
    if not hasattr(agent, "sdk"):
        return offline(tail, final)
    recent = "\n".join("- " + str(t)[:200] for t in (body.get("recent") or [])[-8:]) or "(none yet)"
    user = f"SETTLED THOUGHTS:\n{recent}\n\n{'PAUSED' if final else 'STILL TYPING'}\n\nTAIL:\n{tail}"
    got = json.loads(agent.chat(SPLIT, user, SPLIT_FMT, n=400, **({"think": False} if hasattr(agent, "sdk") else {}))).get("thoughts") or []
    spent("split", agent.model, getattr(agent, "used", None), final=final, session=str(body.get("session") or ""))
    out, at = [], 0                                                   # trust nothing: every thought must be the next words of the tail
    for t in got:
        words = WORD.findall(str(t.get("text") or ""))
        ms = list(WORD.finditer(tail, at))[:len(words)]
        if not words or [m.group(0) for m in ms] != words:
            break
        at = ms[-1].end()
        tier = t.get("tier") if t.get("tier") in TIERS and t.get("kind") != "aside" else "small"
        out.append({"text": tail[ms[0].start():at], "kind": t.get("kind") if t.get("kind") in KINDS else "idea", "note": " ".join(WORD.findall(str(t.get("note") or ""))[:5]).lower(), "tier": tier, "big": tier == "big", "level": t.get("level") if t.get("level") in LEVELS else "part", "firm": t.get("firm") is not False, "area": t.get("area") if t.get("area") in AREAS else "behaviour", "end": at})
    if not final and out and not tail[out[-1]["end"]:].strip():       # still typing: the thought that reaches the end of the text is not over yet
        out.pop(); at = out[-1]["end"] if out else 0
    if final and out and tail[at:].strip():                           # paused, and the model left words behind: they join the last thought
        out[-1]["text"] = (out[-1]["text"] + tail[at:]).strip(); out[-1]["end"] = at = len(tail)
    elif final and not out:
        return offline(tail, True)
    reads(tail, final, out)
    return {"thoughts": out, "consumed": at}


def reads(tail, final, out):
    """Every hosted reading is a labelled example for a local reader: stream/reads.jsonl (git-ignored)."""
    try:
        f = pathlib.Path(__file__).resolve().parent.parent / "stream" / "reads.jsonl"
        f.parent.mkdir(exist_ok=True)
        with f.open("a") as o:
            o.write(json.dumps({"t": round(time.time(), 1), "tail": tail, "final": final, "thoughts": [{"end": t["end"], "kind": t["kind"], "tier": t["tier"], "level": t["level"], "firm": t["firm"], "area": t["area"]} for t in out]}) + "\n")
    except Exception:
        pass


def safe(path):
    """A path inside the workspace, or None."""
    p = re.sub(r"^(\./)+", "", str(path).strip().strip("`'\"").replace("\\", "/"))
    parts = p.split("/")
    if p.startswith("/") or "" in parts or len(p) > 160 or any(x in (".git", "..", ".") or not re.fullmatch(r"[\w.\- ]+", x) for x in parts):
        return None
    return "/".join(parts)


def files(root, cap=60000):
    out, used = [], 0
    for f in sorted(root.rglob("*")) if root.is_dir() else []:
        if f.is_file() and ".git" not in f.relative_to(root).parts:
            try:
                text = f.read_text()
            except (UnicodeDecodeError, OSError):
                continue
            used += len(text)
            out.append({"path": f.relative_to(root).as_posix(), "text": text if used <= cap else None})
    return out


def parse(text):
    """The builder's reply -> (files to write, paths to delete). The page parses the same format for display."""
    write, drop, cur, buf = {}, [], None, []
    for line in text.split("\n"):
        if cur is not None:
            if line.strip() == "=== end":
                write[cur] = "\n".join(buf) + "\n"; cur = None
            else:
                buf.append(line)
        elif line.startswith("=== "):
            cur, buf = safe(line[4:]), []
            if cur is None:
                cur, buf = "", []                                     # a path we will not write: swallow its content
        elif line.startswith("--- ") and safe(line[4:]):
            drop.append(safe(line[4:]))
    if cur:                                                           # the reply ended inside a file
        write[cur] = "\n".join(buf) + "\n"
    write.pop("", None)
    return write, drop


def apply(root, text):
    write, drop = parse(text)
    for p in drop:
        f = root / p
        if f.is_file():
            f.unlink()
    for p, body in write.items():
        f = root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)


def commit(root, msg):
    """Every run of the builder is one commit in the workspace's own repository. -> what changed, or None."""
    def git(*a):
        return subprocess.run(["git", "-c", "user.name=stream", "-c", "user.email=stream@localhost", "-c", "commit.gpgsign=false", *a], cwd=root, capture_output=True, text=True, timeout=20)
    try:
        if not root.is_dir():
            return None
        if not (root / ".git").exists():
            git("init", "-q")
        git("add", "-A")
        if git("diff", "--cached", "--quiet").returncode == 0:
            return None
        first = git("rev-parse", "--verify", "-q", "HEAD").returncode != 0
        git("commit", "-q", "-m", (msg.strip() or "change")[:72])
        rows = [r.split("\t") for r in git("show", "--numstat", "--format=", "HEAD").stdout.splitlines() if r.count("\t") == 2]
        return {"hash": git("rev-parse", "--short", "HEAD").stdout.strip(), "first": first,
                "files": [{"path": r[2], "add": int(r[0]) if r[0].isdigit() else 0, "del": int(r[1]) if r[1].isdigit() else 0} for r in rows],
                "patch": "" if first else git("show", "--format=", "--unified=1", "--no-color", "HEAD").stdout[:8000]}
    except (OSError, subprocess.SubprocessError):                     # no git on this machine: the files are still written
        return None


tier_of = lambda body: "big" if body.get("big") else body.get("tier") if body.get("tier") in TIERS else "small"
FINAL = ("\n\nFINAL PASS. The files were built one thought at a time while they were still writing, by one or more builders. Now read THE WHOLE PROMPT as one complete request and the files as they are. "
         "Make the result what you would have written had you been given the whole prompt at once: fix anything that contradicts a later thought, anything asked for and missing, parts that do not fit together, structure that only made sense halfway through, dead code, names that no longer fit. "
         "Change only what needs it. If it is already right, say so in one line and change nothing.")


def side(body):
    """Who else is building right now. Lanes run side by side on the same folder."""
    others = [str(t)[:300] for t in (body.get("others") or []) if str(t).strip()][:12]
    if not others:
        return ""
    return ("\n\nANOTHER BUILDER IS WORKING RIGHT NOW, in the same folder, on:\n" + "\n".join("  * " + " ".join(o.split()) for o in others) +
            "\nDo not do their part and do not undo it. Keep to yours" + (f' (your lane: {body["area"]})' if body.get("area") in AREAS else "") +
            ". Put your work where it will not collide: your own file when that is natural, otherwise small edits to the lines that are yours. Their files may appear or change while you work; if you need a name from their part that does not exist yet, pick the obvious one and say which in one line.")


ENGINES = {"claude": "Claude Code", "opencode": "OpenCode"}
NAMES = {"small": "claude-haiku-5-5", "mid": MID, "big": BIG}
SKIPD = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target"}
AGENT = ("You are the builder behind a live prompt: the person is still writing while you work, and other builders may be working beside you in this folder. "
         "Do exactly what CHANGED asks, nothing more: no extra files, no tests or docs unless asked, no questions. Do not run commands. "
         "When you are done, answer in one or two short plain lines saying what you did. If a command should be run to try the result, put it alone on a last line that starts with '$ '.")


def tree(d):
    out = {}
    for dirpath, dirs, names in os.walk(d):
        dirs[:] = [x for x in dirs if x not in SKIPD]
        for n in names:
            f = pathlib.Path(dirpath) / n
            try:
                st = f.stat(); out[str(f.relative_to(d))] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
    return out


def cli(agent, body, user, tier):
    """The same reply lines act() gives, but the work is done by a coding agent run headless in the folder.
    claude: the installed Claude Code, signed in with the person's plan (the API key is taken out of its environment).
    opencode: OpenCode from .opencode/, on the API key. One session per lane, continued with each new batch."""
    engine, root = body["engine"], pathlib.Path(__file__).resolve().parent.parent
    d = pathlib.Path(str(body.get("dir") or "")) if body.get("dir") else root / "stream" / ("cli-" + (re.sub(r"[^0-9A-Za-z-]+", "", str(body.get("id") or ""))[:40] or "scratch"))
    if body.get("dir") and not (d.is_absolute() and d.is_dir()):
        yield "! the folder to build in does not exist\n"; return
    d.mkdir(parents=True, exist_ok=True)
    if not (d / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=d)
    sid, model = str(body.get("session") or ""), NAMES[tier]
    if body.get("settle"):
        user += "\n\nTHE WHOLE PROMPT, exactly as they wrote it:\n" + str(body.get("whole") or "")[:12000] + FINAL
    msg = user if not sid else user[user.index("CHANGED:"):] if "CHANGED:" in user else user      # a continued session remembers the rest
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    if engine == "claude":
        env.pop("ANTHROPIC_API_KEY", None)                            # so it bills the plan it is signed in with, not the key
        cmd = ["claude", "-p", msg, "--output-format", "stream-json", "--verbose", "--model", model, "--permission-mode", "acceptEdits", "--append-system-prompt", AGENT] + (["--resume", sid] if sid else [])
    else:
        cmd = [str(root / ".opencode/node_modules/.bin/opencode"), "run", AGENT + "\n\n" + msg if not sid else msg, "--format", "json", "-m", "anthropic/" + model, "--auto"] + (["-s", sid] if sid else [])
    before, t0, usd, said = tree(d), time.time(), 0.0, False
    yield f"@@model {model}\n"
    rel = lambda p: os.path.relpath(p, d) if os.path.isabs(str(p)) else str(p)
    try:
        proc = subprocess.Popen(cmd, cwd=d, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
    except OSError as e:
        yield f"! {ENGINES[engine]} could not be started: {e}\n"; return
    try:
        for line in proc.stdout:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if engine == "claude":
                if e.get("type") == "system" and e.get("session_id") and not said:
                    said = True; yield f'@@session {e["session_id"]}\n'
                elif e.get("type") == "assistant":
                    for b in (e.get("message") or {}).get("content") or []:
                        if b.get("type") == "text":
                            yield "".join("> " + l + "\n" if not l.startswith("$ ") else l + "\n" for l in b["text"].splitlines() if l.strip() and not l.startswith("```"))
                        elif b.get("type") == "tool_use" and (b.get("input") or {}).get("file_path"):
                            yield f'@@tool {b.get("name")} {rel(b["input"]["file_path"])}\n'
                elif e.get("type") == "result":
                    usd = e.get("total_cost_usd") or 0; u = e.get("usage") or {}
                    spent("cli", model, None, engine=engine, tier=tier, usd=round(usd, 6), **{"in": u.get("input_tokens", 0), "out": u.get("output_tokens", 0), "read": u.get("cache_read_input_tokens", 0), "write": u.get("cache_creation_input_tokens", 0)})
                    if e.get("is_error"):
                        yield f'! {str(e.get("result") or e.get("subtype"))[:200]}\n'
            else:
                part = e.get("part") or {}
                if e.get("sessionID") and not said:
                    said = True; yield f'@@session {e["sessionID"]}\n'
                if e.get("type") == "text" and part.get("text"):
                    yield "".join("> " + l + "\n" if not l.startswith("$ ") else l + "\n" for l in part["text"].splitlines() if l.strip() and not l.startswith("```"))
                elif e.get("type") == "tool_use" and ((part.get("state") or {}).get("input") or {}).get("filePath"):
                    yield f'@@tool {part.get("tool")} {rel(part["state"]["input"]["filePath"])}\n'
                elif e.get("type") == "step_finish":
                    k = part.get("tokens") or {}; usd += part.get("cost") or 0
                    spent("cli", model, None, engine=engine, tier=tier, usd=round(part.get("cost") or 0, 6), **{"in": k.get("input", 0), "out": k.get("output", 0), "read": (k.get("cache") or {}).get("read", 0), "write": (k.get("cache") or {}).get("write", 0)})
                elif e.get("type") == "error":
                    yield f'! {json.dumps(e.get("error") or e)[:200]}\n'
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:                                       # the page went away or the person changed the text: stop the agent
            proc.kill()
    after, out = tree(d), {}
    for path in sorted(set(before) | set(after)):
        if before.get(path) != after.get(path):
            try:
                out[path] = (d / path).read_text() if path in after and after[path][1] <= 200000 else None
            except (OSError, UnicodeDecodeError):
                out[path] = None
    yield "@@files " + json.dumps({"changed": out, "gone": [p for p in before if p not in after]}) + "\n"
    yield "@@cost " + json.dumps({"usd": round(usd, 5), "s": round(time.time() - t0, 1)}) + "\n"


MERGE = ("Two builders changed the same file at the same time, each working from the same starting version on a different part of one request. You are the reviewer who merges them. "
         "You get BASE (the file before either), A (the file after the first builder) and B (the file after the second), and what each was asked to do. "
         "Write the one file that contains both pieces of work. Keep everything each builder added or changed for its own task. Where they changed the same lines, keep the version that satisfies both requests; "
         "if they truly contradict, prefer the one whose request is about that line. Drop nothing that either request needs, invent nothing new, and make the result run: one set of imports, no duplicated definitions, consistent names. "
         "Reply with the complete merged file and nothing else: no explanation, no code fence.")


def merge(agent, body):
    """Two builders, one file. A three-way text merge first (free, instant); a model reviews only when their changes overlap."""
    base, a, b = (str(body.get(k) or "") for k in ("base", "theirs", "mine"))
    if a == base or a == b:
        return {"text": b, "by": "same"}
    if b == base:
        return {"text": a, "by": "same"}
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for n, t in (("base", base), ("a", a), ("b", b)):
            (pathlib.Path(d) / n).write_text(t)
        r = subprocess.run(["git", "merge-file", "-p", "b", "base", "a"], cwd=d, capture_output=True, text=True)
    if r.returncode == 0:
        return {"text": r.stdout, "by": "git"}
    if not hasattr(agent, "sdk"):
        return {"error": "the changes overlap and there is no model to review them"}
    user = (f'FILE: {str(body.get("path"))[:200]}\n\nFIRST BUILDER WAS ASKED:\n{str(body.get("did_theirs") or "(unknown)")[:1500]}\n\nSECOND BUILDER WAS ASKED:\n{str(body.get("did_mine") or "(unknown)")[:1500]}'
            f"\n\nBASE:\n{base or '(the file did not exist)'}\n\nA (after the first builder):\n{a}\n\nB (after the second builder):\n{b}")
    text = agent.chat(MERGE, user, n=8000)
    spent("merge", agent.model, getattr(agent, "used", None))
    text = re.sub(r"\A\s*```[\w-]*\n|\n```\s*\Z", "", text)
    return {"text": text if text.endswith("\n") else text + "\n", "by": "review"} if text.strip() else {"error": "the reviewer returned nothing"}


CHECK = ("A prompt was built into files piece by piece while its author was still typing it. You are the reviewer before it is handed over. "
         "Read THE WHOLE PROMPT as one complete request (it is thinking aloud: later words override earlier ones, 'actually' and 'wait' are changes of mind) and read the files. "
         "List every place where the files do not do what the prompt, read as a whole, asks: something asked for and missing, something a later thought changed that the files still do the old way, "
         "arguments or names in a different order or spelling than the prompt gives them, files or folders that are not where the prompt puts them, parts that do not fit each other (imports, links, paths, function names). "
         "Go through the prompt request by request and check each against the code; do not skim. Do not list style, taste, or things the prompt does not ask for. "
         "Each fix is one sentence naming the file and exactly what must change. If everything asked for is there and right, return ok true and no fixes."
         " Before you answer, take each function, method and command the prompt describes and run one call in your head, written exactly the way the prompt says it is called: "
         "the same argument order, and the same kinds of values the prompt's own examples give (if the prompt says a date is given like 2026-03-14, the call passes that string; if it says integer cents, an int). "
         "Follow that call through the code line by line. A place where the code would crash, compare a string with something that is not a string, ignore the argument, or return something else than asked is a fix. "
         "Things the code has that the prompt never asked for are not fixes unless they get in the way.")
CHECKER = os.environ.get("CHECK_MODEL", MID)                          # measured on 108 saved builds (ide/bench/checker_eval.py): Haiku caught 38/49 failing builds with 15/59 false alarms in 5.3 s; Opus at low effort 43/49 with 5/59 in 3.5 s, 1.3 cents
CHECK_FMT = {"type": "object", "properties": {"ok": {"type": "boolean"}, "fixes": {"type": "array", "items": {"type": "string"}}}, "required": ["ok", "fixes"]}


def front_of(have):
    return "FILES:\n" + ("\n".join(f'=== {f["path"]}\n{f["text"]}{"" if f["text"].endswith(chr(10)) else chr(10)}=== end' if f.get("text") is not None else f'=== {f["path"]} (not shown)' for f in have) or "(none yet)")


TESTS = ("You write a quick test script for code that was just built from a spoken-style prompt. You get the files and THE WHOLE PROMPT (thinking aloud: later words override earlier ones). "
         "Write tests only for behaviour the prompt states explicitly and that can be checked by calling the code: return values, argument order, names, error cases, files that must exist, strings that must appear in a file. "
         "Call things exactly as the PROMPT names and orders them, not as the code happens to: a mismatch is what the test is for. Do not test taste, layout, or anything the prompt leaves open. No network, no waiting, no input, no writing outside a temporary folder. "
         "The harness is already there: write only calls of check(name, fn) where fn returns something truthy when the behaviour is right; an exception counts as a failure. One behaviour per check, 8 to 20 checks, names that say what the prompt asked. "
         "PYTHON (when the project is Python): plain Python, import the project's modules at the top inside the checks or with try/except so one bad import does not stop the rest; ROOT is the project folder (a str). "
         "JAVASCRIPT (otherwise, when there are .js files): Node, CommonJS; load modules with load('js/store.js') which requires the file from the project folder and returns its exports (or throws); read(path) gives a file's text or ''; ROOT is the project folder. Browser-only files cannot be loaded: check them by their text. "
         "Reply with the script body only: no explanation, no code fence.")
PY_HARNESS = "import sys, os, json\nROOT = sys.argv[1]; sys.path.insert(0, ROOT); os.chdir(ROOT); _out = []\ndef check(name, fn):\n    try: ok = bool(fn()); why = '' if ok else 'returned a falsy value'\n    except BaseException as e: ok = False; why = type(e).__name__ + ': ' + str(e)[:160]\n    _out.append([str(name), ok, why])\ntry:\n    exec(compile(open(sys.argv[2]).read(), 'tests', 'exec'))\nexcept BaseException as e:\n    _out.append(['the test script itself', None, type(e).__name__ + ': ' + str(e)[:160]])\nprint('@@' + json.dumps(_out))\n"
JS_HARNESS = "const fs = require('fs'), path = require('path'); const ROOT = process.argv[2]; process.chdir(ROOT); const _out = [];\nconst load = p => require(path.join(ROOT, p)); const read = p => { try { return fs.readFileSync(path.join(ROOT, p), 'utf8'); } catch (e) { return ''; } };\nconst check = (name, fn) => { let ok = false, why = ''; try { ok = !!fn(); if (!ok) why = 'returned a falsy value'; } catch (e) { why = String(e && e.message || e).slice(0, 160); } _out.push([String(name), ok, why]); };\ntry { eval(fs.readFileSync(process.argv[3], 'utf8')); } catch (e) { _out.push(['the test script itself', null, String(e && e.message || e).slice(0, 160)]); }\nconsole.log('@@' + JSON.stringify(_out));\n"


def tests(agent, whole, have):
    """Tests written from the prompt and run against the files: a check that is code, not a model's reading. Returns the failures as fixes, or None.
    Runs model-written code on this machine, so only when the server was started with STREAM_RUNTESTS=1."""
    import tempfile
    if os.environ.get("STREAM_RUNTESTS") != "1":
        return None
    paths = [f["path"] for f in have if f.get("text") is not None]
    lang = "py" if any(p.endswith(".py") for p in paths) else "js" if any(p.endswith(".js") for p in paths) else None
    if not lang:
        return None
    try:
        body = agent.chat(TESTS, front_of(have) + "\n\nTHE WHOLE PROMPT, exactly as they wrote it:\n" + whole + f"\n\nWrite the {'PYTHON' if lang == 'py' else 'JAVASCRIPT'} test script body.", n=2500, effort="low")
        spent("tests", agent.model, getattr(agent, "used", None))
        body = re.sub(r"\A\s*```[\w-]*\n|\n```\s*\Z", "", body)
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d) / "p"; root.mkdir()
            for f in have:
                if f.get("text") is not None:
                    q = root / f["path"]; q.parent.mkdir(parents=True, exist_ok=True); q.write_text(f["text"])
            t = pathlib.Path(d) / ("t.py" if lang == "py" else "t.js"); t.write_text(body)
            h = pathlib.Path(d) / ("h.py" if lang == "py" else "h.js"); h.write_text(PY_HARNESS if lang == "py" else JS_HARNESS)
            r = subprocess.run(([sys.executable, "-I"] if lang == "py" else ["node"]) + [str(h), str(root), str(t)], capture_output=True, text=True, timeout=25, cwd=d)
        line = [l for l in r.stdout.splitlines() if l.startswith("@@")]
        if not line:
            return None
        got = json.loads(line[-1][2:])
        if any(ok is None for _, ok, _ in got) and not any(ok for _, ok, _ in got):
            return None                                               # the script did not run: no evidence either way
        return [f'a test written from the prompt fails: "{n}" ({why}). Check the prompt: if the code is wrong fix the code; if the test misread the prompt, change nothing.' for n, ok, why in got if ok is False][:8]
    except Exception:
        return None


PLAN = ("Someone is typing a request for software, thinking aloud, and has not finished. Keep the build plan for it up to date. You get the plan so far (maybe empty) and everything typed so far. "
        "Write the plan a builder could build from without reading the ramble: each file with its path; in each file the functions, classes, ids and names exactly as they were said, with arguments in the order they were said; "
        "the rules and edge cases; the look, with exact values. Where they changed their mind, write only what stands now. Leave out fillers and anything not decided. Do not invent. "
        "The last few words may be an unfinished thought: leave them out until they are finished. Under 350 words, plain lines grouped by file. Reply with the plan only.")
SCOUT = ("Someone has started typing a request about an existing codebase. Before they finish, pick the files a builder will need to read to do it. You get what they typed so far and a list of the project's files, each with its size and its first lines. "
         "Return the paths that will most likely have to be changed or understood: the files named or described, what they import from or are imported by when that is visible, the tests for them, and config that controls them. "
         "At most 12 paths, most important first, copied exactly from the list. If the text does not yet say enough, return the best few guesses.")
SCOUT_FMT = {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": "string"}}}, "required": ["paths"]}


def plan(agent, body):
    """POST /stream/plan: the running plan of a prompt that is still being typed."""
    text = str(body.get("text") or "")[:12000]
    if len(text.split()) < 8:
        return {"plan": str(body.get("plan") or "")}
    out = agent.chat(PLAN, "PLAN SO FAR:\n" + (str(body.get("plan") or "")[:4000] or "(none)") + "\n\nTYPED SO FAR:\n" + text, n=900)
    spent("plan", agent.model, getattr(agent, "used", None))
    return {"plan": out.strip()}


def scout(agent, body):
    """POST /stream/scout: which files of an existing project the request is about, asked while it is still being typed."""
    listing = [f for f in (body.get("files") or [])[:1500] if isinstance(f, dict) and safe(f.get("path") or "")]
    known = {f["path"] for f in listing}
    rows = "\n".join(f'{f["path"]} ({int(f.get("size") or 0)} chars): {" ".join(str(f.get("head") or "").split())[:160]}' for f in listing)
    r = json.loads(agent.chat(SCOUT, "TYPED SO FAR:\n" + str(body.get("text") or "")[:6000] + "\n\nFILES:\n" + rows[:60000], SCOUT_FMT, n=400))
    spent("scout", agent.model, getattr(agent, "used", None))
    return {"paths": [p for p in (r.get("paths") or []) if p in known][:12]}


def check_now(agent, body):
    """POST /stream/check: the look at the whole, asked the moment Enter is pressed, while the last pieces are still being built."""
    have = [{"path": safe(f.get("path") or ""), "text": f.get("text") if isinstance(f.get("text"), str) else None} for f in (body.get("files") or [])[:400] if isinstance(f, dict) and safe(f.get("path") or "")]
    pending = [str(t)[:600] for t in (body.get("pending") or []) if str(t).strip()][:20]
    whole = str(body.get("whole") or "")[:12000]
    if body.get("tests") and not pending:                             # both looks at once: a model reading, and tests that run
        from concurrent.futures import ThreadPoolExecutor
        import copy
        other = copy.copy(agent)                                      # its own usage slot
        with ThreadPoolExecutor(2) as ex:
            a, b = ex.submit(check, agent, whole, front_of(have)), ex.submit(tests, other, whole, have)
            fixes, failed = a.result(), b.result()
        if fixes is None and failed is None:
            return {"error": "no verdict"}
        return {"fixes": (fixes or []) + (failed or []), "tests": None if failed is None else len(failed)}
    fixes = check(agent, whole, front_of(have), pending)
    return {"fixes": fixes} if fixes is not None else {"error": "no verdict"}


def check(agent, whole, front, pending=()):
    """The final pass starts with a cheap look: does what was built match the whole prompt? Only a list of fixes costs a build."""
    try:
        import copy
        agent = copy.copy(agent); agent.model = CHECKER
        r = json.loads(agent.chat(CHECK, front + "\n\nTHE WHOLE PROMPT, exactly as they wrote it:\n" + whole + ("\n\nSTILL BEING BUILT RIGHT NOW by another builder (do not report these as missing or wrong):\n" + "\n".join("- " + t for t in pending) if pending else ""), CHECK_FMT, n=1200, effort="low"))
        spent("check", agent.model, getattr(agent, "used", None))
        fixes = [str(f)[:400] for f in (r.get("fixes") or []) if str(f).strip()][:12]
        return fixes
    except Exception:
        return None                                                   # no verdict: do the full pass


def act(agent, root, body):
    """Yields the builder's reply as it is written; when it ends the files are on disk and committed, and one last
    line, '@@git {...}', says what the commit changed."""
    lines = lambda key, n=600: [t for t in (body.get(key) or []) if isinstance(t, dict) and str(t.get("text") or "").strip()]
    added, removed = lines("added")[:16], lines("removed")[:16]
    if not added and not removed:
        return
    if not hasattr(agent, "sdk"):
        yield "! no hosted model: put ANTHROPIC_API_KEY=... in .env and restart\n"
        return
    show = lambda t, n=12000: f'[{t.get("kind", "idea")}{", " + t["level"] if t.get("level") in LEVELS else ""}] {" ".join(str(t["text"]).split())[:n]}'
    client = isinstance(body.get("files"), list)                      # the editor sends its own files, writes the result itself and commits it itself
    if client:
        have, used = [], 0
        focus = [str(x) for x in body["focus"]] if isinstance(body.get("focus"), list) else None
        fs = [f for f in body["files"][:1500] if isinstance(f, dict) and safe(f.get("path") or "")]
        if focus is not None and sum(len(f.get("text") or "") for f in fs if isinstance(f.get("text"), str)) > 60000:
            fs.sort(key=lambda f: focus.index(f["path"]) if f["path"] in focus else len(focus))      # too big to show whole: the files picked while they typed come first and are the ones shown
        else:
            focus = None
        for f in fs:
            text = f.get("text") if isinstance(f.get("text"), str) else None
            if focus is not None and f["path"] not in focus:
                text = None
            used += len(text or "")
            have.append({"path": safe(f["path"]), "text": text if text is not None and used <= 90000 else None})
    else:
        have = files(root)
    front = "FILES:\n" + ("\n".join(f'=== {f["path"]}\n{f["text"]}{"" if f["text"].endswith(chr(10)) else chr(10)}=== end' if f["text"] is not None else f'=== {f["path"]} (not shown)' for f in have) or "(none yet)")
    user = "EARLIER:\n" + ("\n".join("  " + show(t, 2000) for t in lines("earlier")[-40:]) or "(nothing)")
    user += "\n\nPROMPT NOW:\n" + ("\n".join("  " + show(t) for t in lines("prompt")[-80:]) or "(empty)")
    ran = [r for r in (body.get("ran") or []) if isinstance(r, dict) and r.get("cmd")][-4:]
    if ran:
        user += "\n\nLAST RUNS:\n" + "\n".join(f'$ {str(r["cmd"])[:300]}\n{str(r.get("out") or "(no output captured)")[-2500:]}' for r in ran)
    user += "\n\nCHANGED:\n" + "\n".join(["- " + show(t) for t in removed] + ["+ " + show(t) for t in added])
    if str(body.get("coming") or "").strip():                         # look-ahead: what they have typed that no builder has been given yet
        user += "\n\nTYPED AFTER THIS, NOT YET YOURS TO BUILD (they are still typing; another call will get it; do not build it, but do not build anything that it contradicts):\n" + str(body["coming"])[:3000]
    user += side(body)
    if str(body.get("plan") or "").strip():
        user += "\n\nA PLAN kept while they typed (the prompt wins wherever the two differ):\n" + str(body["plan"])[:5000]
    if body.get("engine") in ENGINES:                                 # a coding agent does the work in the folder itself (Claude Code, OpenCode)
        yield from cli(agent, body, user, tier_of(body))
        return
    if body.get("settle"):                                            # the prompt has been entered: one look at the whole, the way a single request would have been read
        whole = str(body.get("whole") or "")[:12000]
        given = [str(f)[:400] for f in body["fixes"] if str(f).strip()][:12] if isinstance(body.get("fixes"), list) else None
        fixes = given if given is not None else check(agent, whole, front) if whole.strip() and os.environ.get("STREAM_FINAL") != "full" else None
        if fixes is not None and not fixes:
            yield "> checked against the whole prompt: nothing to fix\n"
            return
        user += "\n\nTHE WHOLE PROMPT, exactly as they wrote it:\n" + whole
        if fixes:
            user += "\n\nFINAL CHECK. A reviewer compared the files with the whole prompt and found:\n" + "\n".join("- " + f for f in fixes) + "\nFix exactly these with ~~~ edits (verify each against the prompt first; skip one that is wrong). Change nothing else."
        else:
            user += FINAL + " Use ~~~ edits where you can."
    tier = tier_of(body)
    model, buf = {"small": agent.model, "mid": MID, "big": BIG}[tier], []
    if client:
        yield f"@@model {model}\n"                                    # the history shows who did the work
    try:
        with agent.client.messages.stream(model=model, max_tokens=16000 if tier == "small" else 32000, system=[{"type": "text", "text": IDE if client else BUILD, "cache_control": {"type": "ephemeral"}}],
                                          messages=[{"role": "user", "content": [{"type": "text", "text": front, "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": user}]}],
                                          output_config={"effort": "low" if tier == "small" else "medium"}) as s:
            for t in s.text_stream:
                buf.append(t)
                yield t
            spent("act", model, s.get_final_message().usage, tier=tier, session=str(body.get("session") or ""))
    except Exception as e:                                            # what was written before the failure still counts
        yield f"\n! {type(e).__name__}: {str(e)[:160]}\n"
    if client:
        return
    apply(root, "".join(buf))
    done = commit(root, " / ".join(["- " + str(t["text"]).strip() for t in removed] + [str(t["text"]).strip() for t in added]))
    if done:
        yield "\n@@git " + json.dumps(done) + "\n"
