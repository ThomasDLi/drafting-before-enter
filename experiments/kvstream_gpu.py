"""kvstream.py for a GPU machine: the same experiment on PyTorch + Hugging Face transformers instead of MLX.

Three ways to build the same thinking-aloud prompt, on the five small benchmark tasks (ide/bench/tasks.py):
  cold     nothing happens until Enter; then the whole prompt is read and the code is written
  stream   every word is pushed into the model's KV cache as it is typed (no generation); Enter only adds the last tokens
  think    as stream, and after every ~60 words the model writes itself a short note into the same cache; code at Enter
Typing is simulated at 130 words a minute: the script does not sleep, it reports how long each step's compute took.
Decoding is greedy, so cold and stream should write the same text (small differences are float noise).

To take to another machine: this file and ide/bench/tasks.py, kept at the same relative paths. Nothing else.
  pip install torch transformers accelerate
  MODEL=Qwen/Qwen2.5-Coder-32B-Instruct python experiments/kvstream_gpu.py [task ...]
  WAYS=cold,stream   only some of the ways      MAXNEW=1800   longest answer in tokens"""
import os, sys, re, json, time, pathlib, subprocess, tempfile
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, DynamicCache

ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "ide/bench"))
from tasks import TASKS, RUNNER
MODEL = os.environ.get("MODEL", "Qwen/Qwen2.5-Coder-32B-Instruct")
MAXNEW = int(os.environ.get("MAXNEW", "1800"))
WPM = 130; PER_WORD = 60 / WPM
SYSTEM = ("You are a careful programmer. The user thinks aloud: no punctuation, fillers, changes of mind. Later words override earlier ones. "
          "When asked for the code, reply with the complete file in one ```python block and nothing else. Use exactly the file, function, class and argument names and orders they say.")
LISTEN = (SYSTEM + " The user is still typing and sends their request in parts. After each part reply ONLY with short private notes, at most 60 words, no code: "
          "the names, argument orders, rules and edge cases decided so far, and for any change of mind only what stands now. Wait for 'I am done' before writing code.")
DONE = "\n\nI am done. Now write the complete file."
import transformers
DT = "dtype" if int(transformers.__version__.split(".")[0]) >= 5 else "torch_dtype"
KW = "cache" if int(transformers.__version__.split(".")[0]) >= 5 else "past_key_values"         # the argument was renamed in transformers 5


def now():
    if torch.cuda.is_available(): torch.cuda.synchronize()               # GPU work is queued: wait for it, or the clock lies
    return time.time()


class Stream:
    """One KV cache and the exact tokens it holds. to() makes the cache hold a given token list, reusing what it can."""
    def __init__(self, model, tok):
        self.model, self.tok, self.cache, self.seq, self.logits = model, tok, DynamicCache(), [], None
        e = model.generation_config.eos_token_id; self.stop = set(e if isinstance(e, list) else [e]) | {tok.eos_token_id}

    @torch.no_grad()
    def push(self, toks):
        """Reads tokens into the cache without generating anything."""
        if not toks: return
        ids = torch.tensor([toks], device=self.model.device)
        try: out = self.model(input_ids=ids, **{KW: self.cache}, use_cache=True)                         # the cache object is updated in place
        except TypeError: out = self.model(input_ids=ids, past_key_values=self.cache, use_cache=True)   # older transformers
        self.logits = out.logits[0, -1]; self.seq += toks

    def to(self, toks):
        """The cache now holds exactly toks: kept up to where they agree, cut back if the text changed, the rest read."""
        n = 0
        while n < len(self.seq) and n < len(toks) and self.seq[n] == toks[n]: n += 1
        if n == len(toks) and n: n -= 1                                  # the last token is read again, to have its logits
        if n < len(self.seq): self.cache.crop(n); self.seq = self.seq[:n]
        self.push(toks[n:])

    @torch.no_grad()
    def write(self, toks, n=MAXNEW):
        """Makes the cache hold toks, then writes greedily. Every written token but the last goes into the cache too."""
        t = now(); self.to(toks); first = None; out = []
        for _ in range(n):
            nxt = int(self.logits.argmax())
            if first is None: first = now() - t
            if nxt in self.stop: break
            out.append(nxt); self.push([nxt])
        return self.tok.decode(out, skip_special_tokens=True), first, now() - t


def chat(tok, msgs, gen=True):
    r = tok.apply_chat_template(msgs, add_generation_prompt=gen, tokenize=True)
    r = r["input_ids"] if hasattr(r, "keys") else r
    return list(r[0]) if r and isinstance(r[0], (list, tuple)) else list(r)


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
    text, first, total = Stream(model, tok).write(chat(tok, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt + DONE}]))
    return {"text": text, "first": first, "total": total}


def stream(model, tok, prompt):
    words = prompt.split(); full = chat(tok, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt + DONE}])
    s = Stream(model, tok); fed = 0; worst = 0.0; spent = 0.0
    for k in range(0, len(words) + 1):                                   # k = 0: the instructions, before a key is pressed
        part = chat(tok, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": " ".join(words[:k])}], gen=False)
        upto = max(fed, lcp(part, full) - 2)                             # the last two tokens of a prefix can still change: hold them back
        t = now(); s.push(full[fed:upto]); dt = now() - t; fed = upto
        if k: worst = max(worst, dt); spent += dt
    text, first, total = s.write(full)
    return {"text": text, "first": first, "total": total, "left_at_enter": len(full) - fed, "of": len(full), "worst_step": worst, "while_typing": spent}


def think(model, tok, prompt, every=60):
    words = prompt.split(); parts = [" ".join(words[i:i + every]) for i in range(0, len(words), every)]
    if len(parts) > 1 and len(parts[-1].split()) < 15: parts[-2] += " " + parts.pop()
    s = Stream(model, tok); msgs = [{"role": "system", "content": LISTEN}]; notes = []; late = 0.0
    for i, p in enumerate(parts[:-1]):
        msgs.append({"role": "user", "content": p})
        note, _, dt = s.write(chat(tok, msgs), n=110)                    # the note goes into the same cache as it is written
        msgs.append({"role": "assistant", "content": note}); notes.append(note)
        late = max(late, dt - len(parts[i + 1].split()) * PER_WORD)       # must be finished before the next part has been typed
    msgs.append({"role": "user", "content": parts[-1] + DONE})
    text, first, total = s.write(chat(tok, msgs))
    return {"text": text, "first": first, "total": total, "notes": notes, "late": late}


if __name__ == "__main__":
    names = sys.argv[1:] or ["expenses", "mdlite", "shortener", "streaks", "ledger"]
    ways = [w for w in os.environ.get("WAYS", "cold,stream,think").split(",") if w in ("cold", "stream", "think")]
    tok = AutoTokenizer.from_pretrained(MODEL)
    if torch.cuda.is_available(): model = AutoModelForCausalLM.from_pretrained(MODEL, device_map="auto", **{DT: "auto"})
    else: model = AutoModelForCausalLM.from_pretrained(MODEL, **{DT: torch.float16}).to("mps" if torch.backends.mps.is_available() else "cpu")
    model.eval(); res = {"model": MODEL}
    Stream(model, tok).write(chat(tok, [{"role": "user", "content": "hi"}]), n=8)                       # warm up
    for name in names:
        p = TASKS[name]["prompt"]; typing = len(p.split()) * PER_WORD
        for way in ways:
            r = {"cold": cold, "stream": stream, "think": think}[way](model, tok, p); r["passed"], r["of_checks"] = score(name, r["text"]); res[f"{name}/{way}"] = r
            extra = (f'  read while typing: all but {r["left_at_enter"]} of {r["of"]} tokens, slowest word {r["worst_step"] * 1000:.0f} ms' if way == "stream" else
                     f'  {len(r["notes"])} notes, latest finished {max(0, r["late"]):.1f} s behind the typing' if way == "think" else "")
            print(f'{name:10} {way:7} {r["passed"]:2}/{r["of_checks"]:<2}  first token after Enter {r["first"]:5.2f} s  done after {r["total"]:5.1f} s  (typing took {typing:.0f} s){extra}', flush=True)
        if "cold" in ways and "stream" in ways: print(f'           stream wrote the same text as cold: {res[name + "/cold"]["text"] == res[name + "/stream"]["text"]}', flush=True)
    out = ROOT / "ide/bench/results"; out.mkdir(parents=True, exist_ok=True)
    out = out / time.strftime("kvstream-gpu-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
