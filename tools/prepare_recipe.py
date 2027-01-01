#!/usr/bin/env python3
"""Prepare a recipe for the release PDFs and print it.

Usage: prepare_recipe.py body|metadata|footer|overview|draft FILE

body      Markdown text with servings and times below the title
metadata  YAML with the title and language for the PDF of the recipe
footer    LaTeX macro with the recipe version
overview  Markdown list item with the file name and recipe version
draft     "true" for a draft, otherwise "false"

Frontmatter values are plain text, so Markdown and LaTeX syntax in them is escaped.
"""

import re
import sys
from pathlib import Path

import yaml
from check_recipes import read_recipe
from markdown_it import MarkdownIt

INFO = {
    "servings": "Portionen",
    "prep_time": "Vorbereitung",
    "cook_time": "Kochzeit",
    "total_time": "Gesamt",
}

# The second line contains characters that TeX fonts would combine or replace.
LATEX = {char: f"\\{char}" for char in "{}#$%&_"} | {
    **{char: f"{char}{{}}" for char in "-,<>!?"},
    "\\": r"\textbackslash{}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "'": r"\textquotesingle{}",
    '"': r"\textquotedbl{}",
    "`": r"\textasciigrave{}",
}


def plain(value):
    """Return a frontmatter value as a single line of text."""
    return "" if value is None else " ".join(str(value).split())


def is_zero(value):
    """Tell whether a value consists only of zeros and units of time."""
    units = r"min(uten?)?|std|stunden?|sek(unden?)?|tag(en?)?|h|s"
    rest = re.sub(rf"[0\s.,:]|{units}|und", "", value, flags=re.IGNORECASE)
    return "0" in value and not rest


def escape_markdown(text):
    """Escape all ASCII punctuation, but dots only in an ellipsis or a list number."""
    text = re.sub(r"[!-\-/:-@\[-`{-~]|\.(?=\.)", r"\\\g<0>", text)
    # Pandoc also reads single letters and Roman numerals as list numbers.
    number = r"\d+|[A-Za-z]|[ivxlcdm]+|[IVXLCDM]+"
    return re.sub(rf"\A({number})\.(?=\s|\Z)", r"\1\.", text)


def escape_latex(text):
    """Escape LaTeX syntax."""
    return text.translate(str.maketrans(LATEX))


def add_info(meta, body):
    """Add servings and times below the title, without empty values and zero times."""
    values = {label: plain(meta.get(key)) for key, label in INFO.items()}
    info = " · ".join(
        f"**{label}:** {escape_markdown(value)}"
        for label, value in values.items()
        if value and not is_zero(value)
    )
    if not info:
        return body
    for token in MarkdownIt("commonmark").parse(body):
        # Text after a title in a list or quote would split the list or quote.
        if token.type == "heading_open" and token.tag == "h1" and not token.level:
            lines = body.split("\n")
            lines[token.map[1] : token.map[1]] = ["", info, ""]
            return "\n".join(lines)
    raise ValueError("no title outside of lists and quotes")


def prepare(part, path):
    """Return the requested part of a recipe."""
    meta, body = read_recipe(path)
    version = plain(meta.get("version")) or "unknown"
    if part == "body":
        return add_info(meta, body)
    if part == "metadata":
        # Pandoc reads metadata as Markdown.
        shown = {
            key: escape_markdown(plain(meta[key]))
            for key in ("title", "lang")
            if key in meta
        }
        return yaml.safe_dump(shown)
    if part == "footer":
        return f"\\newcommand{{\\recipeversion}}{{{escape_latex(version)}}}"
    if part == "overview":
        return f"- {escape_markdown(plain(path.stem))} (v{escape_markdown(version)})"
    if part == "draft":
        return "true" if meta.get("draft") else "false"
    raise ValueError(f"unknown part '{part}'")


if __name__ == "__main__":
    print(prepare(sys.argv[1], Path(sys.argv[2])))
