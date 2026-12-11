"""Using the typing time to find and read code: change requests in a real repository (.kev/repo, ~3,000 files).

The requests are thinking aloud and never name a file, so the model has to look for the code first.
  cold      nothing happens until Enter; then the whole prompt, and the model searches, reads and edits
  explore   the words arrive while they are typed (as tool results, see interleave.py); until Enter the model may only
            search and read; edits are refused. At Enter it should already know where everything is.
Typing is simulated at 130 words a minute on a clock that advances by the real time each model turn takes.
Each run works on its own copy of the repository; hidden checks run there with the repo's own Python (.kev/venv).
  .venv/bin/python experiments/explore.py [model] [cold|explore] [task ...]        real API"""
import sys, os, json, time, pathlib, subprocess, shutil, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "spotter"))
import agent as A, stream as S

REPO = ROOT / ".kev/repo"; PY = ROOT / ".kev/venv/bin/python"
PER_WORD = 60 / 130; LEAST = 15
BASE = ("You change code in an existing repository for someone who thinks aloud: no punctuation, fillers, changes of mind. Later words override earlier ones. "
        "They do not say which file: find the code with grep, list_files and read_file, then change it with edit_file (or write_file for a new file). "
        "Follow the conventions of the code around it; use exactly the names, argument orders and values they say; keep everything that exists working. "
        "When everything they asked for is done, reply with one short line and stop. Do not ask questions.")
WAYS = {"cold": BASE,
        "explore": BASE + " They are still typing. What they type reaches you in tool results; the listen tool waits for more. Until they press Enter you may only search and read: "
                          "use that time to find and read every piece of code the request touches, and what calls it, so that at Enter you can make the edits at once without looking anything up. "
                          "edit_file and write_file are refused before Enter. When you have nothing left to look up, call listen."}
P = lambda **k: {"type": "object", "properties": {n: {"type": t} for n, t in k.items()}}
TOOLS = [{"name": "grep", "description": "Search file contents with an extended regular expression (grep -rnIE). path is a file or folder, default the whole repository. At most 60 matching lines.", "input_schema": {**P(pattern="string", path="string"), "required": ["pattern"]}},
         {"name": "list_files", "description": "List one folder (folders end with /).", "input_schema": P(path="string")},
         {"name": "read_file", "description": "Read a file with line numbers. start and end are line numbers; at most 400 lines a call.", "input_schema": {**P(path="string", start="integer", end="integer"), "required": ["path"]}},
         {"name": "edit_file", "description": "Replace one exact piece of text in a file. old must occur exactly once.", "input_schema": {**P(path="string", old="string", new="string"), "required": ["path", "old", "new"]}},
         {"name": "write_file", "description": "Write a complete file, replacing it if it exists.", "input_schema": {**P(path="string", content="string"), "required": ["path", "content"]}},
         {"name": "listen", "description": "Wait for the user to type more and return the new words.", "input_schema": P()}]

HEAD = '''import sys, json, pathlib, math
sys.path.insert(0, sys.argv[1]); R = []
src = lambda p: pathlib.Path(sys.argv[1], p).read_text()
def t(name, fn):
    try: R.append([name, bool(fn())])
    except BaseException as e: R.append([name, False])
close = lambda a, b: abs(a - b) < 1e-9
'''
TASKS = {
 "gpu": {"prompt": "okay so the bit that works out what a trial container costs per hour the gpu price table and so on i want to add a new gpu type to it the L40S at one dollar ninety five an hour hmm actually no "
                   "we are not getting those make it the A100 at two dollars ten an hour instead and forget the L40S and then next to the function that gives the hourly rate i want a new one called estimate_cost "
                   "that takes gpu then hours then trials which defaults to one and then full_ft defaulting to false like the others and it gives back a dict with hourly which is the hourly rate rounded to two "
                   "decimals and attempts which is how many attempts a trial can take so one normally and one plus the retries constant when its full weight and total which is the unrounded hourly rate times "
                   "hours times trials times attempts and only then rounded to two decimals oh and it should raise a ValueError if hours is zero or less or trials is under one",
         "checks": '''import kev.budget as B
t("A100 priced at 2.10", lambda: B.GPU_HOURLY["A100"] == 2.10)
t("no L40S", lambda: "L40S" not in B.GPU_HOURLY)
t("old prices kept", lambda: B.GPU_HOURLY["H200"] == 4.54 and B.GPU_HOURLY["T4"] == 0.59)
t("hourly_rate knows A100", lambda: close(B.hourly_rate("A100"), 2.10 + 4 * B.CPU_HOURLY + 196608 / 1024 * B.MEMORY_GIB_HOURLY))
t("estimate_cost keys", lambda: set(B.estimate_cost("A100", 2)) == {"hourly", "attempts", "total"})
t("hourly rounded", lambda: B.estimate_cost("H200", 1)["hourly"] == round(B.hourly_rate("H200"), 2))
t("total from the unrounded rate", lambda: B.estimate_cost("A100", 7, 3)["total"] == round(B.hourly_rate("A100") * 7 * 3, 2))
t("trials defaults to one", lambda: B.estimate_cost("T4", 5)["total"] == round(B.hourly_rate("T4") * 5, 2) and B.estimate_cost("T4", 5)["attempts"] == 1)
t("full weight counts retries", lambda: B.estimate_cost("H200:8", 2, 1, True)["attempts"] == 1 + B.FULL_FT_RETRIES and B.estimate_cost("H200:8", 2, 1, True)["total"] == round(B.hourly_rate("H200:8", True) * 2 * 3, 2))
t("full_ft by keyword", lambda: B.estimate_cost("H200", 1, full_ft=True)["attempts"] == 3)
def bad(*a):
    try: B.estimate_cost(*a)
    except ValueError: return True
    return False
t("hours must be positive", lambda: bad("H200", 0) and bad("H200", -1))
t("trials at least one", lambda: bad("H200", 1, 0))
t("compute_bound unchanged", lambda: close(B.compute_bound("H200", 3600, 2), B.hourly_rate("H200") * 2))
'''},
 "lease": {"prompt": "right the attempt lease thing where a running trial keeps a heartbeat and theres a function that says if the lease is none or ended or fresh or stale i want one more state in there "
                     "called expiring for when the heartbeat is getting old but its not stale yet say when its age is at least half of the stale limit hmm no half is too early make it two thirds of the stale "
                     "limit so at least two thirds and still under the limit is expiring and under two thirds is fresh like now and dont hardcode the number work it out from the constant and also add a "
                     "little function lease_age that takes the lease and now and gives the seconds since the heartbeat or None when theres no lease at all and the state function should use it "
                     "ended still wins over everything and oh add a constant for the fraction call it LEASE_EXPIRING and set it to two thirds as a float",
           "checks": '''import kev.budget as B
L = lambda age, **k: ({"heartbeat": 1000 - age, **k}, 1000)
t("none", lambda: B.lease_state(None, 5) == "none" and B.lease_state({}, 5) == "none")
t("ended wins", lambda: B.lease_state(*L(5000, ended=True)) == "ended")
t("fresh", lambda: B.lease_state(*L(100)) == "fresh")
t("fresh just under two thirds", lambda: B.lease_state(*L(599)) == "fresh")
t("not expiring at half", lambda: B.lease_state(*L(450)) == "fresh")
t("expiring at two thirds", lambda: B.lease_state(*L(600)) == "expiring")
t("expiring just under the limit", lambda: B.lease_state(*L(899)) == "expiring")
t("stale at the limit", lambda: B.lease_state(*L(900)) == "stale" and B.lease_state(*L(5000)) == "stale")
t("constant", lambda: isinstance(B.LEASE_EXPIRING, float) and close(B.LEASE_EXPIRING, 2 / 3))
t("lease_age", lambda: B.lease_age({"heartbeat": 40}, 100) == 60)
t("lease_age none", lambda: B.lease_age(None, 100) is None and B.lease_age({}, 100) is None)
def follows():
    old = B.LEASE_STALE; B.LEASE_STALE = 300
    try: return B.lease_state(*L(200)) == "expiring" and B.lease_state(*L(199)) == "fresh" and B.lease_state(*L(300)) == "stale"
    finally: B.LEASE_STALE = old
t("worked out from the constant", follows)
'''},
 "bins": {"prompt": "so for calibration we have the expected calibration error function the binned one and i want to be able to see the bins themselves so add a function calibration_bins taking conf correct "
                    "and bins equals ten same as that one and it returns a list with one dict per bin that has anything in it skip the empty ones each with lo and hi the edges and n the count and conf the "
                    "mean confidence and acc the mean correctness and gap which is the absolute difference of those two all plain python floats and n an int and it has to bin exactly the way the existing one "
                    "does including the last bin taking one point zero and then make the existing function use it so theres one copy of the binning its result must not change and then add "
                    "worst_calibration_error same arguments hmm no call it max_calibration_error thats the usual name which is the biggest gap of any bin and zero point zero when there are no rows",
          "checks": '''import numpy as np, kev.metrics as M
c = [0.05, 0.15, 0.15, 0.55, 0.95, 1.0, 1.0]; k = [0, 0, 1, 1, 1, 1, 0]
def old(conf, correct, bins=10):
    conf, correct = np.asarray(conf), np.asarray(correct, dtype=float)
    edges = np.linspace(0, 1, bins + 1); e = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf >= lo) & (conf < hi) if hi < 1 else (conf >= lo) & (conf <= hi)
        if m.any(): e += m.mean() * abs(correct[m].mean() - conf[m].mean())
    return float(e)
b = lambda: M.calibration_bins(c, k)
t("empty bins skipped", lambda: len(b()) == 4)
t("keys", lambda: all(set(x) == {"lo", "hi", "n", "conf", "acc", "gap"} for x in b()))
t("counts", lambda: [x["n"] for x in b()] == [1, 2, 1, 3])
t("last bin takes 1.0", lambda: b()[-1]["n"] == 3 and close(b()[-1]["hi"], 1.0) and close(b()[-1]["lo"], 0.9))
t("means", lambda: close(b()[1]["conf"], 0.15) and close(b()[1]["acc"], 0.5) and close(b()[1]["gap"], 0.35))
t("plain types", lambda: all(type(x["n"]) is int and all(type(x[f]) is float for f in ("lo", "hi", "conf", "acc", "gap")) for x in b()))
t("bins argument", lambda: len(M.calibration_bins(c, k, 2)) == 2 and [x["n"] for x in M.calibration_bins(c, k, bins=2)] == [3, 4])
t("ece unchanged", lambda: close(M.ece(c, k), old(c, k)) and close(M.ece(c, k, 5), old(c, k, 5)) and type(M.ece(c, k)) is float)
rng = np.random.default_rng(0); rc = rng.random(500); rk = rng.random(500) < rc
t("ece unchanged on random rows", lambda: all(close(M.ece(rc, rk, n), old(rc, rk, n)) for n in (3, 10, 15)))
t("ece uses calibration_bins", lambda: "calibration_bins(" in src("kev/metrics.py").split("def ece(")[1].split("\\ndef ")[0])
t("max_calibration_error", lambda: close(M.max_calibration_error(c, k), max(x["gap"] for x in b())) and type(M.max_calibration_error(c, k)) is float)
t("max is zero without rows", lambda: M.max_calibration_error([], []) == 0.0 and M.calibration_bins([], []) == [])
t("no worst_calibration_error", lambda: not hasattr(M, "worst_calibration_error"))
t("metrics still works", lambda: close(M.metrics([{"p": [0.2, 0.8], "label": 1, "type": "choice", "keys": ["a", "b"], "task": "t", "source": "s", "variant": "clean"}])["acc"], 1.0))
'''},
 "margin": {"prompt": "in the answers we send back for a choice question theres a confidence number the one thats zero at uniform and one at certainty i want a second number beside it the margin so add a function "
                      "margin_confidence that takes the list of probabilities normalises them the same way the others do and returns the top one minus the second one and one point zero when theres only one "
                      "option and then put it in the answer for choice questions under the key margin rounded the same way everything else in the answer is rounded and um put it on score answers too "
                      "hmm actually no a margin between levels means nothing leave score answers exactly as they are and noul ones too only choice gets it and ties are fine thats just zero "
                      "and all zeros counts as uniform like the others so zero there as well",
            "checks": '''import kev.api as A
t("margin", lambda: close(A.margin_confidence([0.7, 0.2, 0.1]), 0.5))
t("unsorted input", lambda: close(A.margin_confidence([0.1, 0.25, 0.65]), 0.4))
t("normalised first", lambda: close(A.margin_confidence([7, 2, 1]), 0.5))
t("one option", lambda: A.margin_confidence([0.3]) == 1.0)
t("tie is zero", lambda: A.margin_confidence([0.5, 0.5]) == 0.0 and close(A.margin_confidence([0.4, 0.4, 0.2]), 0.0))
t("all zeros is zero", lambda: A.margin_confidence([0, 0, 0]) == 0.0)
meta = [{"id": "c", "type": "choice", "keys": ["a", "b", "c"]}, {"id": "n", "type": "noul", "keys": ["false", "true"]}, {"id": "s", "type": "score", "keys": ["0", "1"], "legend": {"0": "x", "1": "y"}}]
out = lambda: A.to_answers([[0.123456, 0.7, 0.176544], [0.3, 0.7], [0.4, 0.6]], meta)
t("choice answer has margin", lambda: out()["c"]["margin"] == round(0.7 - 0.176544, 4))
t("choice answer keeps the rest", lambda: out()["c"]["choice"] == "b" and out()["c"]["confidence"] == A.round_prob(A.choice_confidence([0.123456, 0.7, 0.176544])) and set(out()["c"]) == {"type", "choice", "confidence", "probabilities", "margin"})
t("score answer unchanged", lambda: set(out()["s"]) == {"type", "score", "legend", "probabilities", "confidence"})
t("noul answer unchanged", lambda: out()["n"] == {"type": "noul", "noul": 0.7})
t("choice_confidence unchanged", lambda: close(A.choice_confidence([0.7, 0.2, 0.1]), (0.7 - 1 / 3) / (2 / 3)))
'''},
 "textkey": {"prompt": "theres a helper that normalises text before we hash it for dedup casefold and squash the whitespace and one that gives the sha of that and they live in the suite module and the data module "
                       "does the very same thing inline in two places because it cant import suite which is silly so move the two helpers into a new tiny module in the package call it text dot py "
                       "hmm no thats too generic call it textkey dot py with no imports from the rest of the package so anything can use it and keep the same two function names and docstrings and "
                       "suite should import them from there so everything that imports them from suite keeps working dont touch the scripts and the data module should call the digest helper in both "
                       "places instead of spelling it out and the sha values must not change at all",
             "checks": '''import hashlib, re
want = lambda s: hashlib.sha256(" ".join(s.casefold().split()).encode()).hexdigest()
def tk():
    import kev.textkey as T
    return T
t("new module", lambda: tk().normalise_text("  HeLLo \\n\\t World ") == "hello world")
t("digest", lambda: tk().text_digest("  HeLLo \\n\\t World ") == want("hello world") and tk().text_digest("Straße  X") == want("Straße  X"))
t("no kev/text.py", lambda: not pathlib.Path(sys.argv[1], "kev/text.py").exists())
t("textkey imports nothing from the package", lambda: not re.search(r"^\\s*(from|import)\\s+(kev|\\.)", src("kev/textkey.py"), re.M))
t("docstrings kept", lambda: "deduplication" in (tk().normalise_text.__doc__ or "") and "sha256" in (tk().text_digest.__doc__ or ""))
t("suite no longer defines them", lambda: "def normalise_text" not in src("kev/suite.py") and "def text_digest" not in src("kev/suite.py"))
t("suite imports them from textkey", lambda: re.search(r"from\\s+(kev)?\\.?textkey\\s+import[^\\n]*", src("kev/suite.py")) and "text_digest" in src("kev/suite.py") and "normalise_text" in src("kev/suite.py"))
t("data no longer spells it out", lambda: "casefold" not in src("kev/data.py"))
t("data uses the helper twice", lambda: src("kev/data.py").count("text_digest(") >= 2 and "textkey" in src("kev/data.py"))
t("data still parses", lambda: compile(src("kev/data.py"), "data.py", "exec") and compile(src("kev/suite.py"), "suite.py", "exec"))
t("data keeps the origin fields", lambda: src("kev/data.py").count('"text_sha256"') == 2 and '"row_sha256"' in src("kev/data.py"))
def via_suite():
    import kev.suite as U, kev.textkey as T
    return U.text_digest is T.text_digest and U.normalise_text is T.normalise_text and U.text_digest("A  b") == want("A  b")
t("still importable from suite", via_suite)
t("scripts untouched", lambda: "from kev.suite import digest, text_digest, write_json, write_jsonl" in src("scripts/build_documents_v1.py"))
'''}}


def base():
    """One clean copy of the repository's tracked files (large data files left out), cloned per run."""
    d = pathlib.Path(tempfile.gettempdir()) / "skis-explore-base"
    if not (d / "kev/budget.py").exists():
        for f in subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True).stdout.splitlines():
            s = REPO / f
            if s.is_file() and s.stat().st_size < 150_000: (d / f).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(s, d / f)
    return d


def tool(d, name, a, entered):
    safe = lambda p: (d / str(p or ".").lstrip("/")).resolve()
    try:
        if name == "grep":
            r = subprocess.run(["grep", "-rnIE", "--exclude-dir=.git", "--", a["pattern"], str(a.get("path") or ".").lstrip("/") or "."], cwd=d, capture_output=True, text=True, timeout=20).stdout.splitlines()
            return "\n".join(x[:220] for x in r[:60]) + (f"\n({len(r) - 60} more lines)" if len(r) > 60 else "") or "no matches"
        if name == "list_files":
            return "\n".join(sorted(x.name + ("/" if x.is_dir() else "") for x in safe(a.get("path")).iterdir())[:300])
        if name == "read_file":
            lines = safe(a["path"]).read_text().split("\n"); s = max(1, int(a.get("start") or 1)); e = min(len(lines), int(a.get("end") or s + 399), s + 399)
            return "\n".join(f"{i}\t{lines[i - 1]}" for i in range(s, e + 1)) + (f"\n({len(lines)} lines in the file)" if e < len(lines) else "")
        if not entered: return "refused: they are still typing. Search and read only; edit after they press Enter."
        p = safe(a["path"])
        if d.resolve() not in p.parents: return "refused: outside the repository"
        if name == "write_file": p.parent.mkdir(parents=True, exist_ok=True); p.write_text(a["content"]); return "written"
        text = p.read_text(); n = text.count(a["old"])
        if n != 1: return f"not done: old occurs {n} times, it must occur exactly once"
        p.write_text(text.replace(a["old"], a["new"])); return "edited"
    except Exception as e:
        return f"error: {type(e).__name__}: {str(e)[:200]}"


def build(ag, way, prompt, d):
    words = prompt.split(); end = len(words) * PER_WORD; usd = 0.0; turns = 0; after = []; calls = {"before": [], "after": []}; refused = 0
    if way == "cold": clock, given, entered, first = end, len(words), True, prompt
    else: clock, given, entered = LEAST * PER_WORD, LEAST, False; first = "(I am typing; this is what I have so far)\n" + " ".join(words[:LEAST])
    msgs = [{"role": "user", "content": first}]; tools = TOOLS[:5] if way == "cold" else TOOLS
    for _ in range(90):
        msgs[-1] = dict(msgs[-1]); c = msgs[-1]["content"]
        if isinstance(c, list): c[-1] = dict(c[-1], cache_control={"type": "ephemeral"})
        t = time.time()
        with ag.client.messages.stream(model=ag.model, max_tokens=16000, system=[{"type": "text", "text": WAYS[way], "cache_control": {"type": "ephemeral"}}], tools=tools, messages=msgs,
                                       thinking={"type": "adaptive"}, output_config={"effort": "low"}) as s:
            r = s.get_final_message()
        dt = time.time() - t; clock += dt; turns += 1; u = r.usage
        usd += S.cost(ag.model, u.input_tokens, u.output_tokens, getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0)
        if isinstance(c, list): c[-1] = {k: v for k, v in c[-1].items() if k != "cache_control"}
        msgs.append({"role": "assistant", "content": r.content})
        if entered: after.append(round(dt, 1))
        if r.stop_reason != "tool_use":
            if entered: break
            msgs.append({"role": "user", "content": [{"type": "text", "text": "(they are still typing: call listen)"}]}); continue
        out = []; heard = entered; was = entered
        for b in r.content:
            if b.type != "tool_use": continue
            if b.name == "listen":
                if not entered and min(len(words), int(clock / PER_WORD)) - given < LEAST: clock = max(clock, min(len(words), given + LEAST) * PER_WORD)      # wait for more typing
                upto = min(len(words), int(clock / PER_WORD)); new = " ".join(words[given:upto]); given = upto; heard = True
                if given >= len(words) and not entered: entered = True; clock = max(clock, end); new += "\n\n(They pressed Enter. That is everything. Make the changes now.)"
                out.append({"type": "tool_result", "tool_use_id": b.id, "content": new or "(They pressed Enter. That is everything.)"})
            else:
                res = tool(d, b.name, b.input, was); refused += res.startswith("refused: they"); calls["after" if was else "before"].append(b.name)
                out.append({"type": "tool_result", "tool_use_id": b.id, "content": res})
        if not heard:                                                       # what was typed while it searched rides along with the results
            upto = min(len(words), int(clock / PER_WORD))
            if upto >= len(words): entered = True; out.append({"type": "text", "text": "(typed meanwhile) " + " ".join(words[given:]) + "\n\n(They pressed Enter. That is everything. Make the changes now.)"}); given = upto
            elif upto - given >= 8: out.append({"type": "text", "text": "(typed meanwhile) " + " ".join(words[given:upto])}); given = upto
        msgs.append({"role": "user", "content": out})
    n = lambda k, names: sum(x in names for x in calls[k])
    return {"usd": round(usd, 4), "turns": turns, "wait": round(clock - end, 1), "typing": round(end), "after": after, "refused": refused,
            "looked_before": n("before", ("grep", "list_files", "read_file")), "looked_after": n("after", ("grep", "list_files", "read_file")), "edits": n("after", ("edit_file", "write_file"))}


def check(d, checks):
    f = d / "_checks.py"; f.write_text(HEAD + checks + "\nprint(json.dumps(R))\n")
    try:
        r = subprocess.run([str(PY), str(f), str(d)], capture_output=True, text=True, timeout=180, cwd=d)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:
        return [["checks did not run: " + type(e).__name__ + " " + (r.stderr[-300:] if "r" in dir() else ""), False]]


if __name__ == "__main__":
    args = sys.argv[1:]; model = args.pop(0) if args and args[0].startswith("claude-") else "claude-opus-5-5"
    ways = [w for w in args if w in WAYS] or list(WAYS); names = [a for a in args if a in TASKS] or list(TASKS)
    if "selfcheck" in args:                                                 # the untouched repository must fail, not crash
        for name in names: c = check(base(), TASKS[name]["checks"]); print(name, sum(ok for _, ok in c), "/", len(c), [n for n, ok in c if ok])
        sys.exit()
    ag = A.AnthropicAgent(model); res = {}; b = base()
    for name in names:
        for way in ways:
            d = pathlib.Path(tempfile.mkdtemp(prefix=f"skis-explore-{name}-{way}-")) / "repo"; subprocess.run(["cp", "-cR", str(b), str(d)], check=True)
            try:
                r = build(ag, way, TASKS[name]["prompt"], d)
            except Exception as e:
                print(f"{name:8} {way:8} FAILED {str(e)[:200]}", flush=True); continue
            c = check(d, TASKS[name]["checks"]); r["passed"], r["of"], r["failed"], r["dir"] = sum(ok for _, ok in c), len(c), [n for n, ok in c if not ok], str(d); res[f"{name}/{way}"] = r
            print(f'{name:8} {way:8} {r["passed"]:2}/{r["of"]:<2} ${r["usd"]:.3f}  wait after Enter {r["wait"]:5.1f} s (typing {r["typing"]} s)  looked up before/after Enter {r["looked_before"]}/{r["looked_after"]}, '
                  f'{r["edits"]} edits, turns after Enter {r["after"]}{"  refused " + str(r["refused"]) if r["refused"] else ""}  {"FAILED: " + "; ".join(r["failed"])[:120] if r["failed"] else ""}', flush=True)
    out = ROOT / "ide/bench/results" / time.strftime(f"explore-{model.replace('claude-', '')}-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
