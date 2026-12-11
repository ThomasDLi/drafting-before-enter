"""The user's typing as the model's own stream: an experiment on a local model (MLX), where the KV cache is ours to hold.

Three ways to build the same thinking-aloud prompt, on the five small benchmark tasks (ide/bench/tasks.py):
  cold     nothing happens until Enter; then the whole prompt is read and the code is written
  stream   every word is pushed into the model's KV cache as it is typed (no generation); Enter only adds the last tokens
  think    as stream, and after every ~60 words the model writes itself a short note (decisions so far) into the same
           cache, the way a model's own chain of thought accumulates; the code is written once, at Enter
Typing is simulated at 130 words a minute: the script does not sleep, it checks that each step's compute fits inside
the time the typing of those words would have taken.
  .kev/venv/bin/python experiments/kvstream.py [task ...]         (HF_HOME=.hf; the model is in .hf/)"""
import sys, re, json, time, pathlib, subprocess, tempfile
import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.models.cache import make_prompt_cache

ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "ide/bench"))
from tasks import TASKS, RUNNER
MODEL = "mlx-community/Qwen2.5-Coder-7B-Instruct-4bit"
WPM = 130; PER_WORD = 60 / WPM
SYSTEM = ("You are a careful programmer. The user thinks aloud: no punctuation, fillers, changes of mind. Later words override earlier ones. "
          "When asked for the code, reply with the complete file in one ```python block and nothing else. Use exactly the file, function, class and argument names and orders they say.")
LISTEN = (SYSTEM + " The user is still typing and sends their request in parts. After each part reply ONLY with short private notes, at most 60 words, no code: "
          "the names, argument orders, rules and edge cases decided so far, and for any change of mind only what stands now. Wait for 'I am done' before writing code.")
DONE = "\n\nI am done. Now write the complete file."


def push(model, cache, toks):
    """Reads tokens into the KV cache without generating anything."""
    if toks:
        model(mx.array([toks]), cache=cache); mx.eval([c.state for c in cache])


def write(model, tok, cache, toks, n=1800):
    t = time.time(); first = None; out = []
    for r in stream_generate(model, tok, prompt=toks, max_tokens=n, prompt_cache=cache):
        if first is None: first = time.time() - t
        out.append(r.text)
    return "".join(out), first, time.time() - t


def chat(tok, msgs, gen=True):
    return tok.apply_chat_template(msgs, add_generation_prompt=gen, tokenize=True)


def lcp(a, b):
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]: n += 1
    return n


def score(name, text):
    m = max(re.findall(r"```(?:python|py)?\n(.*?)```", text, re.S) or [text], key=len)
    fname = re.search(r"\b(\w+\.py)\b", TASKS[name]["prompt"]).group(1)
    d = pathlib.Path(tempfile.mkdtemp()); (d / fname).write_text(m); (d / "_checks.py").write_text(TASKS[name]["checks"]); (d / "_run.py").write_text(RUNNER)
    try:
        r = subprocess.run([sys.executable, "-I", str(d / "_run.py"), str(d), str(d / "_checks.py")], capture_output=True, text=True, timeout=60, cwd=d)
        c = json.loads(r.stdout.strip().splitlines()[-1]); return sum(ok for _, ok in c), len(c)
    except Exception:
        return 0, 1


def cold(model, tok, prompt):
    cache = make_prompt_cache(model)
    text, first, total = write(model, tok, cache, chat(tok, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt + DONE}]))
    return {"text": text, "first": first, "total": total}


def stream(model, tok, prompt):
    words = prompt.split(); full = chat(tok, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt + DONE}])
    cache = make_prompt_cache(model); fed = 0; worst = 0.0; spent = 0.0
    for k in range(0, len(words) + 1):                                   # k = 0: the instructions, before a key is pressed
        part = chat(tok, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": " ".join(words[:k])}], gen=False)
        upto = max(fed, lcp(part, full) - 2)                             # the last two tokens of a prefix can still change: hold them back
        t = time.time(); push(model, cache, full[fed:upto]); dt = time.time() - t; fed = upto
        if k: worst = max(worst, dt); spent += dt
    text, first, total = write(model, tok, cache, full[fed:])
    return {"text": text, "first": first, "total": total, "left_at_enter": len(full) - fed, "of": len(full), "worst_step": worst, "while_typing": spent}


def think(model, tok, prompt, every=60):
    words = prompt.split(); parts = [" ".join(words[i:i + every]) for i in range(0, len(words), every)]
    if len(parts) > 1 and len(parts[-1].split()) < 15: parts[-2] += " " + parts.pop()
    cache = make_prompt_cache(model); msgs = [{"role": "system", "content": LISTEN}]; fed = 0; notes = []; late = 0.0
    for i, p in enumerate(parts[:-1]):
        msgs.append({"role": "user", "content": p}); toks = chat(tok, msgs)
        note, _, dt = write(model, tok, cache, toks[fed:], n=110)       # the note goes into the same cache as it is written
        msgs.append({"role": "assistant", "content": note}); notes.append(note)
        late = max(late, dt - len(parts[i + 1].split()) * PER_WORD)       # must be finished before the next part has been typed
        fed = cache[0].offset                                            # how many tokens the cache holds now: the part, and the note as it was written
    msgs.append({"role": "user", "content": parts[-1] + DONE}); toks = chat(tok, msgs)
    keep = min(fed, len(toks)) if fed else 0
    text, first, total = write(model, tok, cache, toks[keep:] if keep else toks)
    return {"text": text, "first": first, "total": total, "notes": notes, "late": late}


if __name__ == "__main__":
    names = sys.argv[1:] or ["expenses", "mdlite", "shortener", "streaks", "ledger"]
    model, tok = load(MODEL); res = {}
    write(model, tok, make_prompt_cache(model), chat(tok, [{"role": "user", "content": "hi"}]), n=8)     # warm up
    for name in names:
        p = TASKS[name]["prompt"]; typing = len(p.split()) * PER_WORD
        for way, f in (("cold", cold), ("stream", stream), ("think", think)):
            r = f(model, tok, p); r["passed"], r["of_checks"] = score(name, r["text"]); res[f"{name}/{way}"] = r
            extra = (f'  read while typing: all but {r["left_at_enter"]} of {r["of"]} tokens, slowest word {r["worst_step"] * 1000:.0f} ms' if way == "stream" else
                     f'  {len(r["notes"])} notes, latest finished {max(0, r["late"]):.1f} s behind the typing' if way == "think" else "")
            print(f'{name:10} {way:7} {r["passed"]:2}/{r["of_checks"]:<2}  first token after Enter {r["first"]:5.2f} s  done after {r["total"]:5.1f} s  (typing took {typing:.0f} s){extra}', flush=True)
        print(f'           stream wrote the same text as cold: {res[name + "/cold"]["text"] == res[name + "/stream"]["text"]}', flush=True)
    out = ROOT / "ide/bench/results" / time.strftime("kvstream-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
