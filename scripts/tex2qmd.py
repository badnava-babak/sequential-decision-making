#!/usr/bin/env python3
"""Convert one chapter of the LaTeX course into Quarto pages.

    python3 scripts/tex2qmd.py <course_dir> <chapter_slug>

  e.g. python3 scripts/tex2qmd.py ../courses/sequential-decision-making 05-lqr-lqg

Writes chapters/<slug>/notes.qmd and chapters/<slug>/problems.qmd (solutions are
stripped before conversion and never reach the output). The LaTeX stays the
source of truth; rerun this after editing it.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILTER = ROOT / "scripts" / "latex-to-quarto.lua"

THEOREM_ENVS = "theorem|lemma|proposition|corollary|definition|example|remark"

# Text-mode macros from preamble.sty that pandoc cannot see.
EXTRA_MACROS = r"""
\newcommand{\adv}{★}
\newcommand{\advnote}[1]{★ \emph{Advanced:} #1}
"""


def balanced(s: str, start: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket group that opens at s[start]."""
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
    r"""\begin{theorem}[Title] -> \begin{theorem}\textsc{Title} (the Lua filter lifts it)."""
    out, pos = [], 0
    for m in re.finditer(r"\\begin\{(" + THEOREM_ENVS + r")\}\s*\[", tex):
        if m.start() < pos:
            continue
        open_at = m.end() - 1
        close_at = balanced(tex, open_at, "[", "]")
        title = tex[open_at + 1 : close_at - 1]
        out.append(tex[pos : m.start()])
        out.append(f"\\begin{{{m.group(1)}}}\\textsc{{{title}}}")
        pos = close_at
    out.append(tex[pos:])
    return "".join(out)


def strip_solutions(tex: str) -> str:
    tex = re.sub(r"\\begin\{solution\}.*?\\end\{solution\}", "", tex, flags=re.S)
    assert "{solution}" not in tex, "solution environment left over"
    return tex


def prepare_problems(tex: str) -> str:
    tex = strip_solutions(tex)
    tex = re.sub(r"\\ifsolutions.*?\\fi", "", tex, flags=re.S)
    tex = re.sub(r"^\\(title|author|date|maketitle).*$", "", tex, flags=re.M)
    # Outer "Problem N." enumerate -> one subsection per problem.
    tex = re.sub(r"\\begin\{enumerate\}\[label=\\textbf\{Problem[^\n]*\n", "", tex, count=1)
    idx = tex.rfind("\\end{enumerate}")
    tex = tex[:idx] + tex[idx + len("\\end{enumerate}") :]
    n = 0

    def problem_heading(m):
        nonlocal n
        n += 1
        title = m.group(1).rstrip(".").strip()
        return f"\\section*{{Problem {n}: {title}}}\n"

    tex = re.sub(r"^\\item\s*\\textbf\{\((.*?)\)\}\s*", problem_heading, tex, flags=re.M)
    # Inner (a)/(b) lists: the Lua filter restyles them (metadata alpha-lists).
    tex = re.sub(r"\\begin\{enumerate\}\[[^\]]*\]", r"\\begin{enumerate}", tex)
    return tex


def pandoc(tex: str, macros: str, alpha_lists: bool = False) -> str:
    cmd = ["quarto", "pandoc", "-f", "latex", "-t", "markdown-simple_tables",
           "--wrap=none", "--lua-filter", str(FILTER)]
    if alpha_lists:
        cmd += ["-M", "alpha-lists=true"]
    res = subprocess.run(cmd, input=macros + EXTRA_MACROS + tex, capture_output=True,
                         text=True, check=True)
    # A range over a multi-line align ("(a)--(b)") collapses to its single shared number.
    res.stdout = re.sub(r"(@[\w-]+)--\1\b", r"\1", res.stdout)
    if res.stderr.strip():
        print(res.stderr, file=sys.stderr)
    return res.stdout


def front_matter(**kv) -> str:
    lines = ["---"] + [f"{k}: {v}" for k, v in kv.items()] + ["---", ""]
    return "\n".join(lines)


def main():
    course, slug = Path(sys.argv[1]).resolve(), sys.argv[2]
    chap = course / "chapters" / slug
    out = ROOT / "chapters" / slug
    out.mkdir(parents=True, exist_ok=True)
    macros = (course / "shared/latex/optmacros.tex").read_text()

    num = int(slug.split("-")[0])
    # Chapter title from the notes wrapper: \title{Chapter 5 — LQR \& LQG}
    m = re.search(r"\\title\{Chapter \d+ — (.*?)\}", (chap / "notes/notes.tex").read_text())
    name = m.group(1).replace("\\&", "&") if m else slug

    notes = pandoc(mark_theorem_titles((chap / "notes/body.tex").read_text()), macros)
    (out / "notes.qmd").write_text(
        front_matter(title=f'"Chapter {num}: {name}"', subtitle='"Lecture notes"',
                     **{"number-sections": "true"})
        + "{{< include /_macros.qmd >}}\n\n"
        + "::: {.callout-tip appearance=\"minimal\"}\n★ marks advanced material that can be "
          "skipped on a first reading.\n:::\n\n"
        + notes)

    problems = pandoc(prepare_problems((chap / "assignments/problems.tex").read_text()),
                      macros, alpha_lists=True)
    # Words like "solutions of the DARE" are fine; a Solution block is not.
    assert not re.search(r"Solution\.|\{solution\}", problems), "solution leaked into problems.qmd"
    (out / "problems.qmd").write_text(
        front_matter(title=f'"Problem Set {num}: {name}"')
        + "{{< include /_macros.qmd >}}\n\n" + problems)
    print(f"wrote {out/'notes.qmd'} and {out/'problems.qmd'}")


if __name__ == "__main__":
    main()
