# Tools

This directory contains the development tooling for the repository.

## Requirements

- Docker installed and running
- `make` available on your PATH

## Usage

All targets are defined in `tasks.mk` and exposed via the root `Makefile`.
Run `make help` from the repository root to see the available targets.

### Markdown

- `make lint-md` – Check Markdown files with markdownlint (no changes)
- `make fix-md` – autofix Markdown files with markdownlint

### Recipes

- `make yamllint` – Check the YAML syntax and style of the recipe frontmatter
- `make check-recipes` – Check recipes against the [recipe template](../00_Template/README.md),
  after running the tests of the check itself

The release workflow prepares the recipes for the PDFs with `prepare_recipe.py`. For pull requests
it checks the recipes and then runs `python3 tools/test_release_pdfs.py`, which builds real PDFs
and checks their text. `pdf_filter.lua` rejects local images during the build
and lets links to other recipes lead to their PDFs. The test needs
Pandoc, XeLaTeX, `poppler-utils` and the Python modules PyYAML and markdown-it-py, so it is not
part of `make check`. Without `rsvg-convert`, it skips SVG images outside of pull requests. The
`test_pdfs` job in `release.yml` lists the packages to install.

For pull requests, the test runs without network access. Recipes that are not merged yet therefore
cannot send requests from the runner, and their images from the web are replaced by the
description. This protects against the content of recipes, not against pull requests that change
the workflow or the tools. The release for a tag and a manual run have network
access and download the images.

### Formatting

- `make format` – Format all files with Prettier
- `make check-fmt` – Verify formatting without writing changes

### Site

`python3 tools/build_site.py OUTPUT_DIR` builds the site from the recipes and the templates in
`site/`. The directory must not contain a site yet. It needs PyYAML and markdown-it-py. `make check-recipes` also runs its tests.

GitHub Pages has only one site per repository, and every deployment replaces it. `pages.yml`
therefore always builds both versions, after a merge into `development` and after a release:

- `/` – recipes of the latest release, with links to its PDFs. Without a release, it redirects to
  `/development/`.
- `/development/` – recipes of the branch `development`, with a notice

Both versions use the templates of `development`. The repository setting "Pages" needs the source
"GitHub Actions". For pull requests, the workflow only builds the site.

The build fails if the latest release has no PDF for one of its recipes. The site then keeps its
last state. Deleting or editing a release does not start the workflow, so start it manually on
`development` then.
A prerelease never becomes the latest release.

### Combined

- `make check` – Run `lint-md` and `check-fmt` together

## Adding new tools

Each tool is a standalone Make target. To add a new one, append a target
to `tasks.mk` following the existing pattern:

```makefile
.PHONY: some-check
some-check:
docker run --rm -v "$(CURDIR)":/workspace -w /workspace python:3.12 bash -c \
"pip install -q ruff && ruff check ."
Keep each target self-contained: one tool, one container, one command.
```
