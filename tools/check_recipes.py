#!/usr/bin/env python3
"""Check that every recipe follows 00_Template/REZEPT_TEMPLATE.md.

The template is the schema: its frontmatter defines the allowed keys and their
types, its level-2 headings define the allowed sections and their order.
Requires PyYAML, which is installed together with yamllint.
"""

import re
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "00_Template" / "REZEPT_TEMPLATE.md"
UNMIGRATED = ROOT / "tools" / "unmigrated-recipes.txt"

# All other template sections may be left out if a dish does not need them.
REQUIRED_SECTIONS = ("Zutaten", "Zubereitung")

# Files next to the recipes that the other recipe checks ignore as well.
IGNORED_FILES = ("README.md", "index.md", "combined.md", "*.bak.md")

# Keys that accept more types than the example value in the template shows.
EXTRA_TYPES = {"servings": (int, str), "rating": (int, float)}

# Code blocks and comments. One pattern for both, because a comment inside of a
# code block is code and vice versa. Unclosed ones run to the end of the file.
SKIPPED = re.compile(
    r"^ {0,3}(`{3,}(?=[^`\n]*$)|~{3,}).*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z)"
    r"|<!--.*?(?:-->|\Z)",
    re.DOTALL | re.MULTILINE,
)

# A text line underlined with "=" or "-". After headings, quotes, list items and
# rules, such a line is a horizontal rule instead.
UNDERLINED = re.compile(
    r"^ {0,3}(?!#|>|[-+*] |\d+[.)] |[-=*_ \t]+$)(\S.*)\n {0,3}(=+|-+)[ \t]*$",
    re.MULTILINE,
)


def parse(path):
    """Return frontmatter, level-1 headings and (level-2 heading, body) pairs."""
    match = re.match(
        r"---\n(.*?)\n---\n(.*)", path.read_text(encoding="utf-8"), re.DOTALL
    )
    if not match:
        raise ValueError("no frontmatter enclosed in '---' lines")

    meta = yaml.safe_load(match[1])
    if not isinstance(meta, dict):
        raise TypeError("frontmatter is not a list of 'key: value' pairs")

    return meta, *parse_body(match[2])


def parse_body(body):
    """Return level-1 headings and (level-2 heading, body) pairs."""
    # Lines in comments and code blocks are not headings.
    body = SKIPPED.sub(lambda match: "(code block)\n" if match[1] else "", body)
    # Convert underlined headings to the "#" syntax.
    body = UNDERLINED.sub(
        lambda match: f"{'#' if match[2][0] == '=' else '##'} {match[1]}", body
    )
    titles = re.findall(r"^# (.+?)\s*$", body, re.MULTILINE)
    parts = re.split(r"^## (.+?)\s*$", body, flags=re.MULTILINE)
    return titles, list(zip(parts[1::2], parts[2::2]))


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
        errors.append("the only level-1 heading must be identical to 'title'")

    names = [name for name, _ in sections]
    errors += [f"missing section '{n}'" for n in REQUIRED_SECTIONS if n not in names]
    errors += [f"unknown section '{n}'" for n in names if n not in allowed]
    errors += [
        f"empty section '{name}', fill it or leave it out"
        for name, body in sections
        if not body.strip()
    ]

    known = [name for name in names if name in allowed]
    if known != [name for name in allowed if name in known]:
        errors.append(f"sections must appear once, in this order: {', '.join(allowed)}")

    return errors


def check_recipe(path, schema, allowed):
    """Return all deviations of one recipe from the template."""
    try:
        meta, headings, sections = parse(path)
    except (TypeError, ValueError, yaml.YAMLError) as error:
        return [str(error)]
    return check_frontmatter(meta, schema) + check_body(
        meta.get("title"), headings, sections, allowed
    )


def find_recipes(root):
    """Return all recipes by name, selected like in the release workflow."""
    return {
        path.relative_to(root).as_posix(): path
        for path in sorted(root.glob("[0-9]*_*/**/*.md"))
        # Symlinks, also to directories, are not released.
        if path.is_file()
        and path.resolve() == path
        and path.relative_to(root).parts[0] != TEMPLATE.parent.name
        and not any(map(path.match, IGNORED_FILES))
    }


def main():
    """Check all recipes and return the exit code."""
    schema, _, sections = parse(TEMPLATE)
    allowed = [name for name, _ in sections]
    unmigrated = set(UNMIGRATED.read_text(encoding="utf-8").split())
    recipes = find_recipes(ROOT)

    failed = False
    for name in sorted(unmigrated - recipes.keys()):
        failed = True
        print(f"FAIL {name}: does not exist, remove it from {UNMIGRATED.name}")

    for name, path in recipes.items():
        errors = check_recipe(path, schema, allowed)
        if name in unmigrated:
            if errors:
                print(f"SKIP {name}: not migrated yet, {len(errors)} deviations")
                continue
            errors = [f"is migrated, remove it from {UNMIGRATED.name}"]
        for error in errors:
            failed = True
            print(f"FAIL {name}: {error}")
        if not errors:
            print(f"OK   {name}")

    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
