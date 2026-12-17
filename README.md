# Digital Electronics Notes

Personal LaTeX study notes for EEEN11102 at the University of Manchester, by Gleb Ivanov.

[Download the latest PDF](https://github.com/gulebi/EEEN11102-Notes/releases/latest/download/Digital-Electronics-Notes.pdf) · [All releases](https://github.com/gulebi/EEEN11102-Notes/releases)

## Build

Use TeX Live with `latexmk` and `pdflatex`. In VS Code, install LaTeX Workshop; saving `main.tex` builds the document. Open the PDF with **LaTeX Workshop: View LaTeX PDF** to use the tab viewer and SyncTeX.

```sh
latexmk -pdf main.tex
```

The complete document, including its preamble and title page, stays in `main.tex`. The PDF uses A4 with 4 cm side margins and 2 cm top/bottom margins. `.latexmkrc` builds everything in `build/` and copies only the finished PDF to `main.pdf` in the repository root, including when building outside VS Code. VS Code views `build/main.pdf`, beside its SyncTeX data. Generated PDFs and build files are excluded from Git.

To build and package the publication artifact locally:

```sh
latexmk -pdf -synctex=0 -outdir=build/ci -auxdir=build/ci -out2dir=build/ci main.tex
python scripts/release.py prepare build/ci/main.pdf
```

This creates `dist/Digital-Electronics-Notes.pdf` and `dist/notes-release.json`. Packaging alone does not publish anything. The manifest records the current commit, source date, PDF size and SHA-256 checksum; official release artifacts are built from committed sources in GitHub Actions.

## Publish

Work in `dev`, commit and push changes, then open a pull request into `master` and use **Create a merge commit**. Keep the `dev` branch. Pushes to `dev` and pull requests do not run GitHub Actions.

After `master` is updated, GitHub Actions tests the publication script, builds `main.tex` and publishes the PDF in Releases. Manual workflow runs on `master` remain available. Previous releases remain available; re-running the same commit does not create a duplicate. A failed upload stays a draft, and an older workflow cannot replace a newer release as Latest.

The existing `master` branch remains the default branch and keeps its commit history. The first download becomes available after the first successful workflow run. The published filename is always `Digital-Electronics-Notes.pdf`, regardless of the source filename `main.tex`.

For the first publication, run these commands from the repository root:

```sh
git switch dev
git add -A
git commit -m "Configure notes build and release publishing"
git push -u origin dev
```

On GitHub, open a pull request with **base: master** and **compare: dev**, then choose **Create a merge commit**. This triggers the release workflow. The generated `main.pdf` is removed from Git tracking but remains on disk and in earlier commits; new PDFs are distributed through Releases.

## Repository structure

- `main.tex` - complete LaTeX source; its filename is unchanged.
- `images/` - figures and diagrams.
- `unused.txt` - unused LaTeX code.
- `.latexmkrc` and `.vscode/settings.json` - shared build and editor settings.
- `.github/workflows/notes.yml` - build and release workflow.
- `scripts/release.py` - package the PDF and publish the verified artifact.
- `tests/test_release.py` - publication checks, run with `python -m unittest discover -s tests -v`.
- `build/` - ignored auxiliary files, CI output and the pre-migration PDF backup.
- `dist/` - ignored release PDF and metadata.
