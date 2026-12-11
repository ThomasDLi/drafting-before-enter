"""The user's typing as observations inside the model's own reasoning: interleaved thinking on a hosted model.

A model trained to think between tool calls is given a `listen` tool. Each call returns the words typed since the last
call; the model thinks, then listens again. So the prompt arrives the way tool results do, the conversation only ever
grows at its end (the prefix is cached), and nothing is cut into "thoughts" by anyone but the model.
  cold     the whole prompt in one request, at Enter
  listen   listen / think / listen ...; files may only be written once listen says the user pressed Enter
  draft    as listen, and files may be written (and rewritten) as soon as the model is sure of them
Typing is simulated at 130 words a minute on a clock: a model turn that takes 6 s finds 13 new words waiting.
  .venv/bin/python experiments/interleave.py [model] [task ...]      real API, about $2-4 for all eight tasks"""
import sys, json, time, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "spotter")); sys.path.insert(0, str(ROOT / "ide/bench"))
import agent as A, stream as S
_argv, sys.argv = sys.argv, ["x"]
import run as B
sys.argv = _argv

PER_WORD = 60 / 130; LEAST = 25                                           # seconds a word; listen waits for at least this many new words
BASE = ("You build software for someone who thinks aloud: no punctuation, fillers, changes of mind. Later words override earlier ones. "
        "Write every file with the write_file tool, complete, at the exact path they name; use exactly the names, argument orders and values they say. "
        "When everything they asked for is written, reply with one short line and stop. Do not ask questions.")
LISTEN = (" They are still typing. You hear them through the listen tool: each call returns the words typed since your last call. "
          "After each call, think about what it changes (names, argument orders, rules, edge cases, and what a change of mind replaces), then call listen again. "
          "Keep calling listen until it says they pressed Enter.")
WAYS = {"cold": BASE,
        "listen": BASE + LISTEN + " Do not write any file before that: only think and listen. Then write everything.",
        "draft": BASE + LISTEN + " You may write a file as soon as you are sure of it, and write it again when later words change it, so that little is left to do when they press Enter. "
                                 "Do not guess at what they have not said yet. After Enter, check every file against everything they said and fix what does not match."}
TOOLS = [{"name": "write_file", "description": "Write a complete file, replacing it if it exists.", "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
         {"name": "listen", "description": "Wait for the user to type more and return the new words.", "input_schema": {"type": "object", "properties": {}}}]


def build(ag, way, prompt):
    words = prompt.split(); end = len(words) * PER_WORD; files = {}; usd = 0.0; turns = 0; given = 0; after = []
    clock = end if way == "cold" else LEAST * PER_WORD                    # cold starts at Enter; the others when the first words exist
    msgs = [{"role": "user", "content": prompt if way == "cold" else "(I am starting to type. Call listen.)"}]
    tools = TOOLS[:1] if way == "cold" else TOOLS; entered = way == "cold"; wrote_before = 0
    for _ in range(60):
        msgs[-1] = dict(msgs[-1]); c = msgs[-1]["content"]                # one moving cache point: everything before this request's new part
        if isinstance(c, list): c[-1] = dict(c[-1], cache_control={"type": "ephemeral"})
        t = time.time()
        with ag.client.messages.stream(model=ag.model, max_tokens=20000, system=[{"type": "text", "text": WAYS[way], "cache_control": {"type": "ephemeral"}}], tools=tools, messages=msgs,
                                       thinking={"type": "adaptive"}, output_config={"effort": "low"}) as s:
            r = s.get_final_message()
        dt = time.time() - t; clock += dt; turns += 1; u = r.usage
        usd += S.cost(ag.model, u.input_tokens, u.output_tokens, getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0)
        if isinstance(c, list): c[-1] = {k: v for k, v in c[-1].items() if k != "cache_control"}
        msgs.append({"role": "assistant", "content": r.content})          # thinking blocks go back exactly as they came
        if entered: after.append(round(dt, 1))
        if r.stop_reason != "tool_use": break
        out = []
        for b in r.content:
            if b.type != "tool_use": continue
            if b.name == "write_file":
                files[str(b.input.get("path", "")).lstrip("./")] = str(b.input.get("content", "")); wrote_before += not entered
                out.append({"type": "tool_result", "tool_use_id": b.id, "content": "written"})
            else:
                if given < len(words) and min(len(words), int(clock / PER_WORD)) - given < LEAST: clock = max(clock, min(len(words), given + LEAST) * PER_WORD)   # wait for more typing
                upto = min(len(words), int(clock / PER_WORD)); new = " ".join(words[given:upto]); given = upto
                if given >= len(words) and not entered:
                    entered = True; clock = max(clock, end); new += "\n\n(They pressed Enter. That is everything.)"
                out.append({"type": "tool_result", "tool_use_id": b.id, "content": new or "(They pressed Enter. That is everything.)"})
        msgs.append({"role": "user", "content": out})
    return {"files": files, "usd": round(usd, 4), "turns": turns, "wait": round(clock - end, 1), "typing": round(end), "after": after, "wrote_before": wrote_before}


if __name__ == "__main__":
    args = sys.argv[1:]; model = args.pop(0) if args and args[0].startswith("claude-") else "claude-opus-5-5"
    ways = [w for w in args if w in WAYS] or list(WAYS); names = [a for a in args if a in B.TASKS] or list(B.TASKS)
    ag = A.AnthropicAgent(model); res = {}
    for name in names:
        for way in ways:
            try:
                r = build(ag, way, B.TASKS[name]["prompt"])
            except Exception as e:
                print(f"{name:10} {way:7} FAILED {str(e)[:160]}", flush=True); continue
            c = B.check(r["files"], B.TASKS[name]["checks"]); r["passed"], r["of"], r["failed"] = sum(ok for _, ok in c), len(c), [n for n, ok in c if not ok]; res[f"{name}/{way}"] = r
            print(f'{name:10} {way:7} {r["passed"]:2}/{r["of"]:<2}  ${r["usd"]:.3f}  wait after Enter {r["wait"]:5.1f} s  {r["turns"]:2} turns, files written before Enter: {r["wrote_before"]}, turns after Enter took {r["after"]}  '
                  f'{"FAILED: " + "; ".join(r["failed"])[:110] if r["failed"] else ""}', flush=True)
    out = ROOT / "ide/bench/results" / time.strftime(f"interleave-{model.replace('claude-', '')}-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
