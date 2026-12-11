"""Skis agents: the models that do what a cloud asks for.

Three jobs, each "brief in, small JSON out". A brief is what engine.js `brief()` makes from a cloud: its title, your
notes, the rules it sits under, its contract, what it leans on, and what the whole project is.

    build(brief)   -> { parts: [{ title, note, code }] }    a cloud is written as a few named parts, one file each
                      { code }                               when the cloud is itself one of those parts
    review(brief)  -> { text }                               one short finding from a second look
    ask(brief, q)  -> { text }                               one short answer to a pinned question

Backends: OllamaAgent (a local model) and StubAgent (no model; for tests and wiring).
The page falls back to its timers and keyword table whenever a call fails, so an agent can be slow, wrong or absent.
"""
import json, re

import core

WRITER = """You are a careful programmer working inside Skis, a tool where a person describes software as a tree of parts \
and agents write each part. You write one small file. Use TypeScript unless the brief names another language or stack. \
Follow every RULE. Keep to what the brief says; do not invent features. Export what other parts would need.
Reply with the code only: no markdown fences, no explanation. Start with one comment line saying what the file does. \
Keep it under 70 lines and make it real, working code, not a placeholder."""

PLANNER = """You are a programmer planning how to write one part of a piece of software. Split the part into 2 to 4 \
files that together do the job. Reply with JSON only: { "parts": [ { "title": short lowercase name of 1-3 words, \
"note": what it does in under 10 words } ] }. Order them so the first takes the input and the last gives the output. \
Do not repeat the name of the part itself, and do not add tests or docs."""

REVIEWER = """You are a second programmer reviewing someone else's work against its brief. Name the single most important \
problem (a bug, a broken rule, a missing case), or say it looks right. Reply with one plain sentence of at most 16 words. \
No preamble."""

ANSWERER = """You answer a question about one part of a piece of software that is being specified. Use only the brief and \
general programming knowledge. Reply with one plain sentence of at most 22 words. No preamble. If the brief cannot answer \
it, say what would need deciding."""


def tree_text(tree):
    """The overview from engine.overview() as indented lines a model can point into by id."""
    rows = []
    for c in (tree or {}).get("clouds") or []:
        tag = "a doc, not code" if c.get("doc") else "built" if c.get("built") else "idea"
        if c.get("sym"):
            tag = c["sym"] + " in code"
        elif c.get("inferred"):
            tag = "file written by an agent"
        said = "; ".join(c.get("notes") or [])
        extra = "".join(f'  RULE: {r}' for r in c.get("rules") or []) + "".join(f'  ASKED: {q}' for q in c.get("asked") or [])
        rows.append(f'{"  " * int(c.get("depth") or 0)}{c.get("id")} [{tag}] {c.get("title") or "(unnamed)"}' + (f' :: {said}' if said else "") + extra)
    return "\n".join(rows)


SECOND = """You are the second reader inside Skis. A person thinks out loud into a bar; each thought changes a tree of "clouds" \
(the parts of the software they are describing; agents build them). A fast first reader has already applied its reading of \
the newest thought. You see the whole tree, the last thoughts and how each was read, and the newest thought with its first \
reading. Decide whether the first reading is what the person meant.

Usually it is: then agree. Disagree only when you are confident. The usual mistakes of the first reader:
1. Wrong cloud. It attaches things to whatever is selected. "that", "it", "this" mean the cloud most recently built, created \
or talked about (see the recent thoughts), unless the person is pointing at one. A question or remark about the whole project \
belongs on the root cloud. A cloud named in the thought is the target. Prefer the part the \
person made over a file or a piece of code an agent wrote inside it, unless they name the file or the function.
2. Wrong kind. A question saved as a note; a remark turned into a new cloud; thinking aloud ("hmm", "wait", "let me think") \
turned into anything at all.
3. Several actions in one thought read as one, or one read as several.
4. The person is correcting the previous thought's reading ("no, I meant the progress bar"): set undo_previous to true and \
give the actions the previous thought should have had. The wrong reading is then taken back for you: never use remove for that.

Actions, with ids taken exactly from the tree:
new (target = parent id, title, text = an optional first note) · note (target, text) · rename (target, title) · \
move (target, to = new parent) · build (target, or all = true for everything) · rule (target, text: a standing rule) · \
ask (target, text: the question) · point (target) · remove (target) · swap (target, to) · review (target).
"text" is the person's own words without fillers ("okay", "like", "wait", "I mean"). Fields an action does not use are "" or false.
A note is how a wish about a cloud is recorded ("make it wider", "more subtle", "the line a bit thicker"): a note on the right \
cloud is a correct reading. A rule is only for a standing constraint ("never", "always", "must not"). Never disagree just to \
reword a text, or to turn a note into a rule or the reverse, when the cloud is right.
remove deletes a cloud and everything in it: only when the person asks to delete something.
If you agree, return no actions. If nothing at all should have happened, disagree and return no actions.
"why" is at most 6 words, written to the person, with cloud names and never ids: "you meant the notes pane"."""

ACTS = ["new", "note", "rename", "move", "build", "rule", "ask", "point", "remove", "swap", "review"]
SECOND_FMT = {"type": "object", "properties": {"agree": {"type": "boolean"}, "why": {"type": "string"}, "undo_previous": {"type": "boolean"},
              "kind": {"type": "string", "enum": ["musing", "directive", "question", "policy", "none"]},
              "actions": {"type": "array", "items": {"type": "object", "properties": {"act": {"type": "string", "enum": ACTS}, "target": {"type": "string"},
                          "to": {"type": "string"}, "title": {"type": "string"}, "text": {"type": "string"}, "all": {"type": "boolean"}}}}}}


def second_prompt(b):
    tree, first = b.get("tree") or {}, b.get("first") or {}
    name = {c.get("id"): c.get("title") for c in tree.get("clouds") or []}
    at = f'OPEN CLOUD: {tree.get("container")} ({name.get(tree.get("container"))})   SELECTED: {tree.get("selected") or "nothing"}' + \
         (f' ({name.get(tree.get("selected"))})' if tree.get("selected") else "") + (f'   POINTING AT: {b["pointed"]} ({name.get(b["pointed"])})' if b.get("pointed") else "")
    recent = "\n".join(f'  "{r.get("text")}"  ->  {r.get("read")}' for r in (b.get("recent") or [])[-8:]) or "  (none)"
    return (f'TREE\n{tree_text(tree)}\n\n{at}\n\nRECENT THOUGHTS, oldest first, and how each was read\n{recent}\n\n'
            f'NEWEST THOUGHT: "{b.get("thought")}"\nFIRST READING: {first.get("label") or first.get("kind") or "nothing happened"}\n'
            f'ITS EDITS: {json.dumps(first.get("ops") or [])[:600]}')


def second_out(raw):
    if raw.get("agree") is not False:
        return {"agree": True}
    acts = []
    for a in (raw.get("actions") or [])[:6]:
        if a.get("act") in ACTS:
            acts.append({k: v for k, v in a.items() if v not in ("", None, False)})
    return {"agree": False, "why": line(str(raw.get("why") or ""), 80), "intent": {"done": True, "kind": raw.get("kind") or "musing", "confidence": 0.9, "actions": acts, "undoPrev": raw.get("undo_previous") is True}}


def describe(b):
    """The brief as plain text. Stable lines first."""
    p = b.get("project") or {}
    out = [f'PROJECT: {p.get("title") or "(unnamed)"}']
    if p.get("notes"):
        out.append("ABOUT THE PROJECT: " + "; ".join(p["notes"][:8]))
    if p.get("parts"):
        out.append("ITS PARTS: " + ", ".join(p["parts"][:12]))
    if b.get("within"):
        out.append("INSIDE: " + " > ".join(b["within"]))
    out.append(f'PART: {b.get("title") or "(unnamed)"}')
    if b.get("notes"):
        out.append("WHAT WAS SAID ABOUT IT: " + "; ".join(b["notes"][:12]))
    for r in (b.get("rules") or [])[:8]:
        out.append("RULE: " + r)
    for t in (b.get("tags") or [])[:4]:
        out.append("RULE: " + t)
    for d in (b.get("docs") or [])[:8]:
        out.append(f'DESIGN DOC "{d.get("title")}" (it applies to every part; follow it): ' + "; ".join(d.get("notes") or []))
    if b.get("takes"):
        out.append("TAKES: " + b["takes"])
    if b.get("gives"):
        out.append("GIVES: " + b["gives"])
    if b.get("tree"):
        out.append("THE WHOLE PROJECT, AS A TREE (answer from this when the question is about more than this part):\n" + tree_text(b["tree"]))
    for a in (b.get("asks") or [])[:8]:
        out.append(f'ASKED OF {a.get("symbol")}' + (" (it was removed; bring it back)" if a.get("gone") else "") + ": " + "; ".join(a.get("notes") or []))
    for n in (b.get("needs") or [])[:6]:
        face = " -> ".join(x for x in (n.get("takes"), n.get("gives")) if x)
        out.append(f'USES: {n.get("title")}' + (f" ({face})" if face else ""))
    return "\n".join(out)


def strip(code):
    """Small models wrap code in fences however firmly they are told not to."""
    code = (code or "").strip()
    m = re.search(r"```[a-zA-Z0-9_+-]*\n(.*?)(?:```|\Z)", code, re.S)
    if m:
        code = m.group(1)
    lines = code.rstrip().split("\n")[:120]
    return "\n".join(l.rstrip()[:200] for l in lines)


def line(text, n=200):
    text = re.sub(r"\s+", " ", (text or "").strip()).strip('"')
    return text[:n]


class OllamaAgent:
    def __init__(self, model, url="http://localhost:11434"):
        self.model, self.url, self.name = model, url.rstrip("/"), model

    gate = None      # set by serve.py: waits while the person is typing, so agent work starts in the gaps and Spotter gets the model

    def chat(self, system, user, fmt=None, n=900, temp=0.2):
        if self.gate:
            self.gate()
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "stream": False, "think": False, "keep_alive": "30m", "options": {"temperature": temp, "num_predict": n}}
        if fmt:
            body["format"] = fmt
        return core.post(self.url + "/api/chat", body, timeout=240)["message"]["content"]

    def plan(self, b):
        fmt = {"type": "object", "required": ["parts"], "properties": {"parts": {"type": "array", "minItems": 2, "maxItems": 4, "items": {
            "type": "object", "required": ["title", "note"], "properties": {"title": {"type": "string"}, "note": {"type": "string"}}}}}}
        raw = json.loads(self.chat(PLANNER, describe(b), fmt, n=220, temp=0))
        seen, parts = set(), []
        for p in raw.get("parts") or []:
            t = line(str(p.get("title") or ""), 40).lower()
            if t and t not in seen and t != (b.get("title") or "").lower():
                seen.add(t)
                parts.append({"title": t, "note": line(str(p.get("note") or ""), 90)})
        return parts[:4]

    def write(self, b, part=None, parts=None):
        text = describe(b)
        if b.get("instruction"):
            text += "\nCHANGE ASKED FOR: " + b["instruction"]
        if part:
            others = [f'{p["title"]} ({p["note"]})' for p in parts or [] if p is not part]
            text += f'\nWRITE THIS FILE OF THE PART: {part["title"]}: {part["note"]}'
            if others:
                text += "\nOTHER FILES OF THE PART (written separately, import from them, do not rewrite them): " + "; ".join(others)
        elif b.get("code"):
            text += "\nCURRENT CODE (rewrite it to fit the brief):\n" + b["code"][:4000]
        return strip(self.chat(WRITER, text))

    def build(self, b):
        if b.get("leaf"):
            return {"code": self.write(b)}
        parts = [{"title": p["title"], "note": p.get("note", "")} for p in b.get("parts") or [] if p.get("title")] or self.plan(b)
        if not parts:
            return {"code": self.write(b)}
        return {"parts": [dict(p, code=self.write(b, p, parts)) for p in parts]}

    def review(self, b):
        code = b.get("code") or "\n\n".join(f'// {p["title"]}\n{p.get("code", "")}' for p in b.get("files") or [])
        return {"text": line(self.chat(REVIEWER, describe(b) + "\nCODE:\n" + (code[:6000] or "(nothing written yet: review the brief itself)"), n=60, temp=0))}

    def ask(self, b, q):
        return {"text": line(self.chat(ANSWERER, describe(b) + "\nQUESTION: " + q, n=80, temp=0), 240)}


BUILDER = """You are a careful programmer working inside Skis, a tool where a person describes software as a tree of parts \
and agents write each part. You write one part as a few small files that work together. Use TypeScript unless the brief \
names another language or stack. Follow every RULE. Keep to what the brief says; do not invent features.
Split the part into 2 to 4 files (1 if it is truly tiny). For each: "title" is a short lowercase name of 1-3 words (it \
becomes the file name, spaces become dashes), "note" says what it does in under 10 words, "code" is the complete file. \
Never give a file the same title as the part itself. "hidden" is true only for a file the person never needs to think \
about (shared types, constants, glue between the others): at most one, never the file that does the main work. \
Order them so the first takes the input and the last gives the output. Files import from each other by file name \
("./key-layout"), and every import must name something the other file really exports. Each file starts with one comment \
line saying what it does, stays under 80 lines, and is real working code, not a placeholder. No tests, no docs."""


RUNNER = """You make a small TypeScript project runnable in a browser. Agents wrote its parts as separate files, shown \
below with the exact path each must be imported by. Write ONE file, main.ts, that imports what it needs from them and \
mounts a working page into document.getElementById("app"). Use only names the files really export, with the argument \
shapes they really take. The parts were written separately, so where two of them disagree (different names, shapes or \
storage keys) adapt between them inside main.ts; never edit or re-declare the parts. Wire them so the page does what \
the person described: input flows into the logic and results show on the page. DOM only, no packages. Add a little \
inline styling so it is pleasant to use. Skip files that are not needed at run time. Reply with JSON: { "main": the \
complete main.ts }."""


class AnthropicAgent(OllamaAgent):
    """The same three jobs on a hosted Claude model, through the official SDK. Faster than a laptop model, uses none of
    its GPU, and a build is one call that writes all the files of a part together, so their imports agree.
    Credentials come from the environment (ANTHROPIC_API_KEY, kept in .env by skis.sh); nothing is hardcoded.
    What leaves the machine: the brief of the cloud being built, reviewed or asked about. Typing in the bar does not."""
    gate = None                                                       # no shared GPU, so no reason to wait for a lull in typing

    def __init__(self, model="claude-haiku-5-5"):
        import anthropic
        self.sdk, self.client, self.model, self.name = anthropic, anthropic.Anthropic(max_retries=2, timeout=120.0), model, model

    @staticmethod
    def strict(schema):
        """Structured outputs want closed objects and do not take array length limits."""
        if isinstance(schema, dict):
            out = {k: AnthropicAgent.strict(v) for k, v in schema.items() if k not in ("minItems", "maxItems")}
            if out.get("type") == "object":
                out["additionalProperties"] = False
                out["required"] = list(out.get("properties", {}))
            return out
        return [AnthropicAgent.strict(v) for v in schema] if isinstance(schema, list) else schema

    def chat(self, system, user, fmt=None, n=900, temp=None, effort="low", think=True):
        kw = {"model": self.model, "max_tokens": max(4000, n * 4), "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}], "messages": [{"role": "user", "content": user}],
              "output_config": {"effort": effort}}                   # thinking is adaptive by default on this model; effort is the dial
        if fmt:
            kw["output_config"]["format"] = {"type": "json_schema", "schema": self.strict(fmt)}
        if not think:
            kw["thinking"] = {"type": "disabled"}                    # a reading that must be quick: measured 3.4-4.5 s with thinking, 1.3-2.5 s without, same cuts
        try:
            r = self.client.messages.create(**kw)
        except TypeError as e:                                        # the SDK found no credentials at all
            raise RuntimeError("no Anthropic key: put ANTHROPIC_API_KEY=... in .env and restart") from e
        except self.sdk.AuthenticationError:
            raise RuntimeError("the Anthropic key was rejected: check ANTHROPIC_API_KEY in .env")
        except self.sdk.RateLimitError:
            raise RuntimeError("Anthropic rate limit: try again in a moment")
        except self.sdk.APIStatusError as e:
            raise RuntimeError(f"Anthropic API error {e.status_code}: {e.message}")
        except self.sdk.APIConnectionError:
            raise RuntimeError("could not reach Anthropic: check the network")
        self.used = r.usage                                           # what the last call cost, for whoever keeps count (stream.py)
        if r.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError("the model stopped early: " + r.stop_reason)
        return next((b.text for b in r.content if b.type == "text"), "")

    def reread(self, b):
        return second_out(json.loads(self.chat(SECOND, second_prompt(b), SECOND_FMT, n=300)))

    def assemble(self, b):
        text = f'PROJECT: {b.get("title")}\n'
        if b.get("spec"):
            text += "WHAT THE PERSON SAID IT SHOULD BE:\n" + b["spec"] + "\n"
        text += "\n".join(f'\n=== import path "{f["path"]}" ===\n{f["code"]}' for f in b.get("files") or [])
        if b.get("error"):
            text += "\n\nYOUR PREVIOUS main.ts:\n" + (b.get("previous") or "") + "\n\nIT FAILED TO BUNDLE WITH:\n" + b["error"] + "\nFix it."
        fmt = {"type": "object", "properties": {"main": {"type": "string"}}}
        main = strip(json.loads(self.chat(RUNNER, text, fmt, n=3000, effort="medium")).get("main") or "")
        if not main:
            raise RuntimeError("the model returned no entry file")
        return main

    def build(self, b):
        if b.get("leaf"):
            return {"code": self.write(b)}
        keep = [p["title"] for p in b.get("parts") or [] if p.get("title")]
        text = describe(b)
        if b.get("instruction"):
            text += "\nCHANGE ASKED FOR: " + b["instruction"]
        if keep:
            text += "\nIT IS ALREADY SPLIT INTO THESE FILES; keep exactly these titles and rewrite each: " + "; ".join(keep)
        fmt = {"type": "object", "properties": {"parts": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "note": {"type": "string"}, "code": {"type": "string"}, "hidden": {"type": "boolean"}}}}}}
        raw = json.loads(self.chat(BUILDER, text, fmt, n=4000, effort="medium"))
        seen, parts = set(), []
        for p in raw.get("parts") or []:
            t = line(str(p.get("title") or ""), 40).lower().replace("-", " ").replace(".ts", "")
            if t and t not in seen and p.get("code"):
                seen.add(t)
                parts.append({"title": t, "note": line(str(p.get("note") or ""), 90), "code": strip(p["code"]), "hidden": p.get("hidden") is True and not keep})
        if not parts:
            raise RuntimeError("the model returned no files")
        return {"parts": parts[:6]}


DEMO_FIELDS = {
    "project": 'what they are making, with its article, e.g. "a habit tracker"',
    "about": 'one casual sentence on how it should look or feel, starting with "it should" or "I want it to"',
    "part1": 'the part that does the real computing, 1-2 lowercase words, no article, e.g. "streak counter"',
    "part1_detail": 'what part1 does, starting with "that", under 8 words',
    "part2": "a part the person sees and touches, 1-2 lowercase words, no article",
    "part2_detail": 'a detail of part2, starting with "with" or "that", under 8 words',
    "part3": "one more small part, 1-2 lowercase words, no article",
    "tweak": 'one or two words for how part2 should change, e.g. "bigger", "more compact"',
    "takes": 'what part1 is given, with its article, e.g. "a list of dates"',
    "gives": 'what part1 hands back, with its article, e.g. "a number"',
    "rule": 'a standing rule for the whole project, starting with "never" or "always", under 7 words',
    "question": "a short question about part2 that names it and ends with a question mark",
    "fn_note": 'an edge case one function should handle, starting with a verb, e.g. "handle empty input"',
}
THEMES = ["cooking", "running", "house plants", "board games", "music practice", "travel packing", "reading", "birdwatching", "budgeting", "language learning",
          "a small shop", "cycling", "photography", "a book club", "weather", "sleep", "chores with flatmates", "a pub quiz", "knitting", "stargazing"]


def tidy_demo(raw):
    """Short, lowercase, no stray punctuation: these words are typed into the bar as if a person said them."""
    out = {}
    for k in DEMO_FIELDS:
        v = re.sub(r"\s+", " ", str(raw.get(k) or "")).strip().strip('."\'').strip()
        if not v:
            raise ValueError("the model left out " + k)
        if k.startswith("part") and "_" not in k:
            v = re.sub(r"^(?:the|a|an)\s+", "", v.lower())
            v = " ".join(re.sub(r"[^a-z0-9 ]", " ", v).split()[:3])
        if k not in ("project", "question", "about"):
            v = v[0].lower() + v[1:]
        out[k] = v[:90] if k != "question" else v.rstrip("?")[:90] + "?"
    if len({out["part1"], out["part2"], out["part3"]}) < 3:
        raise ValueError("the model repeated a part")
    return out


def demo(self):
    """What the live run says. The model picks the project and the words; the page only fixes the order of the beats."""
    import random
    fmt = {"type": "object", "required": list(DEMO_FIELDS), "properties": {k: {"type": "string"} for k in DEMO_FIELDS}}
    ask = ("Invent a small piece of software one person might build in an afternoon, about " + random.choice(THEMES) + ", and how they would describe it out loud. "
           "Reply with JSON only, with these fields:\n" + "\n".join(f"- {k}: {v}" for k, v in DEMO_FIELDS.items()))
    return tidy_demo(json.loads(self.chat("You write short, natural, lowercase spoken phrases. No markdown.", ask, fmt, n=400, temp=1.0)))


OllamaAgent.demo = demo


class StubAgent:
    """No model. Deterministic, instant, and shaped exactly like the real thing."""
    name = "stub"

    def build(self, b):
        fn = re.sub(r"[^a-z0-9]+", "_", (b.get("title") or "part").lower()).strip("_") or "part"
        code = lambda t, note: f"// {t}: {note}\nexport function {re.sub(r'[^a-z0-9]+', '_', t.lower()).strip('_')}() {{\n  return null;\n}}"
        if b.get("leaf"):
            return {"code": code(b.get("title") or "part", "rewritten by the stub agent")}
        parts = b.get("parts") or [{"title": fn.replace("_", " ") + " core", "note": "does the main work"}, {"title": fn.replace("_", " ") + " io", "note": "reads input and gives output"}]
        return {"parts": [{"title": p["title"], "note": p.get("note", ""), "code": code(p["title"], p.get("note", ""))} for p in parts]}

    def review(self, b):
        return {"text": "stub review: nothing checked"}

    def ask(self, b, q):
        return {"text": "stub answer to: " + q[:60]}

    def assemble(self, b):
        return 'document.getElementById("app")!.textContent = "stub run of ' + re.sub(r"[^A-Za-z0-9 ]", "", str(b.get("title") or "")) + " with " + str(len(b.get("files") or [])) + ' files";'

    def reread(self, b):
        """Agrees, except with a thought about the 'whole project' that the first reading put elsewhere: that goes on the root."""
        if "whole project" in str(b.get("thought")) and not any(o.get("id") == (b.get("tree") or {}).get("root") for o in (b.get("first") or {}).get("ops") or []):
            return second_out({"agree": False, "why": "stub: about the whole project", "kind": "question", "actions": [{"act": "ask", "target": b["tree"]["root"], "text": b["thought"], "to": "", "title": "", "all": False}]})
        return {"agree": True}

    def demo(self):
        return tidy_demo({"project": "a recipe app", "about": "it should feel calm", "part1": "unit converter", "part1_detail": "that turns cups into grams", "part2": "search bar",
                          "part2_detail": "with big text", "part3": "timer", "tweak": "wider", "takes": "an amount and a unit", "gives": "a number", "rule": "never show ads",
                          "question": "does the search bar work offline?", "fn_note": "handle empty input"})


def make(model=None, url=None, stub=False):
    if stub:
        return StubAgent()
    if model and model.startswith("claude-"):                         # a hosted Claude model: official SDK, key from the environment
        return AnthropicAgent(model)
    return OllamaAgent(model, url or "http://localhost:11434") if model else None
