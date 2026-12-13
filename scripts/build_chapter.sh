#!/usr/bin/env bash
# Build the site pages for one chapter from the LaTeX course sources.
#   scripts/build_chapter.sh <course_dir> <chapter_slug>
#   e.g. scripts/build_chapter.sh ../courses/sequential-decision-making 05-lqr-lqg
# Solutions are never built or copied.
set -euo pipefail
COURSE=$(cd "$1" && pwd); SLUG=$2
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC="$COURSE/chapters/$SLUG"; OUT="$ROOT/chapters/$SLUG"
REPO=${REPO:-badnava-babak/sdm-site-demo}
mkdir -p "$OUT/pdf"

# 1. LaTeX -> Quarto Markdown (notes + problems without solutions)
python3 "$ROOT/scripts/tex2qmd.py" "$COURSE" "$SLUG"

# 2. Example notebook(s), with a Colab badge
for nb in "$SRC"/examples/*.ipynb; do
  name=$(basename "$nb")
  python3 "$ROOT/scripts/prepare_notebook.py" "$nb" "$OUT/$name" "$REPO" "chapters/$SLUG/$name"
done

# 3. PDFs (built out-of-tree so the course folder is untouched); pset only, never solutions
TMP=$(mktemp -d)
build_pdf() {  # <dir> <file.tex> <output-name>
  (cd "$SRC/$1" && latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir="$TMP/$1" "$2" >/dev/null)
  cp "$TMP/$1/${2%.tex}.pdf" "$OUT/pdf/$3"
}
build_pdf notes notes.tex notes.pdf
build_pdf slides slides.tex slides.pdf
build_pdf assignments pset.tex pset.pdf
rm -rf "$TMP"
ls -la "$OUT" "$OUT/pdf"
