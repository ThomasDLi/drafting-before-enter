"""Stream-of-consciousness coding tasks with hidden checks. Each prompt is written the way someone thinks aloud: no
punctuation, fillers, one change of mind. The checks are never shown to the builder."""

TASKS = {
 "expenses": {
  "prompt": "okay so i want a little python module called expenses.py for adding up what i spend um it should have a function summarize that takes a list of rows and each row is a dict with date like 2026-03-14 and category and amount "
            "and it gives back a dict with total and by_category and also by_month where the month key is like 2026-03 and round everything to two decimals oh and skip any row where the amount is missing or not a number "
            "then another function over_budget that takes the summary and a dict of budgets per category and returns the categories that went over actually no return them as a list sorted by how much they went over biggest first "
            "and a category with no budget is never over",
  "checks": '''
import expenses as m
rows = [{"date": "2026-03-14", "category": "food", "amount": 12.5}, {"date": "2026-03-20", "category": "food", "amount": 7.25}, {"date": "2026-04-01", "category": "rent", "amount": 900},
        {"date": "2026-04-02", "category": "fun", "amount": "x"}, {"date": "2026-04-03", "category": "fun"}, {"date": "2026-04-09", "category": "fun", "amount": 30.111}]
s = m.summarize(rows)
check("total", lambda: abs(s["total"] - 949.86) < 0.011)
check("by_category food", lambda: s["by_category"]["food"] == 19.75)
check("by_category fun rounded", lambda: s["by_category"]["fun"] == 30.11)
check("by_month key", lambda: s["by_month"]["2026-03"] == 19.75)
check("by_month april", lambda: abs(s["by_month"]["2026-04"] - 930.11) < 0.011)
check("bad rows skipped", lambda: set(s["by_category"]) == {"food", "rent", "fun"})
check("empty", lambda: m.summarize([])["total"] == 0)
check("over sorted by excess", lambda: list(m.over_budget(s, {"food": 10, "rent": 100, "fun": 50})) == ["rent", "food"])
check("no budget never over", lambda: list(m.over_budget(s, {"fun": 1000})) == [])
check("exactly on budget not over", lambda: list(m.over_budget(s, {"food": 19.75})) == [])
'''},
 "mdlite": {
  "prompt": "so i need a tiny markdown to html thing in python put it in mdlite.py with one function to_html that takes the text and returns html it should do headings with one two or three hashes and bold with two stars and italic with one star "
            "and links like square brackets then round brackets and um inline code with backticks and lists where lines start with a dash become a ul with li items and everything else is paragraphs separated by blank lines "
            "oh and escape angle brackets and ampersands in the text so nobody can sneak html in wait also code should not get bold or italic applied inside it and hmm no trailing newline at the end actually just join the blocks with a single newline",
  "checks": '''
import mdlite as m
h = m.to_html
check("h1", lambda: h("# Hi") == "<h1>Hi</h1>")
check("h3", lambda: h("### Deep") == "<h3>Deep</h3>")
check("paragraph", lambda: h("hello world") == "<p>hello world</p>")
check("bold", lambda: h("a **b** c") == "<p>a <strong>b</strong> c</p>")
check("italic", lambda: h("a *b* c") == "<p>a <em>b</em> c</p>")
check("link", lambda: h("[x](http://e.com)") == '<p><a href="http://e.com">x</a></p>')
check("code", lambda: h("use `x`") == "<p>use <code>x</code></p>")
check("code keeps stars", lambda: h("`a*b*c`") == "<p><code>a*b*c</code></p>")
check("escape", lambda: h("1 < 2 & 3") == "<p>1 &lt; 2 &amp; 3</p>")
check("list", lambda: h("- a\\n- b").replace("\\n", "") == "<ul><li>a</li><li>b</li></ul>")
check("blocks joined by one newline", lambda: h("# T\\n\\npara one\\n\\npara two") == "<h1>T</h1>\\n<p>para one</p>\\n<p>para two</p>")
check("no trailing newline", lambda: not h("x\\n\\n").endswith("\\n"))
'''},
 "shortener": {
  "prompt": "i need a little url shortener in python just in memory is fine make it shortener.py with a class Shortener and you call shorten with a long url and get back a short code like six characters letters and digits "
            "and the same url should always give the same code and then resolve takes a code and gives the url back and counts a click or returns None if it does not know the code and um top takes n and gives the n most clicked as pairs of code and clicks "
            "most clicked first oh and shorten should raise ValueError if the url does not start with http or https and also add a clicks method that takes a code and tells you the count actually make that return zero for an unknown code instead of failing "
            "and two different urls must never get the same code",
  "checks": '''
import shortener as m
s = m.Shortener()
a = s.shorten("https://example.com/a/very/long/path"); b = s.shorten("http://example.org")
check("code is 6 alnum", lambda: len(a) == 6 and a.isalnum())
check("same url same code", lambda: s.shorten("https://example.com/a/very/long/path") == a)
check("different codes", lambda: a != b)
check("resolve", lambda: s.resolve(a) == "https://example.com/a/very/long/path")
check("unknown is None", lambda: s.resolve("zzzzzz") is None)
s.resolve(a); s.resolve(b)
check("clicks", lambda: s.clicks(a) == 2 and s.clicks(b) == 1)
check("clicks unknown is zero", lambda: s.clicks("nope00") == 0)
check("top order", lambda: [tuple(x) for x in s.top(2)] == [(a, 2), (b, 1)])
check("top n", lambda: len(s.top(1)) == 1)
def bad():
    try: s.shorten("ftp://x"); return False
    except ValueError: return True
check("rejects non http", bad)
check("many urls unique", lambda: len({s.shorten(f"https://e.com/{i}") for i in range(500)}) == 500)
'''},
 "streaks": {
  "prompt": "okay so a habit tracker in python call the file streaks.py and there is a class Habits you add a habit by name with add and then tick takes the name and a date string like 2026-03-14 to say i did it that day "
            "and ticking the same day twice should not count twice and um streak takes the name and todays date and tells me how many days in a row i have done it counting back from today "
            "oh but if i have not done it today yet it should still count the run that ended yesterday and otherwise zero then longest gives the longest run ever for that habit "
            "and if the habit does not exist everything should raise KeyError wait also adding a habit that is already there should just do nothing not wipe it and give me a names method that lists the habits in alphabetical order",
  "checks": '''
import streaks as m
h = m.Habits(); h.add("run"); h.add("read")
for d in ["2026-03-10", "2026-03-11", "2026-03-12", "2026-03-12", "2026-03-14", "2026-03-15"]: h.tick("run", d)
check("streak today", lambda: h.streak("run", "2026-03-15") == 2)
check("streak not yet today", lambda: h.streak("run", "2026-03-16") == 2)
check("streak broken", lambda: h.streak("run", "2026-03-17") == 0)
check("longest", lambda: h.longest("run") == 3)
check("no ticks", lambda: h.streak("read", "2026-03-15") == 0 and h.longest("read") == 0)
check("month boundary", lambda: (h.tick("read", "2026-02-28"), h.tick("read", "2026-03-01"), h.streak("read", "2026-03-01"))[2] == 2)
h.add("run")
check("re-add keeps ticks", lambda: h.longest("run") == 3)
check("names sorted", lambda: list(h.names()) == ["read", "run"])
def missing(f):
    try: f(); return False
    except KeyError: return True
check("unknown tick", lambda: missing(lambda: h.tick("swim", "2026-03-01")))
check("unknown streak", lambda: missing(lambda: h.streak("swim", "2026-03-01")))
check("unknown longest", lambda: missing(lambda: h.longest("swim")))
'''},
 "ledger": {   # the long, digressive kind: asides, parentheses inside parentheses, a reversal, the requirements buried in the talk
  "prompt": "right so the thing i keep wanting and honestly every finance tool gets this wrong (dont get me started on the bank export it is csv in name only) is a tiny ledger in python ledger.py one class Ledger "
            "and the whole point is amounts are integer cents never floats because floats are how you end up a cent off and arguing with an accountant which i have done it is not fun anyway you post with post taking a date string like 2026-03-14 an account name and an amount in cents "
            "positive is money in negative is money out and balance takes an account and gives the sum (unknown account is just zero not an error i think thats the sane default you havent used it yet thats all) "
            "oh and balance should take an optional second argument a date so you can ask what it was as of that day inclusive which is the one thing i actually need for taxes "
            "then transfer takes from to amount and date and its two postings obviously but and this is the part people botch it has to be all or nothing so if the from account would go below zero it raises ValueError and NOTHING is recorded not half of it "
            "(i was going to say allow overdraft with a flag but no actually keep it strict simpler) and transfer of zero or a negative amount is also a ValueError same for post with a non integer amount like 12.5 that should be a TypeError wait no make that ValueError too keep it to one kind "
            "and then statement for an account gives me a list of tuples date amount running balance in date order and when two things are on the same day keep the order i posted them in dont reshuffle "
            "and accounts lists the account names alphabetically only ones that have at least one posting sorry this is a lot",
  "checks": '''
import ledger as m
L = m.Ledger()
L.post("2026-03-14", "cash", 5000); L.post("2026-03-10", "cash", 2000); L.post("2026-03-14", "cash", -1500)
check("balance", lambda: L.balance("cash") == 5500)
check("unknown account is zero", lambda: L.balance("nope") == 0)
check("balance as of date inclusive", lambda: L.balance("cash", "2026-03-10") == 2000 and L.balance("cash", "2026-03-13") == 2000 and L.balance("cash", "2026-03-14") == 5500)
def raises(f, kind=ValueError):
    try: f(); return False
    except kind: return True
    except Exception: return False
check("float amount is ValueError", lambda: raises(lambda: L.post("2026-03-15", "cash", 12.5)))
L.transfer("cash", "savings", 3000, "2026-03-16")
check("transfer moves money", lambda: L.balance("cash") == 2500 and L.balance("savings") == 3000)
check("overdraft raises", lambda: raises(lambda: L.transfer("cash", "savings", 9999, "2026-03-17")))
check("overdraft records nothing", lambda: L.balance("cash") == 2500 and L.balance("savings") == 3000 and len(L.statement("savings")) == 1)
check("zero transfer raises", lambda: raises(lambda: L.transfer("cash", "savings", 0, "2026-03-17")))
check("negative transfer raises", lambda: raises(lambda: L.transfer("cash", "savings", -5, "2026-03-17")))
st = [tuple(x) for x in L.statement("cash")]
check("statement order and running balance", lambda: st == [("2026-03-10", 2000, 2000), ("2026-03-14", 5000, 7000), ("2026-03-14", -1500, 5500), ("2026-03-16", -3000, 2500)])
check("accounts sorted, only used", lambda: list(L.accounts()) == ["cash", "savings"])
check("amounts stay integers", lambda: all(isinstance(x[1], int) and isinstance(x[2], int) for x in st))
'''},
}

# Whole projects: several files in folders, with look, behaviour, data and words described apart, so that builders can work side by side.
JS = """
import subprocess, os, re, json as _j
D = sys.argv[1]
def read(p):
    try: return open(os.path.join(D, p)).read()
    except Exception: return ""
def js(mod, body):
    r = subprocess.run(["node", "-e", "const m = require('./" + mod + "'); const out = (() => {" + body + "})(); console.log(JSON.stringify(out === undefined ? null : out))"], cwd=D, capture_output=True, text=True, timeout=20)
    if r.returncode: raise RuntimeError(r.stderr[-200:])
    return _j.loads(r.stdout.strip().splitlines()[-1])
"""
PROJECTS = {
 "board": {
  "prompt": "okay so i want a small kanban board as a plain web page no build step um put the page in index.html and the styles in css/style.css and the logic split in two files js/store.js for the data and js/app.js for the dom stuff "
            "so store.js should have functions createBoard that returns an object with three columns todo doing done each an empty list and addCard that takes the board a column name and a title and returns the new card with an id and the title "
            "and it trims the title and throws an Error on an empty title and moveCard takes the board the card id and a target column and moves it and returns true or false if the id is not found and removeCard takes the board and the id same idea true or false "
            "oh and counts takes the board and returns an object with the number of cards per column and make store.js work in node too so end it with module.exports when module exists because i want to test it "
            "for the look i want it calm dark theme by default with css variables on root called --bg --fg and --accent and the accent should be a teal like #2dd4bf actually no make it amber #f59e0b "
            "and three columns side by side with css grid and on screens narrower than 700px stack them in one column and cards get rounded corners "
            "and the page loads store.js before app.js and the columns in the html have ids col-todo col-doing col-done and theres an input with id new-card and a button with id add "
            "also save the board to localstorage under the key board in app.js and write a short README.md that says to just open index.html and lists the four files "
            "wait ids of cards should be unique even after removing one so use a counter not the length",
  "checks": JS + r"""
html, css, app, readme = read("index.html"), read("css/style.css"), read("js/app.js"), read("README.md")
check("all five files in their folders", lambda: all(os.path.exists(os.path.join(D, f)) for f in ["index.html", "css/style.css", "js/store.js", "js/app.js", "README.md"]))
check("createBoard has three empty columns", lambda: js("js/store.js", "return m.createBoard()") == {"todo": [], "doing": [], "done": []})
check("addCard returns id and trimmed title", lambda: (lambda c: c["title"] == "milk" and "id" in c)(js("js/store.js", "const b = m.createBoard(); return m.addCard(b, 'todo', '  milk ')")))
check("addCard puts it in the column", lambda: js("js/store.js", "const b = m.createBoard(); m.addCard(b, 'doing', 'x'); return b.doing.length") == 1)
check("empty title throws", lambda: js("js/store.js", "const b = m.createBoard(); try { m.addCard(b, 'todo', '   '); return false } catch (e) { return e instanceof Error }") is True)
check("moveCard moves", lambda: js("js/store.js", "const b = m.createBoard(); const c = m.addCard(b, 'todo', 'a'); const r = m.moveCard(b, c.id, 'done'); return [r, b.todo.length, b.done.length]") == [True, 0, 1])
check("moveCard unknown id is false", lambda: js("js/store.js", "const b = m.createBoard(); return m.moveCard(b, 'nope-999', 'done')") is False)
check("removeCard", lambda: js("js/store.js", "const b = m.createBoard(); const c = m.addCard(b, 'todo', 'a'); return [m.removeCard(b, c.id), m.removeCard(b, c.id), b.todo.length]") == [True, False, 0])
check("counts", lambda: js("js/store.js", "const b = m.createBoard(); m.addCard(b, 'todo', 'a'); m.addCard(b, 'todo', 'b'); m.addCard(b, 'done', 'c'); return m.counts(b)") == {"todo": 2, "doing": 0, "done": 1})
check("ids unique after a removal", lambda: (lambda r: r[0] != r[1])(js("js/store.js", "const b = m.createBoard(); const a = m.addCard(b, 'todo', 'a'); const c = m.addCard(b, 'todo', 'c'); m.removeCard(b, a.id); const d = m.addCard(b, 'todo', 'd'); return [c.id, d.id]")))
check("css variables on root", lambda: all(v in css for v in ["--bg", "--fg", "--accent"]) and ":root" in css)
check("accent is amber, not teal", lambda: "#f59e0b" in css.lower() and "#2dd4bf" not in css.lower())
check("grid and 700px stacking", lambda: "grid" in css and re.search(r"@media[^{]*max-width:\s*(700|699)", css) is not None)
check("rounded cards", lambda: "border-radius" in css)
check("html links the stylesheet", lambda: "css/style.css" in html)
check("store.js loads before app.js", lambda: 0 <= html.find("js/store.js") < html.find("js/app.js"))
check("column and control ids", lambda: all(('id="%s"' % i) in html or ("id='%s'" % i) in html for i in ["col-todo", "col-doing", "col-done", "new-card", "add"]))
check("saved to localStorage under board", lambda: "localStorage" in app and re.search(r"['\"]board['\"]", app) is not None)
check("readme says open index.html", lambda: "index.html" in readme and "store.js" in readme)
"""},
 "notes": {
  "prompt": "so lets make a little notes tool in python as a proper package a folder called notes with an __init__.py and um store.py for saving and loading and render.py for how things look and cli.py for the commands "
            "store.py has a class Store that takes a path to a json file and add takes a title and a body and an optional tags list and returns the note as a dict with id title body tags and created and ids start at 1 and count up and it saves to the file right away "
            "and all returns the notes oldest first and get takes an id and returns the note or None and delete takes an id and returns true or false and search takes a word and matches title or body case insensitive "
            "oh and a new Store on the same file should see the old notes "
            "for the look render.py has a function line that takes a note and gives one line the id right aligned three wide then two spaces then the title and then the tags in square brackets comma separated if there are any "
            "actually put a hash in front of each tag and separate them with spaces no brackets one space after the title and a function table that takes notes and returns the lines joined with newlines or the text no notes yet when its empty "
            "and cli.py has a main function taking an argv list and a store path so main with add then title then body prints added and the id and list prints the table and rm with an id prints removed or not found and main returns 0 or 1 for not found "
            "also a README.md with usage examples for add list and rm and a docs folder with a file docs/format.md describing the json file "
            "wait ids never get reused after a delete so keep the next id in the file",
  "checks": r"""
import os, io, tempfile, contextlib, json as _j
D = sys.argv[1]; T = os.path.join(tempfile.mkdtemp(), "n.json")
check("package layout", lambda: all(os.path.exists(os.path.join(D, f)) for f in ["notes/__init__.py", "notes/store.py", "notes/render.py", "notes/cli.py", "README.md", "docs/format.md"]))
from notes.store import Store
from notes import render
from notes.cli import main
s = Store(T); a = s.add("Milk", "buy two"); b = s.add("Call Sam", "about the MILK order", ["work", "urgent"])
check("note shape", lambda: a["id"] == 1 and a["title"] == "Milk" and a["body"] == "buy two" and a["tags"] == [] and "created" in a)
check("ids count up", lambda: b["id"] == 2 and b["tags"] == ["work", "urgent"])
check("all oldest first", lambda: [n["id"] for n in s.all()] == [1, 2])
check("get", lambda: s.get(2)["title"] == "Call Sam" and s.get(99) is None)
check("search title or body, any case", lambda: [n["id"] for n in s.search("milk")] == [1, 2])
check("saved at once, seen by a new Store", lambda: [n["id"] for n in Store(T).all()] == [1, 2])
check("file is json", lambda: _j.load(open(T)) is not None)
check("delete true then false", lambda: s.delete(1) is True and s.delete(1) is False)
c = s.add("Third", "x")
check("ids never reused", lambda: c["id"] == 3)
check("ids not reused across a reopen", lambda: (lambda st: (st.delete(3), st.add("Fourth", "y"))[1]["id"] == 4)(Store(T)))
check("line without tags", lambda: render.line({"id": 1, "title": "Milk", "body": "", "tags": []}) == "  1  Milk")
check("line with hash tags", lambda: render.line({"id": 12, "title": "Call Sam", "body": "", "tags": ["work", "urgent"]}) == " 12  Call Sam #work #urgent")
check("table joins lines", lambda: render.table([{"id": 1, "title": "A", "body": "", "tags": []}, {"id": 2, "title": "B", "body": "", "tags": ["x"]}]) == "  1  A\n  2  B #x")
check("empty table", lambda: render.table([]).strip().lower() == "no notes yet")
def run(argv, path):
    o = io.StringIO()
    with contextlib.redirect_stdout(o): r = main(argv, path)
    return r, o.getvalue()
T2 = os.path.join(tempfile.mkdtemp(), "c.json")
check("cli add", lambda: (lambda r: r[0] in (0, None) and "added" in r[1].lower() and "1" in r[1])(run(["add", "Eggs", "a dozen"], T2)))
check("cli list", lambda: "  1  Eggs" in run(["list"], T2)[1])
check("cli rm", lambda: (lambda r: r[0] in (0, None) and "removed" in r[1].lower())(run(["rm", "1"], T2)))
check("cli rm unknown returns 1", lambda: (lambda r: r[0] == 1 and "not found" in r[1].lower())(run(["rm", "42"], T2)))
check("readme has the three commands", lambda: all(w in open(os.path.join(D, "README.md")).read() for w in ["add", "list", "rm"]))
"""},
 "quiz": {
  "prompt": "i want a tiny quiz page about the planets plain html css and js in folders so index.html then css/quiz.css then js/quiz.js for the logic and js/ui.js for the page and the questions live in data/questions.js "
            "um questions.js defines a list called QUESTIONS with at least six questions each one an object with q the text options a list of exactly four strings and answer the index of the right one and it should also do module.exports when module exists "
            "then quiz.js has a function createQuiz that takes the questions and returns an object with current that gives the current question or null when finished and answer that takes an option index and returns true or false and moves on "
            "and score that gives the number right and done true when all are answered and progress that gives text like 2 / 6 meaning the question you are on out of the total "
            "oh and answering after its finished should just return false and not change anything and quiz.js also needs module.exports when module exists "
            "for the design i want it light and friendly big rounded buttons for the options one per row a css variable --brand on root in purple #7c3aed hmm actually make it a warm orange #ea580c "
            "and a progress bar element with id bar and the question text in an element with id question and the options in a container with id options and the final score in id result "
            "and a right answer flashes with a class called correct and a wrong one with a class called wrong and both classes are styled in the css "
            "the page loads the three scripts in the order questions quiz ui and add a README.md that explains how to add a question "
            "wait progress when finished should say done instead of a number",
  "checks": JS + r"""
html, css, ui, readme = read("index.html"), read("css/quiz.css"), read("js/ui.js"), read("README.md")
QS = "[{q:'a',options:['1','2','3','4'],answer:2},{q:'b',options:['1','2','3','4'],answer:0},{q:'c',options:['1','2','3','4'],answer:3}]"
check("files in their folders", lambda: all(os.path.exists(os.path.join(D, f)) for f in ["index.html", "css/quiz.css", "js/quiz.js", "js/ui.js", "data/questions.js", "README.md"]))
def questions():
    r = subprocess.run(["node", "-e", "const m = require('./data/questions.js'); const q = Array.isArray(m) ? m : m.QUESTIONS; console.log(JSON.stringify(q))"], cwd=D, capture_output=True, text=True, timeout=20)
    return _j.loads(r.stdout.strip().splitlines()[-1])
check("at least six questions", lambda: len(questions()) >= 6)
check("each question has four options and a valid answer", lambda: all(isinstance(x["q"], str) and len(x["options"]) == 4 and x["answer"] in (0, 1, 2, 3) for x in questions()))
check("current is the first question", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); return (typeof z.current === 'function' ? z.current() : z.current).q") == "a")
check("right answer true, wrong false", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); return [z.answer(2), z.answer(1)]") == [True, False])
check("answer moves on", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); z.answer(2); return (typeof z.current === 'function' ? z.current() : z.current).q") == "b")
check("score", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); z.answer(2); z.answer(1); z.answer(3); const s = typeof z.score === 'function' ? z.score() : z.score; return s") == 2)
check("done", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); const d = () => typeof z.done === 'function' ? z.done() : z.done; const a = d(); z.answer(0); z.answer(0); z.answer(0); return [a, d()]") == [False, True])
check("current is null when finished", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); z.answer(0); z.answer(0); z.answer(0); return typeof z.current === 'function' ? z.current() : z.current") is None)
check("progress text", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); const p = () => typeof z.progress === 'function' ? z.progress() : z.progress; const a = p(); z.answer(0); return [a, p()]") == ["1 / 3", "2 / 3"])
check("progress says done at the end", lambda: str(js("js/quiz.js", "const z = m.createQuiz(" + QS + "); z.answer(0); z.answer(0); z.answer(0); return typeof z.progress === 'function' ? z.progress() : z.progress")).lower() == "done")
check("answering after the end changes nothing", lambda: js("js/quiz.js", "const z = m.createQuiz(" + QS + "); z.answer(2); z.answer(0); z.answer(3); const r = z.answer(0); const s = typeof z.score === 'function' ? z.score() : z.score; return [r, s]") == [False, 3])
check("brand variable is orange, not purple", lambda: "--brand" in css and "#ea580c" in css.lower() and "#7c3aed" not in css.lower())
check("correct and wrong are styled", lambda: ".correct" in css and ".wrong" in css)
check("rounded buttons", lambda: "border-radius" in css)
check("element ids", lambda: all(('id="%s"' % i) in html or ("id='%s'" % i) in html for i in ["bar", "question", "options", "result"]))
check("scripts in order questions, quiz, ui", lambda: 0 <= html.find("data/questions.js") < html.find("js/quiz.js") < html.find("js/ui.js"))
check("stylesheet linked", lambda: "css/quiz.css" in html)
check("ui uses the classes", lambda: "correct" in ui and "wrong" in ui)
check("readme explains adding a question", lambda: "questions.js" in readme and "answer" in readme)
"""},
}
TASKS.update(PROJECTS)


RUNNER = '''
import sys, json
sys.path.insert(0, sys.argv[1]); out = []
def check(name, f):
    try: ok = bool(f())
    except Exception as e: ok = False
    out.append([name, ok])
try:
    exec(open(sys.argv[2]).read())
except Exception as e:
    out.append(["could not even start: " + type(e).__name__ + ": " + str(e)[:80], False])
print(json.dumps(out))
'''
