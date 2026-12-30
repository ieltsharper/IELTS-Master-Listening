# Builds every page of the site from data/ex/<id>.txt (questions), data/keys.json (answers),
# data/scripts/<id>.txt (what is said in the recording) and audio/<id>.mp3.
# Run:  python -X utf8 -B _generator/build.py          build what is complete, list what is missing
#       python -X utf8 -B _generator/build.py --check   only read and report, write nothing
#
# Markup of data/ex: "@@ a-b" a group of questions; "> " instruction; "# " title; "## " sub-heading;
#   "- " / "-- " bullets; "12. text" a question; "A text" an option; "{12}" a gap; "| a | b |" a table row
#   ("^^" = joined to the cell before, " <br> " = new line); "!img file"; "?? " a note to the editor (left out).
#
# data/keys.json:  id -> {"answers": [one per question; "a / b" = alternatives, "(the) x" = optional word],
#                         "any": [[1, 2], ...] typed answers right in either order}
# data/originals.json:  id -> {"url", "name", "where", "site", "note"?}: the "Listen to the original" button.
import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = "https://ieltsharper.github.io/IELTS-Master-Listening/"
KEYS = json.loads((ROOT / "data" / "keys.json").read_text(encoding="utf-8"))
ORIGINALS = json.loads((ROOT / "data" / "originals.json").read_text(encoding="utf-8"))
SECTIONS = [
    ("1.1", "Letters", "Letters and spelling"),
    ("1.2", "Numbers", "Numbers, dates, times and prices"),
    ("2.1", "Form completion", "Gap filling"),
    ("2.2", "Sentence completion", "Gap filling"),
    ("2.3", "Table completion", "Gap filling"),
    ("2.4", "Summary, note and flow-chart completion", "Gap filling"),
    ("3", "Short answer", "Short answer questions"),
    ("4", "Matching information", "Matching"),
    ("5", "Multiple choice", "Multiple choice"),
    ("6", "Plan, map and diagram labelling", "Labelling"),
]
GAPS = re.compile(r"\{(\d{1,2})\}")
OPTION = re.compile(r"^([A-Z])\.?\s+(.*)$")
LETTER = re.compile(r"[A-Z]")
VIET = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)


class Problem(Exception):
    pass


def e(s):
    return html.escape(s, quote=False)


def section_of(xid):
    p = xid.split(".")
    return ".".join(p[:2]) if p[0] in "12" else p[0]


def order(xid):
    return [int(x) for x in xid.split(".")]


def read_groups(xid):
    groups = []
    for line in (ROOT / "data" / "ex" / f"{xid}.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("??"):
            continue
        m = re.fullmatch(r"@@ (\d+)-(\d+)", line)
        if m:
            groups.append((int(m[1]), int(m[2]), []))
            continue
        if not groups:
            raise Problem("text before the first @@")
        if "??" in line:
            raise Problem("a note to the editor inside a line: " + line)
        if not line.startswith("|"):  # "3. word {3}" → "word {3}"; "(3) {3}" → "{3}"
            line = re.sub(r"^((?:- |-- )?)(\d{1,2})[.)]\s+(?=.*\{\2\})", r"\1", line)
        line = re.sub(r"\(?\b(\d{1,2})[.)]\s*(?=\{\1\})", "", line)
        groups[-1][2].append(line)
    return groups


def parse(lines, lo, hi):
    """Pieces in reading order: (kind, ...)."""
    pieces, i = [], 0
    while i < len(lines):
        line = lines[i]
        opt = OPTION.match(line)
        num = re.match(r"^(\d{1,2})\.\s+(.*)$", line)
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            pieces.append(("table", rows))
            continue
        if opt and "{" not in line:
            run, want = [], opt[1] if opt[1] in "AB" else "A"  # (one list in the book has lost its A)
            while i + len(run) < len(lines):
                m = OPTION.match(lines[i + len(run)])
                if not m or m[1] != want or "{" in lines[i + len(run)]:
                    break
                run.append(m.groups())
                want = chr(ord(want) + 1)
            if len(run) > 1:
                pieces.append(("options", run))
                i += len(run)
                continue
        for mark, kind in (("> ", "inst"), ("## ", "sub"), ("# ", "title"), ("-- ", "bullet2"), ("- ", "bullet"), ("!img ", "img")):
            if line.startswith(mark):
                pieces.append((kind, line[len(mark):]))
                break
        else:
            if num and lo <= int(num[1]) <= hi and "{" not in line:
                pieces.append(("q", int(num[1]), num[2]))
            else:
                pieces.append(("p", line))
        i += 1
    return pieces


class Page:
    """The questions of one exercise as HTML, with an answer control for every number."""

    def __init__(self, xid, key):
        self.id, self.key, self.kind, self.done = xid, key, {}, []
        self.blocks = []
        self.types = []
        for lo, hi, lines in read_groups(xid):
            self.blocks.append((lo, hi, self.group(lo, hi, parse(lines, lo, hi))))
        want = list(range(1, len(key) + 1))
        if sorted(self.done) != want:
            raise Problem(f"answer controls {sorted(self.done)} but the key has {len(key)} answers")

    # ---- controls
    def ans(self, n):
        if not 1 <= n <= len(self.key):
            raise Problem(f"question {n} has no answer in the key")
        return self.key[n - 1]

    def control(self, n):
        self.done.append(n)
        if self.letters:
            if not LETTER.fullmatch(self.ans(n)) or self.ans(n) > self.letters:
                raise Problem(f"question {n}: '{self.ans(n)}' is not one of the letters A-{self.letters}")
            self.kind[n] = "letter"
            opts = "".join(f'<option value="{chr(c)}">{chr(c)}</option>' for c in range(65, ord(self.letters) + 1))
            box = f'<select class="gap-sel" data-q="{n}" aria-label="Answer {n}"><option value="">–</option>{opts}</select>'
        else:
            self.kind[n] = "typed"
            size = max(len(x) for x in re.split(r"\s+/\s+", self.ans(n)))
            wide = f' style="width:{min(size + 6, 26)}ch"' if size > 14 else ""
            box = (f'<input type="text" class="gap-in" data-q="{n}" aria-label="Answer {n}" autocomplete="off" '
                   f'autocapitalize="off" spellcheck="false"{wide}>')
        return f'<span class="gapfield" data-w="{n}"><span class="gn">{n}</span>{box}<span class="fb" data-fb="{n}"></span></span>'

    def text(self, s):
        s = e(s).replace("&lt;br&gt;", "<br>")
        s = re.sub(r"\[img (\S+)\]", lambda m: self.img(m[1], alt="Picture"), s)
        return GAPS.sub(lambda m: self.control(int(m[1])), s)

    def table(self, rows):
        out = []
        for i, row in enumerate(rows):
            cells = []
            for c in [c.strip() for c in re.sub(r"^\||\|$", "", row.strip()).split("|")]:
                if c == "^^" and cells:
                    cells[-1][1] += 1
                else:
                    cells.append([c, 1])
            words = [c for c, _ in cells if c]
            head = i == 0 and len(rows) > 1 and len(words) > 1 and self.id != "1.1.0" and not any(
                "{" in c or c.endswith(":") for c in words)
            tag = "th" if head else "td"
            out.append("<tr>" + "".join(
                f'<{tag}{f" colspan={chr(34)}{w}{chr(34)}" if w > 1 else ""}>{self.text(c)}</{tag}>' for c, w in cells) + "</tr>")
        return '<div class="tablewrap"><table class="qtable">' + "".join(out) + "</table></div>"

    def img(self, name, lo=0, hi=0, alt=""):
        if not (ROOT / "img" / name).exists():
            raise Problem(f"picture {name} is missing")
        return f'<span class="qfig"><img src="img/{name}" alt="{alt or f'Picture for questions {lo}–{hi}'}"></span>'

    # ---- one group
    def group(self, lo, hi, pieces):
        inst = " ".join(p[1] for p in pieces if p[0] in ("inst", "title", "sub", "p"))
        qs = [i for i, p in enumerate(pieces) if p[0] == "q"]
        gaps = {int(x) for p in pieces for s in (p[1] if p[0] == "table" else [str(p[-1])]) for x in GAPS.findall(s)}
        opts = [i for i, p in enumerate(pieces) if p[0] == "options"]
        own = [i for i in qs if i + 1 < len(pieces) and pieces[i + 1][0] == "options"
               or i + 2 < len(pieces) and pieces[i + 1][0] == "img" and pieces[i + 2][0] == "options"]
        # a list under the last question only is the shared list of a matching task
        if len(qs) > 1 and len(own) == 1 and own[0] == qs[-1]:
            own = []
        shared = [i for i in opts if i - 1 not in own and i - 2 not in own]
        multi = bool(shared) and not gaps and not qs
        self.letters = None
        if shared and not multi:
            self.letters = max(pieces[i][1][-1][0] for i in shared)
        elif lo and not multi and all(LETTER.fullmatch(self.ans(n)) for n in range(lo, hi + 1)) and section_of(self.id)[0] != "1":
            m = re.search(r"\bA\s*(?:-|–|to)\s*([B-Z])\b", inst) or re.search(r"\b([B-Z]) or ([C-Z])\b", inst)
            self.letters = max(m[m.lastindex] if m else "A", *(self.ans(n) for n in range(lo, hi + 1)))
        out, i = [], 0
        while i < len(pieces):
            kind, *v = pieces[i]
            if kind == "q":
                n, words = v
                body, j = self.text(words), i + 1
                while j < len(pieces) and pieces[j][0] == "img":
                    body += self.img(pieces[j][1], lo, hi)
                    j += 1
                if i in own:
                    run = pieces[j][1]
                    if not LETTER.fullmatch(self.ans(n)) or self.ans(n) > run[-1][0]:
                        raise Problem(f"question {n}: '{self.ans(n)}' is not one of the options")
                    self.done.append(n)
                    self.kind[n] = "letter"
                    lis = "".join(f'<li><label><input type="radio" name="q{n}" value="{l}" data-q="{n}"><b>{l}</b>{self.text(t)}</label></li>'
                                  for l, t in run)
                    out.append(f"<div class=\"qwrap\" data-w=\"{n}\"><p class='q'><span class='qn'>{n}</span>{body}</p>"
                               f"<ul class='opts'>{lis}</ul><span class=\"fb\" data-fb=\"{n}\"></span></div>")
                    self.type("Multiple choice")
                    j += 1
                else:
                    out.append(f"<p class='q'>{body} {self.control(n)}</p>")
                i = j
                continue
            if kind == "options":
                run = v[0]
                if multi:
                    nums = list(range(lo, hi + 1))
                    for n in nums:
                        if not LETTER.fullmatch(self.ans(n)) or self.ans(n) > run[-1][0]:
                            raise Problem(f"question {n}: '{self.ans(n)}' is not one of the options")
                        self.done.append(n)
                        self.kind[n] = ("group", lo)
                    lis = "".join(f'<li><label><input type="checkbox" value="{l}"><b>{l}</b>{self.text(t)}</label></li>' for l, t in run)
                    fbs = "".join(f'<span class="fb" data-fb="{n}"></span>' for n in nums)
                    out.append(f'<div class="qwrap" data-w="{lo}"><ul class="opts" data-nums="{",".join(map(str, nums))}">{lis}</ul>'
                               f'<div class="fbs">{fbs}</div></div>')
                    self.type("Choose " + {1: "ONE", 2: "TWO", 3: "THREE", 4: "FOUR", 5: "FIVE", 6: "SIX"}[len(nums)])
                else:
                    out.append('<ul class="reflist">' + "".join(f"<li><b>{l}</b> {self.text(t)}</li>" for l, t in run) + "</ul>")
                    self.type("Matching")
            elif kind == "table":
                out.append(self.table(v[0]))
            elif kind == "img":
                out.append(self.img(v[0], lo, hi))
            else:
                cls = {"inst": "qinst", "title": "qtitle", "sub": "qsub", "bullet": "bullet", "bullet2": "bullet bullet2"}.get(kind)
                body = self.text(v[0])
                if VIET.search(v[0]):
                    body = f'<span lang="vi">{body}</span>'
                out.append(f'<p class="{cls}">{body}</p>' if cls else f"<p>{body}</p>")
            i += 1
        if sum(p[0] == "img" for p in pieces) > 1:  # several small pictures: one card for each
            cards, rest = [], []
            for x in out:
                if x.startswith('<p class="qsub">'):
                    cards.append(x)
                elif cards:
                    cards[-1] += x
                else:
                    rest.append(x)
            if cards:
                return "".join(rest) + '<div class="qcards">' + "".join(f"<div>{c}</div>" for c in cards) + "</div>"
            return f'<div class="qfigs">{"".join(out)}</div>'
        return "".join(out)

    def type(self, name):
        if name not in self.types:
            self.types.append(name)

    def key_data(self, any_order):
        out = []
        for n, ans in enumerate(self.key, 1):
            k = {"n": n, "ans": ans}
            if self.kind[n] == "letter":
                k["letter"] = 1
            elif self.kind[n] != "typed":
                k["letter"], k["grp"] = 1, self.kind[n][1]
            for g in any_order:
                if n in g:
                    k["grp"] = g[0]
            out.append(k)
        return out


HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
  <link rel="stylesheet" href="theme.css">
  <link rel="stylesheet" href="test.css">
  <link rel="stylesheet" href="ih-annotate.css">
</head>
<body>
<nav class="topbar" aria-label="IELTS Harper">
  <div class="topbar-inner">
    <a class="topbar-link" href="https://ieltsharper.github.io/portal/" aria-label="Back to the portal" title="Back to the portal">&larr;</a>
    <a class="brand" href="https://ieltsharper.github.io/portal/"><span class="brand-mark" aria-hidden="true">IH</span>IELTS Harper Portal</a>
{extra}  </div>
</nav>
"""


def link(href, label):
    return f'    <a class="topbar-link" href="{href}">{label}</a>\n'


def file_of(xid):
    return "ex-" + xid.replace(".", "-") + ".html"


def tapescript(xid):
    lines = []
    for line in (ROOT / "data" / "scripts" / f"{xid}.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith(("voices:", "!!", "[pause")):
            continue
        lines.append(re.sub(r"\s*\[pause [\d.]+\]\s*", " ", line).strip())
    return lines


def exercise_page(xid, near, page, info):
    sec = next(s for s in SECTIONS if s[0] == section_of(xid))
    n = len(page.key)
    original = ORIGINALS.get(xid)
    data = {"id": xid, "exercise": "master-" + xid.replace(".", "-"), "key": page.key_data(info.get("any", []))}
    if n:
        data["tapescript"] = tapescript(xid)
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    extra = link("section-" + sec[0].replace(".", "-") + ".html", "All " + sec[0] + " exercises")
    before, after = near
    if before:
        extra += link(file_of(before), f"&larr; {before}")
    if after:
        extra += link(file_of(after), f"{after} &rarr;")
    book = "\n".join(
        f'<div class="qblock">{"<h4>" + (f"Questions {lo}–{hi}" if hi > lo else f"Question {lo}") + "</h4>" if lo else ""}'
        f'<div class="qbody">{body}</div></div>' for lo, hi, body in page.blocks)
    top = HEAD.format(title=f"Master Listening {xid} – IELTS Harper", extra=extra)
    if not n:
        return top + f"""
<main class="container">
  <header>
    <h1>Master Listening &middot; {xid}</h1>
    <p class="meta">{e(sec[1])}</p>
  </header>
  <section class="card card-test">
    <div class="track"><audio controls preload="none" src="audio/{xid}.mp3" aria-label="Recording"></audio></div>
    <div class="qbook">
{book}
    </div>
  </section>
</main>
</body>
</html>
"""
    source = ("The book came without its recording, so this one was made by IELTS Harper with computer voices. "
              "It is a new conversation or talk written for these questions, not the original recording.")
    button = ""
    if original:
        note = " " + original["note"] if original.get("note") else ""
        button = (f'\n    <p class="plain original"><a class="btn-original" href="{html.escape(original["url"])}" target="_blank" rel="noopener">'
                  f'Listen to the original</a> <span class="hint">{e(original["name"])}, {e(original["where"])}. '
                  f'Opens {e(original["site"])} in a new tab.{e(note)}</span></p>')
    return top + f"""
<main class="container">
  <header>
    <h1>Master Listening &middot; Exercise {xid}</h1>
    <p class="meta">{e(sec[1])} &middot; {n} question{"s" if n > 1 else ""}</p>
    <div class="instructions">
      In the exam you hear the recording <strong>once</strong>, so try a first listen without pausing. Answer in the
      questions themselves, then press <strong>Check answers</strong> to see your score and the tapescript.
    </div>
  </header>

  <section class="card card-test" aria-labelledby="q-title">
    <h2 class="section-title" id="q-title">Listening and questions</h2>
    <div class="track track-sticky"><audio controls preload="none" src="audio/{xid}.mp3" aria-label="Recording of exercise {xid}"></audio></div>{button}
    <p class="plain hint audio-note">{source}</p>
    <div class="qbook" id="qbook">
{book}
    </div>
  </section>

  <section class="card" aria-labelledby="sheet-title">
    <h2 class="section-title" id="sheet-title">Check your answers</h2>
    <div class="controls">
      <button type="button" class="btn-check" id="btn-check">Check answers</button>
      <button type="button" id="btn-answers">Show answers</button>
      <button type="button" class="btn-reset" id="btn-reset">Clear all</button>
    </div>
    <div class="result" id="result" aria-live="polite" hidden></div>
    <p class="plain portal-note" id="portal-note" aria-live="polite" hidden></p>
    <p class="plain hint">Marking ignores capital letters and accepts plurals and the usual alternative answers. If your answer is right but not accepted, press <em>My answer is also right</em> under it.</p>
  </section>

  <section class="card tapescript" id="tape-card" aria-labelledby="tape-title" hidden>
    <h2 class="section-title" id="tape-title">Tapescript</h2>
    <button type="button" id="btn-tape">Show tapescript</button>
    <div id="tape-body" hidden></div>
  </section>
</main>

<script id="test" type="application/json">{blob}</script>
<script src="test.js"></script>
<script src="ih-annotate.js" data-roots=".qblock" data-skip=".fb, .fbs, .gn"></script>
</body>
</html>
"""


INDEX_SCRIPT = """<script>
for (const el of document.querySelectorAll('[data-x]')) {
  try {
    const r = (JSON.parse(localStorage.getItem('ih-master-listening:' + el.dataset.x) || '{}') || {}).r;
    if (r) el.textContent = '✓ ' + r.score + ' / ' + el.dataset.n;
  } catch (e) {}
}
</script>
</body>
</html>
"""


def item(xid, page):
    n = len(page.key)
    name = f"Exercise {xid}" if n else f"{xid} The alphabet: how to say each letter"
    first = next((x for lo, hi, b in page.blocks for x in re.findall(r'<p class="q(?:title|sub)">(.*?)</p>', b)), "")
    first = re.sub(r"<span class=\"gapfield.*?</span></span>", "…", first)
    first = re.sub("<[^>]+>", "", first)
    if "…" in first or len(first) > 70:
        first = ""
    bits = [x for x in (first, ", ".join(page.types), f"{n} question{'s' if n > 1 else ''}" if n else "") if x]
    return (f'<li><a href="{file_of(xid)}"><span>{name}<span class="meta-inline">{" · ".join(bits)}</span></span>'
            f'<span class="done" data-x="{xid}" data-n="{n}"></span></a></li>')


def write(name, text):
    p = ROOT / name
    if not p.exists() or p.read_text(encoding="utf-8") != text:
        p.write_text(text, encoding="utf-8", newline="\n")


def main():
    check = "--check" in sys.argv
    ids = sorted((p.stem for p in (ROOT / "data" / "ex").glob("*.txt")), key=order)
    pages, bad = {}, []
    for xid in ids:
        if xid not in KEYS and xid != "1.1.0":
            bad.append(f"{xid}: no key")
            continue
        try:
            page = Page(xid, KEYS.get(xid, {}).get("answers", []))
            if not check:
                need = ["audio/%s.mp3"] + (["data/scripts/%s.txt"] if page.key else [])
                for f in need:
                    if not (ROOT / (f % xid)).exists():
                        raise Problem(f % xid + " is missing")
            pages[xid] = page
        except Problem as err:
            bad.append(f"{xid}: {err}")
    print(f"{len(pages)} of {len(ids)} exercises complete")
    for b in bad:
        print("  -", b)
    if check:
        return
    live = list(pages)
    names = {"index.html"}
    for xid, page in pages.items():
        same = [x for x in live if section_of(x) == section_of(xid)]
        i = same.index(xid)
        near = (same[i - 1] if i else None, same[i + 1] if i + 1 < len(same) else None)
        write(file_of(xid), exercise_page(xid, near, page, KEYS.get(xid, {})))
        names.add(file_of(xid))
    cards = []
    for sid, title, _ in SECTIONS:
        same = [x for x in live if section_of(x) == sid]
        if not same:
            continue
        f = "section-" + sid.replace(".", "-") + ".html"
        names.add(f)
        count = sum(1 for x in same if pages[x].key)
        cards.append(f'<li><a href="{f}"><span>{sid} {e(title)}<span class="meta-inline">{count} exercises</span></span></a></li>')
        write(f, HEAD.format(title=f"Master Listening {sid} {title} – IELTS Harper", extra=link("./", "All sections")) + f"""
<main class="container">
  <header>
    <h1>Master Listening &middot; {sid} {e(title)}</h1>
    <p class="summary">{count} exercises, each with its own recording. A tick shows your last score on this device.</p>
  </header>
  <ul class="menu-list">
{chr(10).join(item(x, pages[x]) for x in same)}
  </ul>
</main>
""" + INDEX_SCRIPT)
    total = sum(1 for p in pages.values() if p.key)
    write("index.html", HEAD.format(title="Master Listening – IELTS Harper", extra="") + f"""
<main class="container">
  <header>
    <h1>Master Listening</h1>
    <p class="summary">{total} short listening exercises, grouped by question type.</p>
  </header>
  <ul class="menu-list">
{chr(10).join(cards)}
  </ul>
</main>
</body>
</html>
""")
    for old in ROOT.glob("*.html"):
        if old.name not in names:
            print("old page, not part of the site any more:", old.name)
    write("data/exercises.json", json.dumps(
        {"master-" + x.replace(".", "-"): {"source": f"Master Listening {x}: {next(s[1] for s in SECTIONS if s[0] == section_of(x))}",
                                           "total": len(p.key)} for x, p in pages.items() if p.key}, indent=1) + "\n")


if __name__ == "__main__":
    main()
