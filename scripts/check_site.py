#!/usr/bin/env python3
"""Sanity checks for the rendered site. Run after `quarto render`:

    python3 scripts/check_site.py

  1. every internal link and #anchor in _site resolves
  2. no solutions anywhere (no solution PDFs, no "Solution." blocks, no {solution})
  3. no raw LaTeX structure left in the generated .qmd pages
  4. no unfilled [PLACEHOLDER] text
Exits non-zero on any failure.
"""
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "_site"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links = set(), []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "a" and a.get("name"):
            self.ids.add(a["name"])
        for key in ("href", "src"):
            if a.get(key):
                self.links.append(a[key])


def main():
    errors = []
    pages = {}
    for html in SITE.rglob("*.html"):
        p = Page()
        p.feed(html.read_text(errors="replace"))
        pages[html.resolve()] = p

    # 1. links and anchors
    checked = 0
    for html, page in pages.items():
        for link in page.links:
            u = urlsplit(link)
            if u.scheme or link.startswith(("//", "mailto:", "javascript:", "data:")):
                continue
            target = html if not u.path else (html.parent / unquote(u.path)).resolve()
            if target.is_dir():
                target = target / "index.html"
            checked += 1
            if not target.exists():
                errors.append(f"broken link {link!r} in {html.relative_to(SITE.resolve())}")
            elif u.fragment and target.suffix == ".html":
                if unquote(u.fragment) not in pages[target].ids:
                    errors.append(f"missing anchor {link!r} in {html.relative_to(SITE.resolve())}")

    # 2. solutions
    for f in SITE.rglob("*"):
        if "solution" in f.name.lower():
            errors.append(f"solution file published: {f.relative_to(SITE)}")
    for f in list(SITE.rglob("*.html")) + list(SITE.rglob("*.json")):
        text = f.read_text(errors="replace")
        if re.search(r"<strong>Solution\.</strong>|\{solution\}|\\begin\{solution", text):
            errors.append(f"solution text in {f.relative_to(SITE)}")

    # 3. leftover LaTeX outside math in generated pages
    for qmd in (ROOT / "chapters").rglob("*.qmd"):
        prose = re.sub(r"\$\$.*?\$\$", "", qmd.read_text(), flags=re.S)   # display math first
        prose = re.sub(r"\$[^$\n]*\$", "", prose)                         # then inline math
        for cmd in re.findall(r"\\(?:begin|end|label|ref|eqref|bookref|cref|textsc|cite)\{", prose):
            errors.append(f"raw LaTeX {cmd} in {qmd.relative_to(ROOT)}")

    # 4. unfinished placeholders must not be published
    for f in SITE.rglob("*.html"):
        if "[PLACEHOLDER" in f.read_text(errors="replace"):
            errors.append(f"unfilled [PLACEHOLDER] in {f.relative_to(SITE)}")

    for e in sorted(set(errors)):
        print("FAIL", e)
    print(f"{len(pages)} pages, {checked} internal links checked, {len(set(errors))} problems")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
