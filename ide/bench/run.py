"""Cost and quality of building a stream-of-consciousness prompt two ways: sent whole (prompt mode) and built while it
is typed (auto mode, which notices the thinking aloud and starts building). Real API, real money: about $1-3 a run.
  .venv/bin/python ide/bench/run.py [task ...]     needs a Skis server on :8799 started with the key (see CLAUDE.md)
Cost is dollars from stream/usage.jsonl, not tokens: a Haiku token and a Fable token differ 80x."""
import json, os, pathlib, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(pathlib.Path(__file__).parent)); from tasks import TASKS, RUNNER

ROOT = pathlib.Path(__file__).resolve().parents[2]; M = ROOT / "ide/extension/media"; U = ROOT / "stream/usage.jsonl"
OUT = ROOT / "ide/bench/results"; OUT.mkdir(exist_ok=True)
MODES = os.environ.get("MODES", "prompt,files").split(",")          # prompt = sent whole; never | files | always = built live with that rule for builders side by side
ENGINE, WANT = os.environ.get("ENGINE", "api"), os.environ.get("WANT", "auto")      # who builds (api | claude | opencode) and which model is picked (auto | haiku | opus | fable)
page = "<!doctype html><html><head><meta charset='utf-8'><style>" + (M / "view.css").read_text() + "</style></head><body>" + (M / "view.html").read_text() + "".join(
    f"<script>{p.read_text()}</script>" for p in (M / "parse.js", ROOT / "ide/test/shim.js", M / "view.js")) + "</body></html>"
H = pathlib.Path(tempfile.mkdtemp()) / "h.html"; H.write_text(page)
rows = lambda: [json.loads(l) for l in U.read_text().splitlines()] if U.exists() else []
STATE = """(() => { const t = __es.turns[__es.turns.length - 1] || {}; return { ask: !!__es.pending(), big: __es.big, flow: __es.flow,
  done: !!t.sealed && (t.runs || []).length > 0 && t.runs.every(r => !r.busy) && !__es.running && !__es.addQ.length && !t.needs && !t.waits,
  runs: (t.runs || []).map(r => [r.head.tier || '', r.head.model || '']), files: Object.assign({}, __files), edits: window.__edits || 0, missed: window.__missed || 0, lanes: window.__lanes || 0, clash: window.__clash || 0, merged: window.__merged || [], before: window.__before || null, fixes: window.__fixes === undefined ? 'none' : window.__fixes, ahead: window.__ahead || 0 }; })()"""


def build(pw, text, mode):
    n0, t0 = len(rows()), time.time()
    b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 560, "height": 900}); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"file://{H}?server=http://localhost:8799&engine={ENGINE}"); pg.wait_for_timeout(400)
    pg.evaluate(f"__es.setMode('{'prompt' if mode == 'prompt' else 'auto'}'); __es.want = '{WANT}'; __es.par = '{mode if mode != 'prompt' else 'files'}'; Object.assign(__es.fast, {os.environ.get('FAST', '{}')})"); pg.locator("#in").focus()
    pg.keyboard.type(text + " ", delay=75); typed = time.time() - t0            # about 130 words a minute
    flowed = pg.evaluate("__es.flow"); pg.wait_for_timeout(int(float(os.environ.get("PAUSE", "0")) * 1000)); typed = time.time() - t0; pg.keyboard.press("Enter"); s = {}; entered = time.time()
    for i in range(1600):
        pg.wait_for_timeout(250); s = pg.evaluate(STATE)
        if s["ask"] or s["big"]: pg.keyboard.press("Meta+n"); continue          # commands are not run here: the checks do the running
        if s["done"] and i > 3: break
    b.close(); new = rows()[n0:]
    return {"after": [[round(r["t"] - entered, 1), r["call"], r["model"].replace("claude-", ""), r["out"]] for r in new if r["t"] > entered - 1], "files": s.get("files", {}), "before": s.get("before"), "fixes": s.get("fixes"), "ahead": s.get("ahead"), "runs": s.get("runs"), "edits": s.get("edits"), "missed": s.get("missed"), "lanes": s.get("lanes"), "clash": s.get("clash"), "merged": s.get("merged"), "flowed": flowed, "errors": errs, "typed_s": round(typed), "after_enter_s": round(time.time() - t0 - typed, 1),
            "calls": len(new), "usd": round(sum(r.get("usd", 0) for r in new), 4), "usd_read": round(sum(r.get("usd", 0) for r in new if r["call"] == "split"), 4), "checks": [r.get("usd") for r in new if r["call"] == "check"], "merges": sum(r["call"] == "merge" for r in new),
            "in": sum(r["in"] + r.get("read", 0) + r.get("write", 0) for r in new), "cached": sum(r.get("read", 0) for r in new), "out": sum(r["out"] for r in new), "models": sorted({r["model"].replace("claude-", "") for r in new if r["call"] != "split"})}


def check(files, checks):
    d = pathlib.Path(tempfile.mkdtemp())
    for p, t in files.items():
        f = d / p; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(t)
    (d / "_checks.py").write_text(checks); (d / "_run.py").write_text(RUNNER)
    try:
        r = subprocess.run([sys.executable, "-I", str(d / "_run.py"), str(d), str(d / "_checks.py")], capture_output=True, text=True, timeout=60, cwd=d)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:
        return [["checks did not run: " + type(e).__name__, False]]


if __name__ == "__main__":
    if ENGINE == "opencode": sys.exit("skipped: OpenCode is not used as a builder (the user wants its interface, not its agent)")
    names = sys.argv[1:] or list(TASKS); res = {}
    with sync_playwright() as pw:
        for name in names:
            for mode in MODES:
                r = build(pw, TASKS[name]["prompt"], mode); c = check(r["files"], TASKS[name]["checks"]); r["passed"], r["of"], r["failed"] = sum(ok for _, ok in c), len(c), [n for n, ok in c if not ok]
                if r.get("before") is not None:
                    c0 = check(r["before"], TASKS[name]["checks"]); r["passed_before"], r["failed_before"] = sum(ok for _, ok in c0), [n for n, ok in c0 if not ok]
                    r["final_changed"] = sorted(p for p in set(r["before"]) | set(r["files"]) if r["before"].get(p) != r["files"].get(p))
                res[f"{name}/{mode}"] = r
                if os.environ.get("SHOW_AFTER"): print("   calls finishing after Enter (s, call, model, tokens out):", r["after"], flush=True)
                fp = "before final pass %d/%d, it changed %s  " % (r["passed_before"], r["of"], ", ".join(r["final_changed"]) or "nothing") if "passed_before" in r else ""
                fp += ("check found %d  " % len(r["fixes"]) if isinstance(r.get("fixes"), list) else "") + ("checked ahead of Enter  " if r.get("ahead") else "")
                print(f'{name:10} {"one shot" if mode == "prompt" else "live/" + mode:11} {r["passed"]:2}/{r["of"]:<2}  ${r["usd"]:.4f} (reading ${r["usd_read"]:.4f})  {r["calls"]:2} calls  in {r["in"]:6} (cached {r["cached"]:6}) out {r["out"]:5}  '
                      f'wait after Enter {r["after_enter_s"]:5}s  edits {r["edits"]} missed {r["missed"]} builders at once {r["lanes"]} clashes {r["clash"]} merged {",".join(r["merged"] or []) or "-"}  {",".join(r["models"])}  {fp}{"" if not r["failed"] else "FAILED: " + "; ".join(r["failed"])[:150]}', flush=True)
    (OUT / time.strftime(f"%Y%m%d-%H%M%S-{ENGINE}-{WANT}.json")).write_text(json.dumps(res, indent=1))
