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
and checks their text. `pdf_filter.lua` rejects local images during the build. The test needs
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
