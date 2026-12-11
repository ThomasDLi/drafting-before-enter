"""explore.py on repositories people really use: Linux (97k files, C), React (7k, JS), Electron (3k, C++/TS), in .repos/.

Six change requests of the kind someone makes while trying an idea: thinking aloud, no file named. Same two ways:
  cold      the whole prompt at Enter, then search, read, edit
  explore   the words arrive while typed; search and read only until Enter, then edit
The clock counts the model's turns AND the time the searches take (a grep over the kernel is seconds).
None of this is compiled or run: the checks only look for the right text in the right files. They are weak.
The repositories are edited in place and every touched file is put back after the run; the diff is kept in the results.
  .venv/bin/python experiments/repos.py [model] [cold|explore] [task ...]        real API"""
import sys, re, json, time, pathlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "spotter")); sys.path.insert(0, str(ROOT / "experiments"))
import agent as A, stream as S, explore as E

REPOS = ROOT / ".repos"; PER_WORD, LEAST = E.PER_WORD, E.LEAST
has = lambda f, pat, n=1: len(re.findall(pat, f)) >= n
QL_VOL = ["ql/experimental/credit/cdsoption.hpp", "ql/experimental/swaptions/irregularswaption.hpp", "ql/instruments/doublebarrieroption.hpp", "ql/instruments/vanillaoption.hpp", "ql/instruments/capfloor.hpp",
          "ql/instruments/barrieroption.hpp", "ql/instruments/swaption.hpp", "ql/instruments/softbarrieroption.hpp", "ql/instruments/inflationcapfloor.hpp"]
TASKS = {
 "linux/vmstat": {"prompt": "okay so i think my workload is running into the limit on how many memory mappings a process can have the max map count sysctl and the mmap calls just fail with enomem and i cant tell how often "
                            "so i want a counter for it in proc vmstat add a new vm event call it MAP_COUNT_LIMIT_HIT hmm no thats long call it VMA_LIMIT_HIT and it should show up in vmstat as vma_limit_hit "
                            "put it right after the oom kill one in both places and then bump it everywhere the mm code compares the map count against the sysctl limit and bails out with enomem "
                            "the normal mmu paths the mmap one and the vma splitting ones dont bother with the nommu file and leave mremap alone its check is shaped differently "
                            "and dont change any of the conditions themselves just count when they fail",
   "checks": [("event after OOM_KILL in the enum", lambda r: has(r("include/linux/vm_event_item.h"), r"OOM_KILL,\s*\n\s*VMA_LIMIT_HIT,")),
              ("vmstat name", lambda r: has(r("mm/vmstat.c"), r'\[I\(VMA_LIMIT_HIT\)\]\s*=\s*"vma_limit_hit"')),
              ("vmstat name after oom_kill", lambda r: has(r("mm/vmstat.c"), r'"oom_kill",\s*\n\s*\[I\(VMA_LIMIT_HIT\)\]')),
              ("counted in mmap.c", lambda r: has(r("mm/mmap.c"), r"count_vm_event\(VMA_LIMIT_HIT\)")),
              ("counted in vma.c, three places", lambda r: has(r("mm/vma.c"), r"count_vm_event\(VMA_LIMIT_HIT\)", 3)),
              ("each count is followed by the failure", lambda r: all(re.search(r"count_vm_event\(VMA_LIMIT_HIT\);\s*\n\s*(return -ENOMEM|goto \w+);", r(f)) for f in ("mm/mmap.c", "mm/vma.c"))),
              ("conditions kept", lambda r: has(r("mm/vma.c"), r"map_count >= get_sysctl_max_map_count\(\)", 2) and has(r("mm/mmap.c"), r"mm->map_count > get_sysctl_max_map_count\(\)")),
              ("nommu and mremap untouched", lambda r: "VMA_LIMIT_HIT" not in r("mm/nommu.c") + r("mm/mremap.c")),
              ("first name not used", lambda r: "MAP_COUNT_LIMIT_HIT" not in r("include/linux/vm_event_item.h") + r("mm/vmstat.c"))]},
 "linux/slice": {"prompt": "right so my hunch is the latency spikes im seeing come from the scheduler giving the fair tasks such a short slice the base slice default is zero point seven milliseconds i want to try it at "
                           "three milliseconds hmm no thats a big jump start with one and a half milliseconds so change the default and theres a normalized twin of that variable right next to it that has to match "
                           "and fix the comment above it that states the default and dont touch the migration cost or anything else in there its nanoseconds remember",
   "checks": [("tunable is 1.5 ms", lambda r: has(r("kernel/sched/fair.c"), r"unsigned int sysctl_sched_base_slice\s*=\s*1500000ULL;")),
              ("normalized twin matches", lambda r: has(r("kernel/sched/fair.c"), r"normalized_sysctl_sched_base_slice\s*=\s*1500000ULL;")),
              ("comment says 1.5", lambda r: has(r("kernel/sched/fair.c"), r"\(default: 1\.50? msec")),
              ("old value gone", lambda r: "700000ULL" not in r("kernel/sched/fair.c") and "0.70 msec" not in r("kernel/sched/fair.c")),
              ("not 3 ms", lambda r: "3000000ULL" not in r("kernel/sched/fair.c")),
              ("migration cost untouched", lambda r: has(r("kernel/sched/fair.c"), r"sysctl_sched_migration_cost\s*=\s*500000UL;"))]},
 "react/yield": {"prompt": "so the scheduler gives the main thread back every five milliseconds and i want to see if longer slices help throughput on my page so make the default yield interval eight milliseconds "
                           "only the open source default leave the www and the native fb variants as they are and then i need to know how often it actually yields so in the function that decides whether to yield "
                           "to the host count every time it says yes both of the places it returns true and export a function that returns the count call it unstable_getYieldCount hmm no shorter unstable_yieldCount "
                           "and another one unstable_resetYieldCount that sets it back to zero and the other scheduler builds have to export the same two names or things break so the mock one gets real ones too "
                           "counting in its own should yield the post task one can just return zero and do nothing and the native one does whatever it does for the things it doesnt implement",
   "checks": [("default is 8 ms", lambda r: has(r("packages/scheduler/src/SchedulerFeatureFlags.js"), r"frameYieldMs = 8;")),
              ("www and native-fb kept", lambda r: has(r("packages/scheduler/src/forks/SchedulerFeatureFlags.www.js"), r"frameYieldMs = 10;") and has(r("packages/scheduler/src/forks/SchedulerFeatureFlags.native-fb.js"), r"frameYieldMs = 5;")),
              ("both names exported from the scheduler", lambda r: has(r("packages/scheduler/src/forks/Scheduler.js"), r"unstable_yieldCount") and has(r("packages/scheduler/src/forks/Scheduler.js"), r"unstable_resetYieldCount")),
              ("counted at both returns", lambda r: (lambda f: len(re.findall(r"\w*[yY]ield\w*(\+\+| \+= 1)|\+\+\w*[yY]ield\w*", f.split("function shouldYieldToHost")[1].split("\nfunction ")[0])) >= 2)(r("packages/scheduler/src/forks/Scheduler.js"))),
              ("first name not used", lambda r: "unstable_getYieldCount" not in r("packages/scheduler/src/forks/Scheduler.js")),
              ("mock exports both and counts", lambda r: (lambda f: "unstable_yieldCount" in f and "unstable_resetYieldCount" in f and len(re.findall(r"\w*[yY]ield\w*(\+\+| \+= 1)|\+\+\w*[yY]ield\w*", f)) >= 1)(r("packages/scheduler/src/forks/SchedulerMock.js"))),
              ("post task exports both", lambda r: (lambda f: has(f, r"export function unstable_yieldCount\(\)[^{]*\{\s*return 0;") and "unstable_resetYieldCount" in f)(r("packages/scheduler/src/forks/SchedulerPostTask.js"))),
              ("native exports both as not implemented", lambda r: has(r("packages/scheduler/src/forks/SchedulerNative.js"), r"unstable_yieldCount[^\n]*throwNotImplemented") and has(r("packages/scheduler/src/forks/SchedulerNative.js"), r"unstable_resetYieldCount[^\n]*throwNotImplemented"))]},
 "react/expire": {"prompt": "theres a timeout after which a starved transition gets forced through its five seconds and for my app thats way too long the ui sits there stale so i want to try two seconds hmm actually "
                            "lets not be that aggressive three seconds its a feature flag i think and every variant of the flags file has its own copy the native ones the test renderer ones the www one so change "
                            "all of them they have to agree and leave the sync one at two fifty everywhere dont touch anything else",
   "checks": [("main flags", lambda r: has(r("packages/shared/ReactFeatureFlags.js"), r"transitionLaneExpirationMs = 3000;"))] +
             [(f"fork {n}", (lambda n: lambda r: has(r(f"packages/shared/forks/ReactFeatureFlags.{n}.js"), r"transitionLaneExpirationMs = 3000;"))(n)) for n in ("native-fb", "native-oss", "test-renderer", "test-renderer.native-fb", "test-renderer.www", "www-dynamic")] +
             [("sync kept everywhere", lambda r: all(has(r(f), r"syncLaneExpirationMs = 250;") for f in ["packages/shared/ReactFeatureFlags.js"] + [f"packages/shared/forks/ReactFeatureFlags.{n}.js" for n in ("native-fb", "native-oss", "test-renderer", "test-renderer.native-fb", "test-renderer.www", "www-dynamic")])),
              ("no 2000 or 5000 left", lambda r: not any(re.search(r"transitionLaneExpirationMs = (2000|5000);", r(f)) for f in ["packages/shared/ReactFeatureFlags.js"] + [f"packages/shared/forks/ReactFeatureFlags.{n}.js" for n in ("native-fb", "native-oss", "test-renderer", "test-renderer.native-fb", "test-renderer.www", "www-dynamic")]))]},
 "electron/cancel": {"prompt": "in the message box dialog when you dont say which button is the cancel one it guesses by looking for a button labelled cancel or no and my app uses other words so i want it to also "
                               "recognise close and dismiss hmm actually not close a close button can mean other things so just dismiss and abort added to cancel and no and it should ignore spaces around "
                               "the label when it compares so trim it and the api docs for the dialog say which labels it looks for in two places i think update both to list the new ones too "
                               "and dont change how the default id thing works",
   "checks": [("dismiss and abort recognised", lambda r: has(r("lib/browser/api/dialog.ts"), r"'dismiss'") and has(r("lib/browser/api/dialog.ts"), r"'abort'")),
              ("cancel and no kept", lambda r: has(r("lib/browser/api/dialog.ts"), r"'cancel'") and has(r("lib/browser/api/dialog.ts"), r"'no'")),
              ("close not added", lambda r: "'close'" not in r("lib/browser/api/dialog.ts").split("const messageBox = ")[1].split("AbortSignal processing")[0]),
              ("label trimmed", lambda r: ".trim()" in r("lib/browser/api/dialog.ts").split("const messageBox = ")[1].split("AbortSignal processing")[0]),
              ("default id rule kept", lambda r: "cancelId = defaultId === 0 && buttons.length > 1 ? 1 : 0;" in r("lib/browser/api/dialog.ts")),
              ("docs updated in both places", lambda r: len(re.findall(r"(?i)dismiss", r("docs/api/dialog.md"))) >= 2 and len(re.findall(r"(?i)abort\"", r("docs/api/dialog.md"))) >= 2)]},
 "electron/devtools": {"prompt": "when you open the dev tools in their own window for the first time with nothing saved they come up tiny eight hundred by six hundred and i keep resizing them so change that starting size "
                                 "to twelve hundred by eight hundred hmm make it twelve eighty by eight hundred thats a normal laptop width keep the position at zero zero and nothing else",
   "checks": [("default bounds 1280 x 800", lambda r: has(r("shell/browser/ui/inspectable_web_contents.cc"), r"RectToDictionary\(gfx::Rect\{0, 0, 1280, 800\}\)")),
              ("old size gone", lambda r: "gfx::Rect{0, 0, 800, 600}" not in r("shell/browser/ui/inspectable_web_contents.cc")),
              ("not 1200", lambda r: "1200, 800" not in r("shell/browser/ui/inspectable_web_contents.cc"))]},
 # ---- QuantLib (C++): requests as an engineer who knows the library would write them. Behaviour is checked by experiments/quantcheck.py.
 "quantlib/maxvol": {"prompt": "Our crypto options desk keeps getting root-not-bracketed failures from implied volatility because the search stops at 400 percent vol. "
                               "Raise the default upper bound on the volatility search from 4.0 to 10.0 on every instrument that has an implied volatility method with that default: "
                               "vanilla, barrier, double barrier, soft barrier, caps and floors, swaptions, the inflation caps, and the experimental ones too. They all have to agree. "
                               "Leave the lower bound, the accuracy and the evaluation count alone, and don't touch the calibration helper, it has its own logic.",
   "checks": [("no 4.0 ceiling left", lambda r: not any("maxVol = 4.0" in r(f) for f in QL_VOL)),
              ("eleven defaults at 10.0", lambda r: sum(len(re.findall(r"maxVol = 10\.0\b", r(f))) for f in QL_VOL) == 11),
              ("lower bound kept", lambda r: has(r("ql/instruments/vanillaoption.hpp"), r"minVol = 1\.0e-7", 2)),
              ("calibration helper untouched", lambda r: "ShiftedLognormal ? 10.0 : 0." in r("ql/models/calibrationhelper.cpp"))]},
 "quantlib/sora": {"prompt": "I need a SORA overnight index for the Singapore dollar swaps we're adding. Model it on the other overnight indexes like KOFR: the name is SORA, zero fixing days, "
                             "Singapore dollar, the Singapore calendar, Actual/365 Fixed, and it takes an optional forwarding curve handle. Put it in its own header and source file next to the other "
                             "ibor indexes, include it from the all-in-one header there, and register the new files with every build system the project uses so nothing breaks in CI.",
   "checks": [("header declares the index", lambda r: has(r("ql/indexes/ibor/sora.hpp"), r"class Sora\s*:\s*public OvernightIndex")),
              ("source file", lambda r: has(r("ql/indexes/ibor/sora.cpp"), r'"SORA"')),
              ("in all.hpp", lambda r: "ql/indexes/ibor/sora.hpp" in r("ql/indexes/ibor/all.hpp")),
              ("CMake, both lists", lambda r: "indexes/ibor/sora.cpp" in r("ql/CMakeLists.txt") and "indexes/ibor/sora.hpp" in r("ql/CMakeLists.txt")),
              ("Autotools, both lists", lambda r: has(r("ql/indexes/ibor/Makefile.am"), r"sora\.hpp") and has(r("ql/indexes/ibor/Makefile.am"), r"sora\.cpp")),
              ("Visual Studio project", lambda r: has(r("QuantLib.vcxproj"), r"sora\.hpp") and has(r("QuantLib.vcxproj"), r"sora\.cpp")),
              ("Visual Studio filters", lambda r: has(r("QuantLib.vcxproj.filters"), r"sora\.hpp") and has(r("QuantLib.vcxproj.filters"), r"sora\.cpp"))]},
 "quantlib/holiday": {"prompt": "Korea just declared Friday 14 August 2026 a temporary public holiday, so the South Korean calendar is wrong for that date and our KRW swap schedules roll onto it. "
                                "Add it as a one-off holiday for both the settlement calendar and the stock exchange one, next to where the other one-off dates are handled, with a short comment. "
                                "The calendar tests carry full expected holiday lists for Korea, so update those too or they will fail.",
   "checks": [("in the calendar", lambda r: has(r("ql/time/calendars/southkorea.cpp"), r"d == 14\s*&&\s*m == August\s*&&\s*y == 2026")),
              ("both expected lists in the tests", lambda r: has(r("test-suite/calendars.cpp"), r"\{14, August, 2026\}", 2)),
              ("lists kept in date order", lambda r: has(r("test-suite/calendars.cpp"), r"\{14, August, 2026\},[^{]*\{17, August, 2026\}", 2))]},
 "quantlib/currency": {"prompt": "We're starting to book Mongolian trades, so add the Mongolian tugrik to the Asian currencies. ISO code MNT, numeric code 496, a hundred mongo to the unit, symbol MNT, "
                                 "and set it up the same way as the Kazakh tenge next to it, including the doc comment and the currency group tag. Don't change any other currency.",
   "checks": [("class declared", lambda r: has(r("ql/currencies/asia.hpp"), r"class MNTCurrency\s*:\s*public Currency")),
              ("documented with its codes", lambda r: has(r("ql/currencies/asia.hpp"), r"MNT; the numeric code is 496")),
              ("defined", lambda r: has(r("ql/currencies/asia.cpp"), r'"MNT",\s*496')),
              ("no other currency added or removed", lambda r: len(re.findall(r"class \w+Currency\s*:", r("ql/currencies/asia.hpp"))) == 30)]},
 "quantlib/speed": {"prompt": "I'm hedging gamma on short-dated options and need speed, the third derivative of the option value with respect to spot, on the Black calculator. "
                              "Add a speed method that takes the spot like gamma does and is consistent with it, so bumping spot and differencing gamma gives the same number. "
                              "Use the closed form rather than a numerical bump, document it like the other Greeks, and don't change any of the existing ones.",
   "checks": [("declared", lambda r: has(r("ql/pricingengines/blackcalculator.hpp"), r"Real speed\(Real spot\) const;")),
              ("documented", lambda r: has(r("ql/pricingengines/blackcalculator.hpp"), r"\*/\s*\n\s*(virtual )?Real speed\(")),
              ("defined", lambda r: has(r("ql/pricingengines/blackcalculator.cpp"), r"Real BlackCalculator::speed\(Real spot\) const")),
              ("gamma untouched", lambda r: has(r("ql/pricingengines/blackcalculator.cpp"), r"Real BlackCalculator::gamma\(Real spot\) const"))]},
 "quantlib/evals": {"prompt": "Our curve bootstraps on illiquid tenors run out of function evaluations in the one-dimensional solvers. The default cap is a hundred; make it two hundred and fifty. "
                              "It's a single shared default that the solvers and the iterative bootstrap all pick up, so change it in one place and make sure nothing else hard-codes the old number for the same purpose.",
   "checks": [("the shared default", lambda r: has(r("ql/math/solver1d.hpp"), r"#define MAX_FUNCTION_EVALUATIONS 250\b")),
              ("bootstrap still uses it", lambda r: "maxEvaluations = MAX_FUNCTION_EVALUATIONS" in r("ql/termstructures/iterativebootstrap.hpp"))]}}


def tool(d, name, a, entered, saved):
    safe = lambda p: (d / str(p or ".").lstrip("/")).resolve()
    try:
        if name == "grep":
            r = subprocess.run(["git", "grep", "-nIE", "-e", a["pattern"], "--", str(a.get("path") or ".").lstrip("/") or "."], cwd=d, capture_output=True, text=True, timeout=60).stdout.splitlines()
            return "\n".join(x[:220] for x in r[:60]) + (f"\n({len(r) - 60} more lines)" if len(r) > 60 else "") or "no matches"
        if name == "list_files":
            return "\n".join(sorted(x.name + ("/" if x.is_dir() else "") for x in safe(a.get("path")).iterdir() if x.name != ".git")[:300])
        if name == "read_file":
            lines = safe(a["path"]).read_text(errors="replace").split("\n"); s = max(1, int(a.get("start") or 1)); e = min(len(lines), int(a.get("end") or s + 399), s + 399)
            return "\n".join(f"{i}\t{lines[i - 1]}" for i in range(s, e + 1)) + (f"\n({len(lines)} lines in the file)" if e < len(lines) else "")
        if not entered: return "refused: they are still typing. Search and read only; edit after they press Enter."
        p = safe(a["path"])
        if d.resolve() not in p.parents: return "refused: outside the repository"
        saved.setdefault(p, p.read_text() if p.exists() else None)            # so the repository can be put back
        if name == "write_file": p.parent.mkdir(parents=True, exist_ok=True); p.write_text(a["content"]); return "written"
        text = p.read_text(); n = text.count(a["old"])
        if n != 1: return f"not done: old occurs {n} times, it must occur exactly once"
        p.write_text(text.replace(a["old"], a["new"])); return "edited"
    except Exception as e:
        return f"error: {type(e).__name__}: {str(e)[:200]}"


DRAFT = (E.BASE + " They are still typing. What they type reaches you in tool results; the listen tool waits for more. Work in three stages. "
         "1. Find and read the code the request touches. 2. As soon as a part of the request is clear and you have read the code for it, make that edit: it goes into a private draft "
         "that they do not see until Enter, so drafting costs nothing and an edit can be changed or undone with another edit when later words change it. Draft everything you can before they finish; "
         "do not wait for the end of the request, and do not invent what they have not said. When there is nothing left to read or draft, call listen. "
         "3. When they press Enter you get the whole request and the diff of your draft. Compare the two line by line: fix only what does not match what they finally said "
         "(undo anything they took back), and add what is still missing. If the draft already matches, reply 'done' at once without further tool calls.")


def drafted(d, saved):
    """The draft as a diff against the repository, for the check at Enter."""
    out = []
    for p, old in saved.items():
        rel = str(p.relative_to(d.resolve()))
        if old is None: out.append(f"new file {rel}:\n{p.read_text()}" if p.exists() else "")
        else: out.append(subprocess.run(["git", "diff", "--", rel], cwd=d, capture_output=True, text=True).stdout)
    return "\n".join(x for x in out if x) or "(the draft is empty: nothing has been edited yet)"


def build(ag, way, prompt, d, saved):
    words = prompt.split(); end = len(words) * PER_WORD; usd = 0.0; turns = 0; after = []; calls = {"before": [], "after": []}; searching = 0.0
    if way == "cold": clock, given, entered, first = end, len(words), True, prompt
    else: clock, given, entered = LEAST * PER_WORD, LEAST, False; first = "(I am typing; this is what I have so far)\n" + " ".join(words[:LEAST])
    msgs = [{"role": "user", "content": first}]; tools = E.TOOLS[:5] if way == "cold" else E.TOOLS; system = DRAFT if way == "draft" else E.WAYS[way]
    done = lambda: ("\n\n(They pressed Enter. That is everything. Make the changes now.)" if way != "draft" else
                    "\n\n(They pressed Enter. That is everything.)\n\nTHE WHOLE REQUEST AS TYPED:\n" + prompt + "\n\nYOUR DRAFT:\n" + drafted(d, saved) + "\n\nFix only what does not match; if it all matches reply 'done'.")
    for _ in range(120):
        msgs[-1] = dict(msgs[-1]); c = msgs[-1]["content"]
        if isinstance(c, list): c[-1] = dict(c[-1], cache_control={"type": "ephemeral"})
        t = time.time()
        with ag.client.messages.stream(model=ag.model, max_tokens=16000, system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}], tools=tools, messages=msgs,
                                       thinking={"type": "adaptive"}, output_config={"effort": "low"}) as s:
            r = s.get_final_message()
        dt = time.time() - t; clock += dt; turns += 1; u = r.usage
        usd += S.cost(ag.model, u.input_tokens, u.output_tokens, getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0)
        if isinstance(c, list): c[-1] = {k: v for k, v in c[-1].items() if k != "cache_control"}
        msgs.append({"role": "assistant", "content": r.content})
        if r.stop_reason != "tool_use":
            if entered: after.append(round(dt, 1)); break
            msgs.append({"role": "user", "content": [{"type": "text", "text": "(they are still typing: call listen)"}]}); continue
        out = []; heard = entered; was = entered; t = time.time()
        for b in r.content:
            if b.type != "tool_use": continue
            if b.name == "listen":
                if not entered and min(len(words), int(clock / PER_WORD)) - given < LEAST: clock = max(clock, min(len(words), given + LEAST) * PER_WORD)
                upto = min(len(words), int(clock / PER_WORD)); new = " ".join(words[given:upto]); given = upto; heard = True
                if given >= len(words) and not entered: entered = True; clock = max(clock, end); new += "\x00"
                out.append({"type": "tool_result", "tool_use_id": b.id, "content": new or "(They pressed Enter. That is everything.)"})
            else:
                out.append({"type": "tool_result", "tool_use_id": b.id, "content": tool(d, b.name, b.input, was or way == "draft", saved)}); calls["after" if was else "before"].append(b.name)
        took = time.time() - t; clock += took; searching += took                # the searches run on the same clock
        if was: after.append(round(dt + took, 1))
        if not heard:
            upto = min(len(words), int(clock / PER_WORD))
            if upto >= len(words): entered = True; out.append({"type": "text", "text": "(typed meanwhile) " + " ".join(words[given:]) + "\x00"}); given = upto
            elif upto - given >= 8: out.append({"type": "text", "text": "(typed meanwhile) " + " ".join(words[given:upto])}); given = upto
        if entered and not was:                                             # Enter: after this turn's edits, so the draft shown is complete
            tail = done()
            for o in out:
                k = "content" if o["type"] == "tool_result" else "text"
                if isinstance(o.get(k), str) and o[k].endswith("\x00"): o[k] = o[k][:-1] + tail
        msgs.append({"role": "user", "content": out})
    n = lambda k, names: sum(x in names for x in calls[k]); look = ("grep", "list_files", "read_file")
    return {"usd": round(usd, 4), "turns": turns, "wait": round(clock - end, 1), "typing": round(end), "after": after, "searching": round(searching, 1),
            "looked_before": n("before", look), "looked_after": n("after", look), "edits": n("after", ("edit_file", "write_file")), "drafted": n("before", ("edit_file", "write_file"))}


def check(d, checks):
    r = lambda p: (d / p).read_text(errors="replace"); out = []
    for name, f in checks:
        try: out.append([name, bool(f(r))])
        except Exception: out.append([name, False])
    return out


if __name__ == "__main__":
    args = sys.argv[1:]; model = args.pop(0) if args and args[0].startswith("claude-") else "claude-opus-5-5"
    ways = [w for w in args if w in ("cold", "explore", "draft")] or ["cold", "explore", "draft"]; names = [a for a in args if a in TASKS] or list(TASKS)
    if "selfcheck" in args:
        for name in names: c = check(REPOS / name.split("/")[0], TASKS[name]["checks"]); print(name, sum(ok for _, ok in c), "/", len(c), [n for n, ok in c if ok])
        sys.exit()
    ag = A.AnthropicAgent(model); res = {}
    for name in names:
        d = REPOS / name.split("/")[0]
        for way in ways:
            saved = {}
            try:
                r = build(ag, way, TASKS[name]["prompt"], d, saved)
                c = check(d, TASKS[name]["checks"]); r["passed"], r["of"], r["failed"] = sum(ok for _, ok in c), len(c), [n for n, ok in c if not ok]
                r["files"] = sorted(str(p.relative_to(d.resolve())) for p in saved)
                r["after"] = {str(p.relative_to(d.resolve())): p.read_text(errors="replace") for p in saved if p.exists()}   # what each touched file held, for building it later
                r["diff"] = subprocess.run(["git", "diff", "--", *r["files"]], cwd=d, capture_output=True, text=True).stdout if saved else ""; res[f"{name}/{way}"] = r
                print(f'{name:17} {way:8} {r["passed"]:2}/{r["of"]:<2} ${r["usd"]:.3f}  wait after Enter {r["wait"]:5.1f} s (typing {r["typing"]} s)  looked up before/after Enter {r["looked_before"]}/{r["looked_after"]}, '
                      f'{r["drafted"]} edits drafted, {r["edits"]} after Enter, {len(saved)} files, steps after Enter {r["after"]}  {"FAILED: " + "; ".join(r["failed"])[:130] if r["failed"] else ""}', flush=True)
            except Exception as e:
                print(f"{name:17} {way:8} FAILED {type(e).__name__} {str(e)[:200]}", flush=True)
            finally:
                for p, text in saved.items():                                # put the repository back
                    p.write_text(text) if text is not None else p.unlink(missing_ok=True)
    out = ROOT / "ide/bench/results" / time.strftime(f"repos-{model.replace('claude-', '')}-%Y%m%d-%H%M%S.json"); out.write_text(json.dumps(res, indent=1)); print(out)
