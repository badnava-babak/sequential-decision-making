#!/usr/bin/env python3
"""Copy a chapter notebook into the site, adding an "Open in Colab" badge and a
Colab-only install cell after the title cell. Saved outputs are kept as-is
(the site does not re-execute notebooks).

    python3 scripts/prepare_notebook.py <src.ipynb> <dst.ipynb> <repo> <path-in-repo>
"""
import json
import sys

src, dst, repo, path = sys.argv[1:5]
nb = json.load(open(src))
colab = f"https://colab.research.google.com/github/{repo}/blob/main/{path}"
badge = {
    "cell_type": "markdown", "metadata": {},
    # Badge and text share one paragraph, so Quarto renders an inline badge, not a captioned figure.
    "source": [f"[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)]({colab}) ",
               "Runs as-is in the course `uv` environment; on Colab, run the install cell below first."],
}
install = {
    "cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
    "source": ["# Colab only: python-control is not preinstalled there.\n",
               "%pip install -q control"],
}
nb["cells"][1:1] = [badge, install]
json.dump(nb, open(dst, "w"), indent=1, ensure_ascii=False)
print(f"wrote {dst}")
