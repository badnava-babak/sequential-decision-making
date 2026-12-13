# Sequential Decision Making: course website (preview)

A preview of the course website for *Sequential Decision Making: Optimization, Control, and
Reinforcement Learning*. Only **Chapter 5 (LQR & LQG)** is published here.

**Live site:** https://badnava-babak.github.io/sdm-site-demo/

## How it's built

The LaTeX sources stay the single source of truth. Each chapter is converted automatically:

| Source (course repo) | Site page |
|---|---|
| `notes/body.tex` | `chapters/<slug>/notes.qmd`, via pandoc and a Lua filter that turns theorems into numbered blocks and labels into cross-refs |
| `assignments/problems.tex` | `chapters/<slug>/problems.qmd` (solutions are stripped before conversion) |
| `examples/*.ipynb` | rendered as a page from its saved outputs, with an "Open in Colab" badge |
| notes, slides, pset | PDFs under `chapters/<slug>/pdf/` |

```bash
scripts/build_chapter.sh ../courses/sequential-decision-making 05-lqr-lqg   # regenerate pages
quarto preview                                                              # local preview
quarto publish gh-pages                                                     # deploy
```

Requires [Quarto](https://quarto.org) (it bundles pandoc) and `latexmk` for the PDFs.

## License

[CC BY-NC-SA 4.0](LICENSE)
