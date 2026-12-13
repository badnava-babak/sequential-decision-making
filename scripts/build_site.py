#!/usr/bin/env python3
"""Build the course website from the LaTeX course repo.

    python3 scripts/build_site.py <course_dir> [--chapters 1,5] [--no-pdf] [--no-book]

The course repo stays the single source of truth; this script only reads it
(apart from `make book`, which writes the git-ignored build/all-notes.{aux,pdf}).
For every chapter it writes, under chapters/<slug>/:

  index.qmd        overview, from the chapter README
  notes.qmd        lecture notes, from notes/body.tex (numbering identical to the book)
  problems.qmd     problem set, from assignments/problems.tex with solutions removed
  <notebook>.ipynb example notebook with an "Open in Colab" badge
  pdf/             notes.pdf, slides.pdf, pset.pdf  (never solutions)

plus the home page, syllabus and project pages, and _quarto.yml.
Then run `quarto render` (or `quarto publish gh-pages`).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
FILTER = ROOT / "scripts" / "latex-to-quarto.lua"
# Course-specific settings live in site.yml at the repo root (see README).
CFG = yaml.safe_load((ROOT / "site.yml").read_text())
REPO = CFG["repo"]
_owner, _name = REPO.split("/")
SITE_URL = f"https://{_owner}.github.io/{_name}/"
SEMESTER_I = range(CFG["semester_i"][0], CFG["semester_i"][1] + 1)

THEOREM_ENVS = "theorem|lemma|proposition|corollary|definition|example|remark"
EXTRA_MACROS = r"""
\newcommand{\adv}{★}
\newcommand{\advnote}[1]{★ \emph{Advanced:} #1}
"""
# Packages the notebooks import that Colab does not preinstall (module -> pip name).
COLAB_MISSING = CFG.get("colab_missing") or {}


# ----------------------------------------------------------------------------- helpers
def clean_title(tex: str) -> str:
    tex = re.sub(r"\\texorpdfstring\{\$\\bigstar\$\}\{\}", "★", tex)
    return tex.replace("\\&", "&").replace("--", "–").replace("\\ ", " ").strip()


def balanced(s: str, start: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(start, len(s)):
        if s[i] == open_ch:
            depth += 1
        elif s[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError(f"unbalanced {open_ch}{close_ch} at {start}")


def mark_theorem_titles(tex: str) -> str:
    r"""\begin{theorem}[Title] -> \begin{theorem}\textsc{Title} (lifted by the Lua filter)."""
    out, pos = [], 0
    for m in re.finditer(r"\\begin\{(" + THEOREM_ENVS + r")\}\s*\[", tex):
        if m.start() < pos:
            continue
        close_at = balanced(tex, m.end() - 1, "[", "]")
        out += [tex[pos:m.start()], f"\\begin{{{m.group(1)}}}\\textsc{{{tex[m.end():close_at - 1]}}}"]
        pos = close_at
    return "".join(out + [tex[pos:]])


MACROS_INCLUDE = "{{< include /_macros.qmd >}}\n\n"   # MathJax macros pandoc leaves (\\bm)


def front_matter(**kv) -> str:
    return "---\n" + yaml.safe_dump(kv, allow_unicode=True, sort_keys=False) + "---\n\n"


class Course:
    def __init__(self, path: Path):
        self.path = path
        # Brace single-glyph macro bodies so pandoc's expansion stays one token:
        # \tilde\Bellman must become \tilde{\mathcal{T}}, not \tilde\mathcal{T}.
        self.macros = re.sub(
            r"(\\newcommand\{\\\w+\})\{(\\(?:math\w+|bm)\{[^{}]*\})\}", r"\1{{\2}}",
            (path / "shared/latex/optmacros.tex").read_text())
        self.chapters = []
        for d in sorted((path / "chapters").glob("[0-9][0-9]-*")):
            num = int(d.name[:2])
            readme = (d / "README.md").read_text()
            title = clean_title(re.search(r"\\title\{Chapter \d+ — (.*)\}",
                                          (d / "notes/notes.tex").read_text()).group(1))
            # The versions line may wrap; read up to the blank line, drop markdown emphasis.
            versions = re.search(r"\*\*Course version\(s\):\*\*\s*(.*?)\n\s*\n", readme, re.S).group(1)
            versions = re.sub(r"\s+", " ", versions.replace("*", "")).strip()
            self.chapters.append(dict(num=num, slug=d.name, dir=d, title=title,
                                      readme=readme, versions=versions))
        self.slugs = {str(c["num"]): c["slug"] for c in self.chapters}

    def labels(self) -> dict:
        """label -> {num, chapter} from the book's aux file."""
        aux = (self.path / "build/all-notes.aux").read_text()
        out = {}
        for m in re.finditer(r"\\newlabel\{([^}@]+)\}\{\{([^}]*)\}", aux):
            # chapter from a chN- label prefix, else from the number itself (5.2.1 -> 5)
            ch = re.search(r"ch(\d+)-", m.group(1)) or re.match(r"(\d+)\.", m.group(2))
            out[m.group(1)] = {"num": m.group(2), "chapter": int(ch.group(1)) if ch else None}
        return out


# ----------------------------------------------------------------------------- pandoc
def pandoc(tex: str, macros: str, meta: dict) -> str:
    cmd = ["quarto", "pandoc", "-f", "latex", "-t", "markdown-simple_tables",
           "--wrap=none", "--lua-filter", str(FILTER)]
    for k, v in meta.items():
        cmd += ["-M", f"{k}={v}"]
    tex = tex.replace("\\bookref{", "\\ref{")
    res = subprocess.run(cmd, input=macros + EXTRA_MACROS + tex, capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f"pandoc failed:\n{res.stderr}")
    if res.stderr.strip():
        print(res.stderr, file=sys.stderr)
    return res.stdout


def strip_solutions(tex: str) -> str:
    tex = re.sub(r"\\begin\{solution\}.*?\\end\{solution\}", "", tex, flags=re.S)
    assert "{solution}" not in tex, "solution environment left over"
    return tex


def prepare_problems(tex: str) -> str:
    tex = strip_solutions(tex)
    tex = re.sub(r"\\ifsolutions.*?\\fi", "", tex, flags=re.S)
    tex = re.sub(r"^\\(title|author|date|maketitle).*$", "", tex, flags=re.M)
    tex = re.sub(r"\\begin\{enumerate\}\[label=\\textbf\{Problem[^\n]*\n", "", tex, count=1)
    idx = tex.rfind("\\end{enumerate}")
    tex = tex[:idx] + tex[idx + len("\\end{enumerate}"):]
    n = 0

    def heading(m):
        nonlocal n
        n += 1
        return f"\\section*{{Problem {n}: {m.group(1).rstrip('.').strip()}}}\n"

    tex = re.sub(r"^\\item\s*\\textbf\{\((.*?)\)\}\s*", heading, tex, flags=re.M)
    assert n > 0, "no problems found"
    return re.sub(r"\\begin\{enumerate\}\[[^\]]*\]", r"\\begin{enumerate}", tex)


# ----------------------------------------------------------------------------- figures
TIKZ_DOC = r"""\documentclass[border=6pt]{standalone}
\usepackage{preamble}
\input{optmacros}
\begin{document}
%s
\end{document}
"""


def render_tikz(course, tex: str, out: Path) -> str:
    """Compile each tikzpicture to fig/tikz-<k>.svg and include the SVG in its place."""
    pictures = list(re.finditer(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", tex, re.S))
    if not pictures:
        return tex
    (out / "fig").mkdir(exist_ok=True)
    env = {**os.environ, "TEXINPUTS": f"{course.path / 'shared/latex'}//:"}
    for k, m in enumerate(pictures, 1):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fig.tex").write_text(TIKZ_DOC % m.group(0))
            res = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "fig.tex"],
                                 cwd=tmp, env=env, capture_output=True, text=True, errors="replace")
            if res.returncode != 0:
                sys.exit(f"tikz figure {k} failed in {out.name}:\n{res.stdout[-2000:]}")
            subprocess.run(["pdftocairo", "-svg", "fig.pdf", str(out / "fig" / f"tikz-{k}.svg")],
                           cwd=tmp, check=True)
    for k, m in reversed(list(enumerate(pictures, 1))):
        tex = tex[:m.start()] + f"\\includegraphics{{fig/tikz-{k}.svg}}" + tex[m.end():]
    return tex


# ----------------------------------------------------------------------------- pages
def build_notes(course, ch, out, labels_file):
    meta = {"labels-file": labels_file, "chapter": ch["num"], "page": "notes"}
    tex = render_tikz(course, (ch["dir"] / "notes/body.tex").read_text(), out)
    body = pandoc(mark_theorem_titles(tex), course.macros, meta)
    (out / "notes.qmd").write_text(
        front_matter(title=f"Chapter {ch['num']}: {ch['title']}", subtitle="Lecture notes")
        + MACROS_INCLUDE + '::: {.callout-tip appearance="minimal"}\n★ marks advanced material that can be '
          "skipped on a first reading. Numbering matches the PDF notes.\n:::\n\n" + body)


def build_problems(course, ch, out, labels_file):
    meta = {"labels-file": labels_file, "chapter": ch["num"], "page": "problems", "alpha-lists": "true"}
    body = pandoc(prepare_problems((ch["dir"] / "assignments/problems.tex").read_text()),
                  course.macros, meta)
    # Words like "solutions of the DARE" are fine; a Solution block is not.
    assert not re.search(r"Solution\.|\{solution\}", body), f"solution leaked in ch {ch['num']}"
    (out / "problems.qmd").write_text(
        front_matter(title=f"Problem Set {ch['num']}: {ch['title']}") + MACROS_INCLUDE + body)


def list_spacing(md: str) -> str:
    """GitHub renders a list right after a text line; pandoc needs a blank line first."""
    return re.sub(r"^([^\n\-\d>|].*)\n(?=(?:\d+\.|-) )", r"\1\n\n", md, flags=re.M)


def readme_sections(readme: str) -> dict:
    readme = list_spacing(readme)
    parts = re.split(r"^## +(.+)$", readme, flags=re.M)
    return {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts), 2)}


def build_overview(ch, out, notebook):
    sec = readme_sections(ch["readme"])
    reading = re.sub(r"\n*> Status tracked.*$", "", sec.get("Reading", ""), flags=re.S)
    tags = " ".join(f"[{v.strip()}]{{.badge .text-bg-{'primary' if v.strip() == 'full' else 'success'}}}"
                    for v in re.split(r",\s*", re.sub(r"\s*\(.*\)", "", ch["versions"])))
    note = re.search(r"\((.*)\)", ch["versions"])
    colab = f"https://colab.research.google.com/github/{REPO}/blob/main/chapters/{ch['slug']}/{notebook}"
    btn = lambda icon, text, href, style: (  # noqa: E731
        f"::: {{.g-col-12 .g-col-md-3}}\n[<i class=\"bi bi-{icon}\"></i> {text}]({href})"
        f"{{.btn .btn-{style} .w-100}}\n:::\n")
    page = front_matter(title=f"Chapter {ch['num']}: {ch['title']}") + MACROS_INCLUDE
    page += f"Course version: {tags}" + (f" *({note.group(1)})*" if note else "") + "\n\n"
    page += "::: {.grid}\n" + btn("journal-text", "Lecture notes", "notes.qmd", "primary") \
        + btn("code-square", "Example notebook", notebook, "outline-primary") \
        + btn("pencil-square", "Problem set", "problems.qmd", "outline-primary") \
        + btn("easel", "Slides (PDF)", "pdf/slides.pdf", "outline-secondary") + ":::\n\n"
    for name in ("Summary", "Learning Objectives", "Prerequisites"):
        page += f"## {name}\n\n{sec[name]}\n\n"
    page += ("## Downloads\n\n| Material | Format |\n|---|---|\n"
             "| Lecture notes | [PDF](pdf/notes.pdf) |\n| Slides | [PDF](pdf/slides.pdf) |\n"
             "| Problem set | [PDF](pdf/pset.pdf) |\n"
             f"| Example notebook | [.ipynb]({notebook}){{download=\"{notebook}\"}} · "
             f"[Open in Colab]({colab}) |\n\n")
    page += f"## Reading\n\n{reading}\n"
    (out / "index.qmd").write_text(page)


def build_notebook(ch, out) -> str:
    src = sorted((ch["dir"] / "examples").glob("*.ipynb"))
    assert len(src) == 1, f"expected one notebook in chapter {ch['num']}"
    nb = json.loads(src[0].read_text())
    code = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    missing = [pip for mod, pip in COLAB_MISSING.items()
               if re.search(rf"^\s*(import|from)\s+{mod}\b", code, flags=re.M)]
    colab = f"https://colab.research.google.com/github/{REPO}/blob/main/chapters/{ch['slug']}/{src[0].name}"
    hint = "; on Colab, run the install cell below first." if missing else "; it also runs as-is on Colab."
    cells = [{"cell_type": "markdown", "metadata": {},
              "source": [f"[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)]({colab}) ",
                         f"Runs in the course `uv` environment{hint}"]}]
    if missing:
        cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                      "source": [f"# Colab only: {', '.join(missing)} not preinstalled there.\n",
                                 f"%pip install -q {' '.join(missing)}"]})
    nb["cells"][1:1] = cells
    (out / src[0].name).write_text(json.dumps(nb, indent=1, ensure_ascii=False))
    return src[0].name


def build_pdfs(ch, out):
    pdf = out / "pdf"
    pdf.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for sub, tex, name in (("notes", "notes.tex", "notes.pdf"),
                               ("slides", "slides.tex", "slides.pdf"),
                               ("assignments", "pset.tex", "pset.pdf")):   # never solutions.tex
            res = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error",
                                  f"-outdir={tmp}/{sub}", tex], cwd=ch["dir"] / sub,
                                 capture_output=True, text=True, errors="replace")
            if res.returncode != 0:
                sys.exit(f"latexmk failed for chapter {ch['num']} {sub}:\n{res.stdout[-2000:]}")
            shutil.copy(Path(tmp) / sub / f"{Path(tex).stem}.pdf", pdf / name)


# ----------------------------------------------------------------------------- site pages
def md_links(text: str) -> str:
    """`syllabus-full.md` / `projects/x.md` mentions -> links to the site pages."""
    def link(m):
        path = m.group(1)
        name = Path(path).stem
        target = (f"/projects/{name}.qmd" if path.startswith("projects/") or name.endswith("project-full")
                  or name.startswith("mini-project") else f"/syllabus/{name}.qmd")
        return f"[{name.replace('-', ' ').capitalize()}]({target})"
    return re.sub(r"`((?:projects/)?[\w-]+)\.md`", link, text)


def build_markdown_pages(course):
    pages = []
    for folder in ("syllabus", "projects"):
        (ROOT / folder).mkdir(exist_ok=True)
        for md in sorted((course.path / folder).glob("*.md")):
            text = md.read_text()
            title = re.match(r"# +(.+)\n", text).group(1)
            body = list_spacing(md_links(text[len(re.match(r"# +.+\n", text).group(0)):]))
            (ROOT / folder / f"{md.stem}.qmd").write_text(front_matter(title=title) + body.lstrip())
            pages.append((folder, md.stem, title))
    return pages


def build_home(course):
    def table(rows):
        out = "| # | Chapter | Version | Materials |\n|---|---|---|---|\n"
        for c in rows:
            s = c["slug"]
            out += (f"| {c['num']} | [{c['title']}](chapters/{s}/index.qmd) | {c['versions']} | "
                    f"[notes](chapters/{s}/notes.qmd) · [notebook](chapters/{s}/{c['notebook']}) · "
                    f"[problems](chapters/{s}/problems.qmd) · [slides](chapters/{s}/pdf/slides.pdf) |\n")
        return out
    sem1 = [c for c in course.chapters if c["num"] in SEMESTER_I]
    sem2 = [c for c in course.chapters if c["num"] not in SEMESTER_I]
    page = (ROOT / "scripts/home-intro.md").read_text()
    if CFG.get("companion"):
        c = CFG["companion"]
        page += (f"\n::: {{.callout-tip appearance=\"simple\"}}\n**Companion course:** "
                 f"[{c['title']}]({c['url']}). {c['blurb']}\n:::\n")
    page += ("\n## Chapters\n\nEach chapter has **lecture notes**, **slides**, a worked "
             "**Jupyter notebook**, and a **problem set**. ★ marks advanced or optional chapters; "
             "the *short* (6–8 week) track uses the chapters tagged `short`.\n\n"
             f"### Semester I: {CFG['semester_titles'][0]}\n\n" + table(sem1)
             + f"\n### Semester II: {CFG['semester_titles'][1]}\n\n" + table(sem2)
             + "\n**Complete notes:** all chapters as one book, [PDF](pdf/all-notes.pdf).\n")
    (ROOT / "index.qmd").write_text(front_matter(
        title=CFG["title"], **({"subtitle": CFG["subtitle"]} if CFG.get("subtitle") else {}),
        toc=False) + page)


def build_config(course, pages):
    def chapter_section(c):
        s = c["slug"]
        return {"section": f"{c['num']} · {c['title']}", "href": f"chapters/{s}/index.qmd",
                "contents": [{"href": f"chapters/{s}/notes.qmd", "text": "Lecture notes"},
                             {"href": f"chapters/{s}/{c['notebook']}", "text": "Example notebook"},
                             {"href": f"chapters/{s}/problems.qmd", "text": "Problem set"}]}
    short = {"course-description": "Course description", "syllabus-full": "Syllabus (two-semester)",
             "syllabus-short": "Syllabus (short track)", "final-project-full": "Final project",
             "mini-project-short": "Mini-project (short track)"}
    syllabus = lambda: [{"href": f"{f}/{stem}.qmd", "text": short.get(stem, title)}  # noqa: E731
                        for f, stem, title in pages]
    cfg = {
        "project": {"type": "website", "output-dir": "_site",
                    "resources": ["chapters/*/pdf/*.pdf", "pdf/*.pdf"]},
        "website": {
            "title": CFG["title"],
            "site-url": SITE_URL,
            "repo-url": f"https://github.com/{REPO}",
            "repo-actions": ["issue"],
            "search": True, "reader-mode": True, "page-navigation": True,
            "navbar": {
                "left": [{"href": "index.qmd", "text": "Home"},
                         {"text": "Course", "menu": syllabus()},
                         {"href": "pdf/all-notes.pdf", "text": "Complete notes (PDF)"}],
                "right": [{"href": "about.qmd", "text": "About"},
                          {"icon": "github", "href": f"https://github.com/{REPO}"}]},
            "sidebar": [{"style": "docked", "collapse-level": 1, "contents": [
                {"section": "Semester I", "contents":
                    [chapter_section(c) for c in course.chapters if c["num"] in SEMESTER_I]},
                {"section": "Semester II", "contents":
                    [chapter_section(c) for c in course.chapters if c["num"] not in SEMESTER_I]},
                {"section": "Course", "contents": syllabus()}]}],
            "page-footer": {
                "left": "© 2026 Babak Badnava · [CC BY-NC-SA 4.0]"
                        "(https://creativecommons.org/licenses/by-nc-sa/4.0/)",
                "right": "Built with [Quarto](https://quarto.org)"}},
        "format": {"html": {"theme": {"light": "cosmo", "dark": "darkly"}, "css": "styles.css",
                            "toc": True, "toc-depth": 2, "html-math-method": "mathjax",
                            "code-copy": True, "code-overflow": "wrap"}},
        "execute": {"enabled": False},
    }
    (ROOT / "_quarto.yml").write_text(
        "# Generated by scripts/build_site.py; edit the script, not this file.\n"
        + yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=100))


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("course", type=Path)
    ap.add_argument("--chapters", help="comma-separated chapter numbers (default: all)")
    ap.add_argument("--no-pdf", action="store_true", help="skip building PDFs")
    ap.add_argument("--no-book", action="store_true", help="reuse the existing build/all-notes.aux")
    args = ap.parse_args()
    course = Course(args.course.resolve())

    if not args.no_book:
        print(">> make book")
        subprocess.run(["make", "-C", str(course.path / "build"), "book"], check=True,
                       capture_output=True)
    (ROOT / "pdf").mkdir(exist_ok=True)
    shutil.copy(course.path / "build/all-notes.pdf", ROOT / "pdf/all-notes.pdf")

    labels_file = ROOT / ".labels.json"
    labels_file.write_text(json.dumps({"labels": course.labels(), "slugs": course.slugs}))
    wanted = {int(x) for x in args.chapters.split(",")} if args.chapters else None
    for ch in course.chapters:
        out = ROOT / "chapters" / ch["slug"]
        ch["notebook"] = sorted((ch["dir"] / "examples").glob("*.ipynb"))[0].name
        if wanted and ch["num"] not in wanted:
            continue
        print(f">> chapter {ch['num']:2d}: {ch['title']}")
        out.mkdir(parents=True, exist_ok=True)
        build_notes(course, ch, out, labels_file)
        build_problems(course, ch, out, labels_file)
        build_notebook(ch, out)
        build_overview(ch, out, ch["notebook"])
        if not args.no_pdf:
            build_pdfs(ch, out)
    pages = build_markdown_pages(course)
    build_home(course)
    build_config(course, pages)
    print("done: now run `quarto render` or `quarto preview`")


if __name__ == "__main__":
    main()
