---
path: AGENTS.md
---

# Repository-specific agent instructions

The shared [waja/waja AGENTS.md](https://github.com/waja/waja/blob/main/AGENTS.md) applies to this repository. Before making changes, retrieve and read the current central `AGENTS.md`; the link alone does not load its instructions. This file records the repository-specific validation requirements and language convention.

## Language

- For issues and pull requests that concern recipes or recipe content, German is preferred. This includes the title, description, and discussion when the subject is specifically a recipe.
- Use English for all other issues and pull requests, including repository maintenance, tooling, CI, and general technical work.
- Keep source code, identifiers, code comments, workflow configuration, and technical project documentation in English.
- The German preference is a limited exception for recipe-related issue/PR communication; it does not change the default language for technical project work.

## Recipes

- Create and change recipes according to `00_Template/README.md` and verify them with `make check-recipes`.

## Linting and validation

- When changing source files, recipes, configuration, or GitHub Actions workflows, review the Super-Linter configuration in `.github/workflows/test.yml`.
- Check whether the change introduces a file type or use case for which a currently disabled Super-Linter validator should be enabled. Consider the validator's relevance, overlap with existing dedicated checks, and maintenance cost.
- Record the decision in the pull request description or review: enable any newly relevant validator, or briefly explain why no change is needed. Do not enable validators merely because they exist.
- Keep checks focused on file types and tools actually used by this repository. Prefer one clear Python linting approach over overlapping tools, while retaining security checks that are relevant to repository contents.
- If a validator is enabled or disabled, update the comments here or in `.github/workflows/test.yml` when needed so the rationale remains accurate.
- Run the relevant checks locally when practical, and ensure the GitHub Actions checks pass before merging.
