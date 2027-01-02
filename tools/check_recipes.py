#!/usr/bin/env python3
"""Check that every recipe follows 00_Template/REZEPT_TEMPLATE.md.

The template is the schema: its frontmatter defines the allowed keys and their
types, its level-2 headings define the allowed sections and their order.
Requires markdown-it-py and PyYAML, which is installed together with yamllint.
"""

import re
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "00_Template" / "REZEPT_TEMPLATE.md"

# All other template sections may be left out if a dish does not need them.
REQUIRED_SECTIONS = ("Zutaten", "Zubereitung")

# Files next to the recipes that the other recipe checks ignore as well.
IGNORED_FILES = ("README.md", "index.md", "combined.md", "*.bak.md")

# Keys that accept more types than the example value in the template shows.
EXTRA_TYPES = {"servings": (int, str), "rating": (int, float)}

# actions/upload-artifact rejects most of these characters. It accepts a backslash and
# other control characters, but actions/download-artifact then creates a directory or
# changes the name, so the release would lack the PDF or rename it.
UNSUPPORTED_IN_FILENAME = re.compile(r'["<>:|*?\\\x00-\x1f\x7f]')

# As in CommonMark, an unclosed comment runs to the end of the file.
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
# The values of attributes can contain ">" and the start of a comment.
TAG = r"</?[a-z](?:\"[^\"]*\"|'[^']*'|[^\"'>])*>"
COMMENT_OR_TAG = re.compile(rf"{COMMENT.pattern}|({TAG})", re.DOTALL | re.IGNORECASE)

# Such as \input, \includegraphics, \lstinputlisting and \InputIfFileExists. \csname can
# build any of these names. TeX has more ways to hide a command, so this list only
# reports mistakes early. The PDFs show LaTeX in recipes as text, see release.yml.
LATEX_FILE = re.compile(
    r"\\(?:[a-z@]*(?:include|input)[a-z@]*|XeTeX(?:pic|pdf)file"
    r"|openin|csname|special)(?![a-z@])",  # codespell:ignore openin
    re.IGNORECASE,
)


class ImageParser(HTMLParser):
    """Collect the paths of all images in HTML."""

    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        """Add the path of an image."""
        # As in browsers, the first of several attributes with this name counts.
        source = next((value for name, value in attrs if name == "src"), None)
        if tag == "img" and source:
            self.images.append(source.strip())


def read_recipe(path):
    """Return frontmatter and body."""
    match = re.match(
        r"---\n(.*?)\n---\n(.*)", path.read_text(encoding="utf-8"), re.DOTALL
    )
    if not match:
        raise ValueError("no frontmatter enclosed in '---' lines")

    meta = yaml.safe_load(match[1])
    if not isinstance(meta, dict):
        raise TypeError("frontmatter is not a list of 'key: value' pairs")

    return meta, match[2]


def parse(path):
    """Return frontmatter, level-1 headings and (level-2 heading, has content) pairs."""
    meta, body = read_recipe(path)
    return meta, *parse_body(body)


def parse_body(body):
    """Return level-1 headings and (level-2 heading, has content) pairs.

    Level-1 headings in lists and quotes are None, as they cannot be the title.
    """
    titles, sections = [], []
    tokens = MarkdownIt("commonmark").parse(body)
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag == "h1":
            titles.append(None if token.level else tokens[index + 1].content)
        elif token.type == "heading_open" and token.tag == "h2":
            sections.append((tokens[index + 1].content, False))
        elif (
            sections
            # Text, code, HTML and rules at any depth, but not the text of headings.
            and token.nesting == 0
            and tokens[index - 1].type != "heading_open"
            # A comment alone is not content.
            and (token.type != "html_block" or COMMENT.sub("", token.content).strip())
        ):
            sections[-1] = (sections[-1][0], True)
    return titles, sections


def check_frontmatter(meta, schema):
    """Compare keys and value types with the template."""
    errors = [f"missing key '{key}'" for key in schema if key not in meta]
    errors += [f"unknown key '{key}'" for key in meta if key not in schema]

    for key in [key for key in schema if key in meta]:
        types = EXTRA_TYPES.get(key, (type(schema[key]),))
        # Compare exact types, because bool is a subclass of int.
        if type(meta[key]) not in types:
            expected = " or ".join(t.__name__ for t in types)
            found = type(meta[key]).__name__
            errors.append(f"'{key}' must be {expected}, found {found}")
        elif isinstance(meta[key], list):
            # All list items in the template are strings.
            errors += [
                f"'{key}' must only contain str, found {type(item).__name__}"
                for item in meta[key]
                if not isinstance(item, str)
            ]

    modified = meta.get("last_modified")
    if isinstance(modified, str):
        try:
            # fromisoformat() also accepts other ISO formats such as YYYYMMDD.
            valid = date.fromisoformat(modified).isoformat() == modified
        except ValueError:
            valid = False
        if not valid:
            errors.append(f"'last_modified' is not a YYYY-MM-DD date: {modified}")

    return errors


def check_body(title, headings, sections, allowed):
    """Compare the title and the sections with the template."""
    errors = []
    if headings != [title]:
        errors.append(
            "the only level-1 heading must be identical to 'title' "
            "and not be in a list or quote"
        )

    names = [name for name, _ in sections]
    errors += [f"missing section '{n}'" for n in REQUIRED_SECTIONS if n not in names]
    errors += [f"unknown section '{n}'" for n in names if n not in allowed]
    errors += [
        f"empty section '{name}', fill it or leave it out"
        for name, has_content in sections
        if not has_content
    ]

    known = [name for name in names if name in allowed]
    if known != [name for name in allowed if name in known]:
        errors.append(f"sections must appear once, in this order: {', '.join(allowed)}")

    return errors


def image_sources(tokens):
    """Yield the sources of all images, also of those in the text of other images."""
    for token in tokens:
        if token.type == "image":
            yield token.attrs["src"]
        yield from image_sources(token.children or ())


def find_images(body):
    """Return the paths of all images in Markdown and HTML."""
    markdown = MarkdownIt("commonmark")
    # Unlike CommonMark, Pandoc accepts "file:" and spaces in the path of an image.
    markdown.validateLink = lambda url: True
    # A path ends before an empty line and before the start or end of a code block.
    newline = r"\n(?![ \t]*(?:\n|```|~~~))"
    path = rf"(?:[^()<>\"'\n]|(?<=\S)[\"']|{newline}|\([^()<>\"'\n]*\))+"
    # Definitions can also be in quotes and lists.
    block = r"(?:[ \t]*(?:>|(?:[*+-]|\d+[.)])[ \t]))*[ \t]*"
    definition = rf"^({block}\[[^]\n]+\]:)([^<>\"'\n]+)"
    for pattern in (rf"(\]\()({path})", definition):
        body = re.sub(
            pattern,
            lambda match: match[1] + re.sub(r"(?<=\S)\s+(?=\S)", "%20", match[2]),
            body,
            flags=re.MULTILINE,
        )
    # CommonMark has no footnotes, but list items have the same indentation.
    body = re.sub(
        r"^([ \t]*(?:(?:[>*+-]|\d+[.)])[ \t]+)+|) {0,3}\[\^[^]\n]+\]:[ \t]*"
        r"(?:\n(?:[ \t]*\n)*(?: {4}|\t))?",
        r"\1-   ",
        body,
        flags=re.MULTILINE,
    )
    references = {}
    tokens = markdown.parse(body, references)
    html = "\n".join(
        COMMENT_OR_TAG.sub(r"\1", part.content)
        for token in tokens
        for part in (token, *(token.children or ()))
        if part.type in ("html_block", "html_inline")
    )
    # Pandoc also reads Markdown within HTML, except for elements with literal text.
    text = re.sub(
        r"<(pre|script|style|textarea)\b.*?(?:</\1\s*>|\Z)",
        "",
        html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(rf"{TAG}|<[^<>]*>", "", text, flags=re.IGNORECASE)
    tokens += markdown.parse(text, references)
    images = list(image_sources(tokens))
    parser = ImageParser()
    parser.feed(html)
    return images + parser.images


def check_nested_sections(body):
    """Reject sections in lists and quotes, as the site cannot leave them out."""
    tokens = MarkdownIt("commonmark").parse(body)
    return [
        f"section '{tokens[index + 1].content}' must not be in a list or quote"
        for index, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag == "h2" and token.level
    ]


def check_local_files(body):
    """Reject local images and common LaTeX commands that can load files.

    Pandoc looks for the files in the root of the repository instead of the directory
    of the recipe, so a path that works on GitHub does not work in the PDFs.
    """
    errors = [
        f"local images are not supported: {image}"
        for image in find_images(body)
        if not re.match(r"https?://|data:", image, re.IGNORECASE)
    ]
    # Pandoc and CommonMark differ in what is code, so this applies to code as well.
    errors += [
        f"LaTeX commands that can load files are not supported: {command}"
        for command in LATEX_FILE.findall(body)
    ]
    return errors


def check_filename(path):
    """Reject filenames whose PDF would not reach the release unchanged."""
    if UNSUPPORTED_IN_FILENAME.search(path.name):
        return [
            (
                "the filename must not contain control characters, line breaks or any "
                r'of " < > : | * ? \, because the release cannot transfer a PDF with '
                "this name, rename the file"
            )
        ]
    return []


def check_recipe(path, schema, allowed):
    """Return all deviations of one recipe from the template."""
    errors = check_filename(path)
    try:
        meta, body = read_recipe(path)
    except (TypeError, ValueError, yaml.YAMLError) as error:
        return [*errors, str(error)]
    return (
        errors
        + check_frontmatter(meta, schema)
        + check_body(meta.get("title"), *parse_body(body), allowed)
        + check_local_files(body)
        + check_nested_sections(body)
    )


def find_recipes(root):
    """Return all recipes by name.

    A recipe is a file directly within a numbered category directory. The same
    rule applies to bin/make_index.py and the release workflow.
    """
    return {
        path.relative_to(root).as_posix(): path
        for path in sorted(root.glob("*/*.md"))
        if re.match(r"[0-9]+_", path.parent.name)
        and path.parent.name != TEMPLATE.parent.name
        and path.is_file()
        # Neither the file nor its directory is a symlink.
        and path.resolve() == path and not any(map(path.match, IGNORED_FILES))
    }


def find_duplicates(recipes):
    """Return recipes whose filename an earlier recipe already uses.

    The release names the PDFs after the file, so one would overwrite the other.
    """
    names = [path.name for path in recipes.values()]
    return [
        recipe for index, recipe in enumerate(recipes) if names[index] in names[:index]
    ]


def main():
    """Check all recipes and return the exit code."""
    schema, _, sections = parse(TEMPLATE)
    allowed = [name for name, _ in sections]
    recipes = find_recipes(ROOT)

    failed = False
    for name in find_duplicates(recipes):
        failed = True
        print(f"FAIL {name}: another category has a recipe with this filename")

    for name, path in recipes.items():
        errors = check_recipe(path, schema, allowed)
        for error in errors:
            failed = True
            print(f"FAIL {name}: {error}")
        if not errors:
            print(f"OK   {name}")

    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
