"""The six repository tasks of repos.py through the real engine (spotter/live.py), typed in real time at 130 words a minute.

Dry sessions: the draft stays in memory, the repositories are never written, so all six run side by side.
  .venv/bin/python experiments/livebench.py <name> [pause=<s>] [confirm=always|tail] [think_confirm=0] [chunk=<n>] [pause_check=0] [task ...]
pause: seconds between the last word and Enter (0 = Enter straight after the last word)."""
import sys, json, time, pathlib, threading
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "spotter")); sys.path.insert(0, str(ROOT / "experiments"))
import agent as A, live, repos as R


def one(ag, name, pause, opts, res):
    task = R.TASKS[name]; d = R.REPOS / name.split("/")[0]; s = live.open_session(ag, d, dry=True, **opts); w = task["prompt"].split()
    for i in range(1, len(w) + 1): s.typed(" ".join(w[:i]) + " "); time.sleep(R.PER_WORD)
    if pause: s.typed(task["prompt"], pause=pause >= 1.2) if pause < 1.2 else (time.sleep(1.2), s.typed(task["prompt"], pause=True), time.sleep(pause - 1.2))
    s.enter(task["prompt"]); n = 0; done = None; turns = []; before = True; looks = [0, 0]
    while not done:
        r = s.poll(n, 15); n = r["next"]
        for e in r["events"]:
            if e["t"] == "applied": before = False
            elif e["t"] == "look": looks[0 if before else 1] += 1
            elif e["t"] == "turn": turns.append(e)
            elif e["t"] == "error": print(name, "ERROR", e["text"][:200], flush=True)
            elif e["t"] == "done": done = e
        if r["closed"]: break
    read = lambda p: s.over[s.path(p)] if s.path(p) in s.over and s.over[s.path(p)] is not None else (d / p).read_text(errors="replace")
    c = R.check(d, [(nm, (lambda f: lambda r_: f(read))(f)) for nm, f in task["checks"]]); tot = lambda k: sum(t[k] for t in turns)
    res[name] = {**(done or {}), "passed": sum(ok for _, ok in c), "of": len(c), "failed_checks": [nm for nm, ok in c if not ok], "looks": looks,
                 "cache": round(tot("read") / max(1, tot("read") + tot("write") + tot("fresh")), 3), "tokens": {k: tot(k) for k in ("read", "write", "fresh", "out")}, "turn_ms": [t["ms"] for t in turns], "diff": s.diff(),
                 "after": {s.rel(q): v for q, v in s.over.items() if v is not None and v != s.orig.get(q)}}
    x = res[name]; felt = x.get("landed_ms") or x.get("wait_ms", 0)
    print(f'{name:17} {x["passed"]:2}/{x["of"]:<2} ${x.get("usd", 0):.3f}  done {x.get("wait_ms", 0) / 1000:5.1f} s  last edit {x.get("landed_ms", 0) / 1000:5.1f} s  drafted {x.get("drafted")} after Enter {x.get("fixed")}  looks {looks[0]}/{looks[1]}  '
          f'turns {x.get("turns")} (slowest {max(x["turn_ms"] or [0]) / 1000:.1f} s)  cache {x["cache"]:.0%}  {"FAILED: " + "; ".join(x["failed_checks"])[:100] if x["failed_checks"] else ""}', flush=True)
    s.close()


if __name__ == "__main__":
    args = sys.argv[1:]; label = args.pop(0); kv = dict(a.split("=", 1) for a in args if "=" in a); names = [a for a in args if a in R.TASKS] or list(R.TASKS)
    pause = float(kv.pop("pause", 0)); opts = {k: (v if k in ("confirm", "effort") else bool(int(v)) if k in ("think_confirm", "pause_check") else int(v)) for k, v in kv.items()}
    ag = A.AnthropicAgent("claude-opus-5-5"); res = {}; th = [threading.Thread(target=one, args=(ag, n, pause, opts, res)) for n in names]
    for i in range(0, len(th), 2):                                          # two at a time: six at once were throttled into 30 s turns
        [t.start() for t in th[i:i + 2]]; [t.join() for t in th[i:i + 2]]
    v = list(res.values()); m = lambda f: sum(f(x) for x in v) / max(1, len(v))
    print(f'== {label}: passed {sum(x["passed"] for x in v)}/{sum(x["of"] for x in v)}  mean done {m(lambda x: x.get("wait_ms", 0)) / 1000:.1f} s  mean felt (last edit, or done if none) {m(lambda x: (x.get("landed_ms") or 0)) / 1000:.1f} s  '
          f'${sum(x.get("usd", 0) for x in v):.2f}  cache {m(lambda x: x["cache"]):.0%}', flush=True)
    out = ROOT / "ide/bench/results" / time.strftime(f"live-{label}-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
