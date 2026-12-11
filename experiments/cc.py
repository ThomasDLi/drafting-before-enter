"""The six repository tasks of repos.py given whole to headless Claude Code (the baseline someone would really use).

Billed to the Claude plan it is signed in with (the API key is taken out of its environment). It edits the repository
in place; the diff is saved and every change is put back. Wait = the whole run, since nothing starts before Enter.
  .venv/bin/python experiments/cc.py [model] [task ...]"""
import sys, os, json, time, pathlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "experiments"))
import repos as R

def changed(d):
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=d, capture_output=True, text=True).stdout.splitlines()
    return {l[3:] for l in out}

if __name__ == "__main__":
    args = sys.argv[1:]; model = args.pop(0) if args and args[0] in ("opus", "sonnet", "fable", "haiku") else "opus"; names = [a for a in args if a in R.TASKS] or list(R.TASKS); res = {}
    EFFORT = next((a.split("=")[1] for a in args if a.startswith("effort=")), "")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "ANTHROPIC_API_KEY"}
    for name in names:
        d = R.REPOS / name.split("/")[0]; before = changed(d); t = time.time()
        try:
            r = subprocess.run(["claude", "-p", R.TASKS[name]["prompt"], "--model", model, "--permission-mode", "acceptEdits", "--output-format", "json"] + (["--effort", EFFORT] if EFFORT else []), cwd=d, env=env, capture_output=True, text=True, timeout=900)
            wait = time.time() - t; meta = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
        except Exception as e:
            print(name, "FAILED", type(e).__name__, str(e)[:200], flush=True); continue
        files = sorted(changed(d) - before); c = R.check(d, R.TASKS[name]["checks"])
        diff = subprocess.run(["git", "diff", "--", *files], cwd=d, capture_output=True, text=True).stdout if files else ""
        new = [f for f in files if subprocess.run(["git", "ls-files", "--error-unmatch", f], cwd=d, capture_output=True).returncode]
        res[name] = {"wait": round(wait, 1), "passed": sum(ok for _, ok in c), "of": len(c), "failed": [n for n, ok in c if not ok], "files": files, "diff": diff, "after": {f: (d / f).read_text(errors="replace") for f in files if (d / f).is_file()}, "new": {f: (d / f).read_text(errors="replace")[:20000] for f in new},
                     "turns": meta.get("num_turns"), "usd_notional": meta.get("total_cost_usd"), "said": str(meta.get("result", ""))[:600]}
        print(f'{name:17} {res[name]["passed"]:2}/{res[name]["of"]:<2}  wait {wait:5.1f} s  {len(files)} files  turns {meta.get("num_turns")}  notional ${meta.get("total_cost_usd") or 0:.2f}  {"FAILED: " + "; ".join(res[name]["failed"])[:100] if res[name]["failed"] else ""}', flush=True)
        tracked = [f for f in files if f not in new]
        if tracked: subprocess.run(["git", "checkout", "--", *tracked], cwd=d)
        for f in new: (d / f).unlink(missing_ok=True)
    v = list(res.values())
    if v: print(f'== claude code {model} {EFFORT}: passed {sum(x["passed"] for x in v)}/{sum(x["of"] for x in v)}  mean wait {sum(x["wait"] for x in v) / len(v):.1f} s')
    out = ROOT / "ide/bench/results" / time.strftime(f"cc-{model}-{EFFORT or 'default'}-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
