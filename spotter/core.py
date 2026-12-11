"""Skis Spotter: reads the typing stream.

One job: context in, intent out.

    context = { buffer, recent[], container, selected, landing, pointed,
                candidates[{id,title,built,inferred}], asking, rules{kind,label,done}, gap }
    intent  = { done, kind, confidence, actions[{act, target, to, title, text}] }

The page turns an intent into tree edits (engine.js: fromIntent) and falls back to its keyword rules
whenever the intent is missing, malformed, or names a cloud that does not exist. So a backend here can be
wrong, slow, or absent without breaking the page.

Backends (all expose .name and .read(ctx) -> intent):
    Stub     keyword heuristics, no model. For tests and wiring.
    Ollama   a local model through Ollama's /api/chat with a JSON-schema constrained reply.
    OpenAI   any OpenAI-compatible /v1/chat/completions (llama.cpp server, LM Studio, a hosted teacher).
    Heads    small classifiers on frozen embeddings (trained by train.py): done, kind, several-actions.
    Hybrid   Heads decide whether the thought is finished; only finished thoughts are sent on to an LLM.

Standard library only, except Heads (numpy, scikit-learn, joblib, and optionally sentence-transformers).
"""
import json, os, re, time, urllib.request

KINDS = ["musing", "directive", "question", "policy", "none"]
ACTS = ["new", "note", "rename", "move", "build", "rule", "ask", "point", "remove", "swap", "review"]

SYSTEM = """You are Spotter, the reader inside Skis. A person types a stream of thoughts about software they want built. \
The thoughts become a tree of "clouds" (a cloud is one part of the software; clouds nest). You read the text that is in \
the typing bar right now and say what it means as edits to that tree.

Reply with one line of compact JSON and nothing else: {"done":..,"kind":..,"actions":[..]}
- done: false only if the text stops mid-sentence (it ends on a word like "and", "with", "the", "to", "so that", "should have", \
or an adjective waiting for its noun). A short complete phrase is done. When the sentence could stand as it is, done is true.
- kind: "musing" (describing or shaping what they want), "directive" (telling the system to do something: build, move, rename, \
remove, swap, review), "question", "policy" (a standing rule), or "none" (nothing to act on yet).
- actions: zero or more, in the order said. Each has an "act" and only the fields that act needs:
  - new: a part that does not exist yet. "title" is a short lowercase noun phrase (1-4 words, spaces not dashes). "text" is any \
detail said about it, in the person's words, or "". "target" is the cloud it goes inside; leave it out for the current container.
  - note: more detail about an existing cloud. "target" is that cloud, "text" is the detail in the person's words.
  - rename: "target" and the new "title".
  - move: put "target" inside "to".
  - build: start building "target". For "build everything", "finish the rest", "do it all": {"act":"build","all":true} with no target.
  - rule: a standing constraint ("always", "never", "everything should"). "text" is the rule. "target" is its scope if one is named.
  - ask: a question about "target". "text" is the question.
  - point: they only named "target" and said nothing about it.
  - remove, review: "target". swap: "target" and "to".

Targets: "target" and "to" must be an id from CANDIDATES. Never invent an id. \
A cloud named in the text is the target. "this", "that", "it", "here" mean POINTED if there is one, otherwise SELECTED. \
If the text names something that is not a candidate, it is new: use act "new". \
One sentence can hold several actions. Do not add actions the person did not say. Copy their words; do not embellish.

Examples, for CANDIDATES c1: recipe app, c2: search bar, c3: favourites list, with SELECTED c2:
"add a shopping list that groups items by aisle" -> {"done":true,"kind":"musing","actions":[{"act":"new","title":"shopping list","text":"groups items by aisle"}]}
"the favourites list needs a star button" -> {"done":true,"kind":"musing","actions":[{"act":"note","target":"c3","text":"needs a star button"}]}
"it should filter as you type" -> {"done":true,"kind":"musing","actions":[{"act":"note","target":"c2","text":"filter as you type"}]}
"it should filter as you type and" -> {"done":false,"kind":"musing","actions":[{"act":"note","target":"c2","text":"filter as you type"}]}
"add a timer and make the search bar wider" -> {"done":true,"kind":"musing","actions":[{"act":"new","title":"timer","text":""},{"act":"note","target":"c2","text":"wider"}]}
"build the favourites list" -> {"done":true,"kind":"directive","actions":[{"act":"build","target":"c3"}]}
"ok can you like go ahead and build everything now" -> {"done":true,"kind":"directive","actions":[{"act":"build","all":true}]}
"and now complete everything else too" -> {"done":true,"kind":"directive","actions":[{"act":"build","all":true}]}
"hmm" -> {"done":true,"kind":"none","actions":[]}
"rename search bar to finder" -> {"done":true,"kind":"directive","actions":[{"act":"rename","target":"c2","title":"finder"}]}
"put the search bar inside the favourites list" -> {"done":true,"kind":"directive","actions":[{"act":"move","target":"c2","to":"c3"}]}
"get rid of the favourites list" -> {"done":true,"kind":"directive","actions":[{"act":"remove","target":"c3"}]}
"never show ads" -> {"done":true,"kind":"policy","actions":[{"act":"rule","text":"never show ads"}]}
"does the search bar need to work offline?" -> {"done":true,"kind":"question","actions":[{"act":"ask","target":"c2","text":"does the search bar need to work offline?"}]}
"favourites list" -> {"done":true,"kind":"musing","actions":[{"act":"point","target":"c3"}]}
"okay so i think the" -> {"done":false,"kind":"none","actions":[]}"""


def schema(ctx=None):
    """The reply format. Targets are narrowed to this call's candidate ids so a constrained decoder cannot invent one."""
    ids = [c["id"] for c in (ctx or {}).get("candidates", [])]
    ref = {"enum": ids} if ids else {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "done": {"type": "boolean"},
            "kind": {"enum": KINDS},
            "actions": {"type": "array", "maxItems": 6, "items": {
                "type": "object",
                "properties": {"act": {"enum": ACTS}, "target": ref, "to": ref, "all": {"type": "boolean"}, "title": {"type": "string"}, "text": {"type": "string"}},
                "required": ["act"],
            }},
        },
        "required": ["done", "kind", "actions"],                     # no confidence: small models always say 0.95, and it costs tokens
    }


def messages(ctx):
    """Stable text first, changing text last, so a local runner can reuse its cache between keystrokes."""
    title = {c["id"]: c["title"] or "(unnamed)" for c in ctx.get("candidates", [])}
    lines = ["CANDIDATES (id: title [state]):"]
    for c in ctx.get("candidates", []):
        state = "built" if c.get("built") else "idea"
        lines.append(f'  {c["id"]}: {c["title"] or "(unnamed)"} [{state}{", inferred" if c.get("inferred") else ""}]')
    lines.append(f'CONTAINER: {ctx.get("container")} ({title.get(ctx.get("container"), "?")})')
    lines.append(f'SELECTED: {ctx.get("selected") or "none"}' + (f' ({title.get(ctx["selected"], "?")})' if ctx.get("selected") else ""))
    lines.append(f'POINTED: {ctx.get("pointed") or "none"}' + (f' ({title.get(ctx["pointed"], "?")})' if ctx.get("pointed") else ""))
    if ctx.get("recent"):
        lines.append("EARLIER THOUGHTS: " + " | ".join(ctx["recent"][-4:]))
    lines.append("TEXT IN THE BAR: " + json.dumps(ctx.get("buffer", "")))
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "\n".join(lines)}]


def clean(raw, ctx):
    """Make whatever came back safe to hand to the page. Unknown ids become null; unknown acts are dropped."""
    if isinstance(raw, str):
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            raise ValueError("no JSON in the reply")                  # an empty reply is a failure, not a finished thought
        raw = json.loads(m.group(0))
    if not isinstance(raw, dict):
        raise ValueError("the reply is not an object")
    ids = {c["id"] for c in ctx.get("candidates", [])}
    ref = lambda v: v if v in ids else None
    actions = []
    for a in (raw.get("actions") or [])[:6]:
        if not isinstance(a, dict) or a.get("act") not in ACTS:
            continue
        actions.append({"act": a["act"], "target": ref(a.get("target")), "to": ref(a.get("to")), **({"all": True} if a.get("all") is True and a["act"] == "build" else {}),
                        "title": re.sub(r"[\s_-]+", " ", str(a.get("title") or "")).strip().lower()[:60], "text": str(a.get("text") or "").strip()[:400]})
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.8))))  # a reply that parsed and was not asked for a number is taken at 0.8
    except (TypeError, ValueError):
        conf = 0.0
    return {"done": bool(raw.get("done", True)), "kind": raw.get("kind") if raw.get("kind") in KINDS else "musing", "confidence": conf, "actions": actions}


def post(url, body, headers=None, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---------------------------------------------------------------- backends

DANGLING = re.compile(r"(?:\b(?:and|or|but|with|the|a|an|to|of|in|on|for|so|that|which|then|because|like|is|are|its)|,)\s*$", re.I)


class Stub:
    """No model. Enough to prove the wiring and to give tests something deterministic."""
    name = "stub"

    def read(self, ctx):
        t = ctx.get("buffer", "").strip()
        done = bool(t) and not DANGLING.search(t)
        cands = ctx.get("candidates", [])
        hit = next((c["id"] for c in cands if c["title"] and re.search(r"\b" + re.escape(c["title"]) + r"\b", t, re.I)), None)
        here = ctx.get("pointed") or hit
        m = re.match(r"(?:add|create|make|new|i want|we need)\s+(?:an?\s+|the\s+)?(.+)", t, re.I)
        if re.match(r"build\b", t, re.I):
            acts = [{"act": "build", "target": here or ctx.get("selected")}]
        elif m and not hit:
            words = m.group(1).split()
            acts = [{"act": "new", "title": " ".join(words[:3]), "text": " ".join(words[3:])}]
        elif t:
            acts = [{"act": "note", "target": here or ctx.get("selected"), "text": t}]
        else:
            acts = []
        return clean({"done": done, "kind": "directive" if acts and acts[0]["act"] == "build" else "musing", "confidence": 0.7, "actions": acts}, ctx)


class Ollama:
    """A local model served by Ollama. `ollama pull <model>` first."""

    def __init__(self, model, url="http://localhost:11434"):
        self.model, self.url, self.name = model, url.rstrip("/"), model

    def read(self, ctx):
        r = post(self.url + "/api/chat", {"model": self.model, "messages": messages(ctx), "stream": False, "format": schema(ctx), "think": False,   # thinking models spend the whole budget before the JSON otherwise
                                          "keep_alive": "30m", "options": {"temperature": 0, "num_predict": 160}})
        return clean(r["message"]["content"], ctx)


class OpenAI:
    """Any OpenAI-compatible chat endpoint: llama.cpp's server, LM Studio, or a hosted model used as a teacher.
    The key, if one is needed, is read from the SPOTTER_API_KEY environment variable."""

    def __init__(self, model, url="http://localhost:8080", strict=True):
        self.model, self.url, self.name, self.strict = model, url.rstrip("/"), model, strict

    def read(self, ctx):
        body = {"model": self.model, "messages": messages(ctx), "temperature": 0, "max_tokens": 300}
        if self.strict:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "reading", "schema": schema(ctx)}}
        key = os.environ.get("SPOTTER_API_KEY")
        r = post(self.url + "/v1/chat/completions", body, {"authorization": "Bearer " + key} if key else None, timeout=60)
        return clean(r["choices"][0]["message"]["content"], ctx)


AND = {"and", "then", "plus"}


def features(enc, texts, rich=True):
    """What the heads read. A sentence vector alone cannot tell a cut sentence from a finished one (mean pooling hides
    where it stops), so the last three words and the last word are embedded too, and two counts are added that carry
    most of "one action or several": length and how many joining words. Measured on the starter set: done 76% -> 82%,
    several 64% -> 96%. One batch, so the cost is one encoder call."""
    texts = [" ".join(str(t).split()) for t in texts]
    if not rich:
        return enc(texts)
    import numpy as np
    w, n = [t.lower().split() for t in texts], len(texts)
    v = np.asarray(enc(texts + [" ".join(x[-3:]) for x in w] + [" ".join(x[-1:]) for x in w]))
    counts = np.array([[len(x) * 0.3, 3.0 * sum(k.strip(",") in AND for k in x)] for x in w]).reshape(n, 2)
    return np.hstack([v[:n], v[n:2 * n], v[2 * n:], counts])


class Heads:
    """Classifier heads on frozen embeddings, trained by train.py. Answers done / kind / several-actions in one encoder
    pass, with no generation. It does not extract actions: on its own the page keeps the rules' actions and takes only
    the timing from here.

    done has three zones, because a wrong "not finished" costs the person a long wait and a wrong "finished" cuts them off:
        p_done >= HIGH        finished, and sure enough to land early
        LOW .. HIGH           finished, low confidence: the page uses its ordinary pause
        p_done <  LOW         not finished: the page holds the bar open"""
    EARLY = False               # may the heads land a thought sooner than the pause rule? Not until trained on real typing: on the
                                # first real session they landed "complete everything in this projec" 322 ms after a key.
    LOW, HIGH = 0.15, 0.6      # LOW is strict on purpose: heads trained on a few hundred sentences should only hold the bar when very sure

    def __init__(self, path):
        import joblib
        self.m = joblib.load(path)
        self.enc = encoder(self.m["encoder"], self.m.get("fitted"))
        self.rich = bool(self.m.get("rich"))
        self.name = "heads:" + self.m["encoder"].split("/")[-1]
        self.vocab = set(getattr(self.enc, "vocab", None) or [])
        try:
            self.vocab |= {w.strip().lower() for w in open("/usr/share/dict/words")} if self.vocab else set()
        except OSError:
            pass
        self.read({"buffer": "warm up"})

    def midword(self, ctx):
        """Did the text stop inside a word? The last token is checked against the encoder's own vocabulary, the system
        dictionary, and the names on screen. "projec" is not a word; "project" is. A typo also fails, and costs a
        slightly longer wait, which is the cheaper mistake."""
        words = re.findall(r"[a-z']+", ctx.get("buffer", "").lower())
        if not self.vocab or not words or not re.search(r"[a-z]$", ctx.get("buffer", "").lower()):
            return False
        w = words[-1].replace("'", "")
        if len(w) < 2:
            return w not in ("a", "i")
        known = lambda x: x in self.vocab
        if known(w) or any(w.endswith(s) and known(w[:-len(s)]) for s in ("s", "es", "ed", "d", "ing", "er", "ly", "est")):
            return False
        return not any(w in (c.get("title") or "").lower().split() for c in ctx.get("candidates", []))

    def read(self, ctx):
        if self.midword(ctx):
            return {"done": False, "kind": "none", "confidence": 0.9, "actions": [], "several": None, "p_done": 0.0, "hold": 1500, "midword": True}
        v = features(self.enc, [ctx.get("buffer", "")], self.rich)
        p_done = float(self.m["done"].predict_proba(v)[0, 1])
        kind = str(self.m["kind"].predict(v)[0]) if self.m.get("kind") is not None else "musing"
        several = bool(self.m["several"].predict(v)[0]) if self.m.get("several") is not None else None
        conf = p_done if p_done >= self.LOW else 1 - p_done
        if p_done >= self.LOW and not self.EARLY:
            conf = min(conf, 0.5)                                     # below the page's 0.6: finished, but land on the ordinary pause
        return {"done": p_done >= self.LOW, "kind": kind, "confidence": round(conf, 3), "actions": [], "several": several, "p_done": round(p_done, 3)}


def segment(heads, text, hold=0, cut=0.6, drop=0.08):
    """Where do thoughts end in text typed without stopping? Vectors only, no generation: every prefix of the text is
    scored by the done head in one batch, and a word boundary is a cut when the text up to it looks finished and the
    next word or two make it look *less* finished (a new thought has started). The end of the text is never cut here:
    nothing has been typed after it yet, so only a pause can tell. `hold` is a number of leading characters inside which
    no cut may fall (the person just said that part was not finished). Used by the /thoughts page, not by Skis itself."""
    out, start = [], 0
    while True:
        spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", text[start:])]
        if text[start:] and not text.endswith((" ", "\n")) and spans:
            spans = spans[:-1]                                         # a word still being typed is not evidence yet
        if len(spans) < 3:
            break
        pre = [text[start:start + e] for _, e in spans]
        p = heads.m["done"].predict_proba(features(heads.enc, pre, heads.rich))[:, 1]
        hit = None
        for i in range(1, len(pre) - 1):                               # at least two words in, at least one word after
            if start + spans[i][1] <= hold:
                continue
            if re.search(r"[.!?]$", pre[i]) or (p[i] >= cut and not DANGLING.search(pre[i]) and p[i] >= max(p[i + 1:i + 3]) + drop):
                hit = i
                break
        if hit is None:
            break
        out.append({"text": pre[hit].strip(), "p": round(float(p[hit]), 3), "by": "period" if re.search(r"[.!?]$", pre[hit]) else "vectors"})
        start += spans[hit][1]
    for t in out:
        v = features(heads.enc, [t["text"]], heads.rich)
        t["kind"] = str(heads.m["kind"].predict(v)[0]) if heads.m.get("kind") is not None else "musing"
    rest = text[start:]
    tail = {"text": rest, "p": 0.0, "kind": "none"}
    if rest.strip():
        v = features(heads.enc, [rest], heads.rich)
        tail["p"] = 0.0 if heads.midword({"buffer": rest}) else round(float(heads.m["done"].predict_proba(v)[0, 1]), 3)
        tail["kind"] = str(heads.m["kind"].predict(v)[0]) if heads.m.get("kind") is not None else "musing"
    return {"thoughts": out, "consumed": start, "rest": tail}


class Hybrid:
    """The vector reader first, the language model only when words have to be pulled apart.

    Every keystroke costs one encoder pass (the heads). An unfinished thought stops there. A finished one also stops
    there when the heads agree with the page's keyword rules about what kind of thought it is and it holds one action:
    the reply carries no actions, so the rules' reading stands. Only the rest go to the LLM: several actions, a kind the
    rules read differently, or text the rules could not read at all."""

    def __init__(self, heads, llm):
        self.heads, self.llm, self.name = heads, llm, f"{heads.name}+{llm.name}"

    SURE = re.compile(r"(?:second-model review of|build|rename|move|swap|remove|contract of|show what the agents changed|new doc|keep .* as a doc|show hidden files|hide plumbing files|run)\b")

    def needs_llm(self, h, ctx):
        if ctx.get("fast"):                                           # a read sent while the person is still typing: vectors only
            return False
        r = ctx.get("rules") or {}
        if self.SURE.match(r.get("label") or ""):                    # an explicit command the rules recognised word for word: a small model only makes it worse
            return False                                              # (seen live: "double check the checklist" came back from the LLM as a note)
        return True                                                   # agreeing on the kind of thought is not agreeing on what to do: the first real
                                                                      # session had "build everything" read as a refactor with the kind matching

    def read(self, ctx):
        h = self.heads.read(ctx)
        if h.get("midword") or (not h["done"] and h["p_done"] < 0.05) or not self.needs_llm(h, ctx):
            return dict(h, via="heads")
        out = self.llm.read(ctx)
        out.update(confidence=0.9, p_done=h["p_done"], via="llm")
        return out


def encoder(spec, fitted=None):
    """'tfidf' (no download; a weak baseline that proves the pipeline) or 'st:<name>' for a sentence-transformers model."""
    if spec == "tfidf":
        return lambda texts: fitted.transform(texts)
    if spec.startswith("st:"):
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(spec[3:])
        enc = lambda texts: model.encode(list(texts), normalize_embeddings=True)
        enc.vocab = [t for t in model.tokenizer.get_vocab() if t.isalpha()]    # whole words the encoder knows (pieces start with ##)
        return enc
    raise ValueError("unknown encoder " + spec)


def make(backend, model=None, url=None, heads=None):
    llm = None
    if backend in ("ollama", "hybrid") and model:
        llm = Ollama(model, url or "http://localhost:11434")
    if backend == "openai":
        llm = OpenAI(model, url or "http://localhost:8080")
    if backend == "stub":
        return Stub()
    if backend == "heads":
        return Heads(heads)
    if backend == "hybrid":
        return Hybrid(Heads(heads), llm or Stub())
    if llm is None:
        raise SystemExit("this backend needs --model")
    return llm


def commits(session):
    """The readings recorded in a saved session that carry their context (sessions saved by v12 or later)."""
    return [e for e in session.get("events", []) if e.get("e") == "commit" and e.get("ctx")]


def timed(backend, ctx):
    t = time.perf_counter()
    out = backend.read(ctx)
    return out, (time.perf_counter() - t) * 1000
