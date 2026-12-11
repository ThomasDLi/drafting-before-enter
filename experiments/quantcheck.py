"""Builds and runs what a benchmark run did to QuantLib: the text checks in repos.py only prove the right words are there.

For each quantlib/* entry of a results file (repos.py, livebench.py or cc.py; each saves `after`: the touched files' text)
the files are put into .repos/quantlib, the changed .cpp files of the library are compiled, a small hidden program for
the task is compiled against them and the prebuilt library (.repos/quantlib/build/ql/libQuantLib.a) and run, and the
tree is put back. Exit code 0 of that program = the change does what was asked.
  .venv/bin/python experiments/quantcheck.py <results.json> [...]      |  selfcheck  (the untouched tree must fail every one)"""
import sys, json, pathlib, subprocess, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]; QL = ROOT / ".repos/quantlib"; LIB = QL / "build/ql/libQuantLib.a"
CXX = ["clang++", "-std=c++17", "-O1", "-w", f"-I{QL}", f"-I{QL / 'build'}", "-I/opt/homebrew/include"]
OK = "#define OK(c) do { if (!(c)) { std::cout << \"FAILED: \" #c << std::endl; return 1; } } while (0)\n#include <iostream>\n#include <cmath>\nusing namespace QuantLib;\n"

PROGRAMS = {
 "maxvol": """#include <ql/instruments/vanillaoption.hpp>
#include <ql/pricingengines/vanilla/analyticeuropeanengine.hpp>
#include <ql/processes/blackscholesprocess.hpp>
#include <ql/termstructures/yield/flatforward.hpp>
#include <ql/termstructures/volatility/equityfx/blackconstantvol.hpp>
#include <ql/time/calendars/nullcalendar.hpp>
#include <ql/time/daycounters/actual365fixed.hpp>
#include <ql/quotes/simplequote.hpp>
#include <ql/exercise.hpp>
#include <ql/settings.hpp>
""" + OK + """int main() {
    Date today(8, December, 2026); Settings::instance().evaluationDate() = today; DayCounter dc = Actual365Fixed();
    auto spot = ext::make_shared<SimpleQuote>(100.0);
    Handle<YieldTermStructure> r(ext::make_shared<FlatForward>(today, 0.03, dc)), q(ext::make_shared<FlatForward>(today, 0.0, dc));
    auto proc = [&](Real v) { return ext::make_shared<BlackScholesMertonProcess>(Handle<Quote>(spot), q, r, Handle<BlackVolTermStructure>(ext::make_shared<BlackConstantVol>(today, NullCalendar(), v, dc))); };
    VanillaOption opt(ext::make_shared<PlainVanillaPayoff>(Option::Call, 110.0), ext::make_shared<EuropeanExercise>(today + 30));
    opt.setPricingEngine(ext::make_shared<AnalyticEuropeanEngine>(proc(6.0)));          // a 600% vol option, as on a small coin
    Real price = opt.NPV(), iv = 0;
    try { iv = opt.impliedVolatility(price, proc(0.5)); } catch (std::exception& e) { std::cout << "FAILED: " << e.what() << std::endl; return 1; }
    OK(std::fabs(iv - 6.0) < 1e-2);
    opt.setPricingEngine(ext::make_shared<AnalyticEuropeanEngine>(proc(0.3))); OK(std::fabs(opt.impliedVolatility(opt.NPV(), proc(0.5)) - 0.3) < 1e-3);   // ordinary vols still solve
    std::cout << "implied vol " << iv << std::endl; return 0;
}""",
 "sora": """#include <ql/indexes/ibor/all.hpp>
#include <ql/time/calendars/singapore.hpp>
#include <ql/time/daycounters/actual365fixed.hpp>
#include <ql/termstructures/yield/flatforward.hpp>
""" + OK + """int main() {
    Sora s; OK(s.familyName() == "SORA"); OK(s.fixingDays() == 0); OK(s.currency().code() == "SGD");
    OK(s.dayCounter().name() == Actual365Fixed().name()); OK(s.fixingCalendar().name() == Singapore().name()); OK(s.tenor() == Period(1, Days));
    Handle<YieldTermStructure> h(ext::make_shared<FlatForward>(Date(8, December, 2026), 0.03, Actual365Fixed()));
    Sora t(h); OK(!t.forwardingTermStructure().empty()); OK(ext::dynamic_pointer_cast<OvernightIndex>(t.clone(h)) != nullptr);
    std::cout << s.name() << std::endl; return 0;
}""",
 "holiday": """#include <ql/time/calendars/southkorea.hpp>
""" + OK + """int main() {
    Calendar a = SouthKorea(SouthKorea::Settlement), b = SouthKorea(SouthKorea::KRX); Date d(14, August, 2026);
    OK(a.isHoliday(d)); OK(b.isHoliday(d)); OK(a.isBusinessDay(Date(13, August, 2026))); OK(b.isBusinessDay(Date(13, August, 2026)));
    OK(a.isBusinessDay(Date(14, August, 2025))); OK(a.isBusinessDay(Date(13, August, 2027))); OK(a.isHoliday(Date(17, August, 2026)));
    OK(a.holidayList(Date(1, January, 2026), Date(31, December, 2026)).size() == 16 + 1);
    std::cout << "holidays in 2026: " << a.holidayList(Date(1, January, 2026), Date(31, December, 2026)).size() << std::endl; return 0;
}""",
 "currency": """#include <ql/currencies/asia.hpp>
""" + OK + """int main() {
    MNTCurrency c; OK(c.code() == "MNT"); OK(c.numericCode() == 496); OK(c.fractionsPerUnit() == 100); OK(!c.name().empty()); OK(c.symbol() == "MNT");
    OK(KZTCurrency().numericCode() == 398); OK(MYRCurrency().code() == "MYR"); OK(c != KZTCurrency());
    std::cout << c.name() << std::endl; return 0;
}""",
 "speed": """#include <ql/pricingengines/blackcalculator.hpp>
""" + OK + """int main() {
    for (int k = 0; k < 6; ++k) {
        Option::Type type = k % 2 ? Option::Put : Option::Call; Real strike = 90.0 + 10.0 * (k / 2), S = 100.0, growth = 1.02, sd = 0.25 * std::sqrt(0.2), df = 0.99, h = 1e-3;
        auto g = [&](Real s) { return BlackCalculator(type, strike, s * growth, sd, df).gamma(s); };     // the forward moves with the spot, as gamma(spot) assumes
        Real fd = (g(S + h) - g(S - h)) / (2 * h), sp = BlackCalculator(type, strike, S * growth, sd, df).speed(S);
        if (std::fabs(sp - fd) > 1e-5 * std::max(1.0, std::fabs(fd)) + 1e-9) { std::cout << "FAILED: speed " << sp << " but the bumped gamma gives " << fd << std::endl; return 1; }
        if (k == 0) std::cout << "speed " << sp << " bumped gamma " << fd << std::endl;
    }
    OK(BlackCalculator(Option::Call, 100.0, 100.0, 0.0, 1.0).speed(100.0) == 0.0);       // zero volatility: no convexity, as gamma returns
    return 0;
}""",
 "evals": """#include <ql/math/solvers1d/brent.hpp>
#include <ql/termstructures/iterativebootstrap.hpp>
""" + OK + """static_assert(MAX_FUNCTION_EVALUATIONS == 250, "the shared default");
int main() {
    int n = 0; Brent s; auto f = [&](Real x) { ++n; return x * x * x - 2.0; };
    OK(std::fabs(s.solve(f, 1e-12, 1.0, 0.0, 3.0) - std::cbrt(2.0)) < 1e-9);
    std::cout << "Brent used " << n << " evaluations, cap " << MAX_FUNCTION_EVALUATIONS << std::endl; return 0;
}""",
}
PROGRAMS["evals"] = PROGRAMS["evals"].replace("#include <ql/math/solvers1d/brent.hpp>", "#include <ql/math/solvers1d/brent.hpp>\n#include <ql/math/solvers1d/bisection.hpp>")


def run(task, after):
    """-> (ok, a line). after: {path in the tree: text}; {} tests the tree as it is."""
    saved = {}
    try:
        for rel, text in after.items():
            p = QL / rel; saved[p] = p.read_bytes() if p.exists() else None; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t); (t / "main.cpp").write_text(PROGRAMS[task]); objs = []
            for rel in after:
                if rel.startswith("ql/") and rel.endswith(".cpp"):
                    o = t / (rel.replace("/", "_") + ".o"); c = subprocess.run(CXX + ["-c", str(QL / rel), "-o", str(o)], capture_output=True, text=True, timeout=600)
                    if c.returncode: return False, f"{rel} does not compile: " + c.stderr.strip().splitlines()[0][:200]
                    objs.append(str(o))
            c = subprocess.run(CXX + [str(t / "main.cpp"), *objs, str(LIB), "-o", str(t / "a.out")], capture_output=True, text=True, timeout=600)
            if c.returncode: return False, "does not build: " + next((l for l in c.stderr.splitlines() if "error" in l), c.stderr.strip()[:200])[:220]
            r = subprocess.run([str(t / "a.out")], capture_output=True, text=True, timeout=120)
            return r.returncode == 0, (r.stdout.strip().splitlines() or [r.stderr.strip()[:200] or f"exit {r.returncode}"])[-1][:220]
    finally:
        for p, text in saved.items(): p.write_bytes(text) if text is not None else p.unlink(missing_ok=True)   # bytes: some files have Windows line ends


if __name__ == "__main__":
    if sys.argv[1:] == ["selfcheck"]:
        for task in PROGRAMS: print(f"{task:9}", *run(task, {}), flush=True)
        sys.exit()
    for f in sys.argv[1:]:
        res = json.loads(pathlib.Path(f).read_text()); n = ok = 0
        for name, r in res.items():
            if not name.startswith("quantlib/") or "after" not in r: continue
            task = name.split("/")[1]; good, line = run(task, r["after"]); r["runs"], r["run_line"] = good, line; n += 1; ok += good
            print(f'{name:28} {"RUNS  " if good else "BROKEN"} {line}', flush=True)
        pathlib.Path(f).write_text(json.dumps(res, indent=1)); print(f"== {pathlib.Path(f).name}: {ok}/{n} build and behave as asked", flush=True)
