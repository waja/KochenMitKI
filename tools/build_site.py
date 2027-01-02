#!/usr/bin/env python3
"""Build the cookbook website from the recipes.

Usage: build_site.py OUTPUT_DIR [--recipes DIR] [--development]
                     [--repository-url URL --release-tag TAG --assets FILE]

The output directory must not contain a site, so that no pages of old recipes remain.
Without a release, the pages have no links to the PDFs. The file is the output of
"gh release view --json assets", and the build fails if the PDF of a recipe is missing.
Drafts are left out. Recipes are untrusted input, so HTML in them appears as text.
"""

import argparse
import importlib
import json
import os
import re
import shutil
import sys
from html import escape, unescape
from itertools import count, pairwise
from pathlib import Path
from string import Template
from types import SimpleNamespace
from urllib.parse import quote, unquote, urlsplit

from check_recipes import COMMENT_OR_TAG, ROOT, find_recipes, read_recipe
from markdown_it import MarkdownIt, helpers
from markdown_it.common.normalize_url import validateLink
from markdown_it.token import Token
from prepare_recipe import INFO, is_zero, plain

sys.path.insert(0, str(ROOT / "bin"))
make_index = importlib.import_module("make_index")

SITE = ROOT / "site"
ASSETS = ("style.css", "search.js")
COLORS = 4

# Shown on all pages of recipes that are not released yet
NOTICE = '<p class="notice">Entwicklungsstand, noch nicht veröffentlicht</p>'

# Form fields to fill in on paper
PRINT_ONLY = {"Bewertung"}

# Headings of the tables with ingredients
INGREDIENTS = ["Menge", "Zutat"]


def render_html(_self, tokens, index, _options, _env):
    """Drop comments and show any other HTML as text."""
    return escape(COMMENT_OR_TAG.sub(r"\1", tokens[index].content))


def render_checkbox(_self, tokens, index, _options, _env):
    """Render the start or end of a task."""
    if tokens[index].nesting > 0:
        checked = " checked" if tokens[index].content else ""
        return f'<label><input type="checkbox"{checked}><span>'
    return "</span></label>"


def validate_link(url):
    """Accept the same embedded images as the PDFs, including SVG."""
    return url.lower().startswith("data:image/") or validateLink(url)


def parse_destination(text, start, end):
    """Accept spaces in web addresses, like Pandoc and the recipe check."""
    result = helpers.parseLinkDestination(text, start, end)
    # Other text stays visible, such as "[Hinweis]: Erst kosten".
    web = re.compile(r"https?://|data:", re.IGNORECASE).match(text, start, end)
    while result.ok and web:
        space = re.compile(r"[ \t]+(?=[^\s\"'])").match(text, result.pos, end)
        if not space:
            break
        part = helpers.parseLinkDestination(text, space.end(), end)
        # The title can also be in parentheses.
        if not part.ok or re.fullmatch(r"\(.*\)", part.str):
            break
        result.str += f"%20{part.str}"
        result.pos = part.pos
    return result


def create_parser():
    """Return a Markdown parser for untrusted recipes."""
    parser = MarkdownIt("commonmark").enable("table")
    parser.validateLink = validate_link
    parser.helpers = SimpleNamespace(
        parseLinkDestination=parse_destination,
        parseLinkLabel=helpers.parseLinkLabel,
        parseLinkTitle=helpers.parseLinkTitle,
    )
    parser.add_render_rule("html_block", render_html)
    parser.add_render_rule("html_inline", render_html)
    parser.add_render_rule("task_open", render_checkbox)
    parser.add_render_rule("task_close", render_checkbox)
    return parser


def add_checkboxes(tokens):
    """Turn list items that start with "[ ]" or "[x]" into tasks."""
    for index, token in enumerate(tokens[2:], 2):
        start = [previous.type for previous in tokens[index - 2 : index]]
        if start != ["list_item_open", "paragraph_open"] or not token.children:
            continue
        first = token.children[0]
        if first.type == "text" and re.match(r"\[[ xX]\] ", first.content):
            task = Token("task_open", "", 1, content=first.content[1].strip())
            first.content = first.content[4:]
            token.children.insert(0, task)
            token.children.append(Token("task_close", "", -1))


def add_anchors(tokens):
    """Give all headings the same anchors as GitHub, so that links work in both places."""
    used = {""}
    for index, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        text = "".join(
            child.content
            for child in tokens[index + 1].children
            if child.type in ("text", "code_inline")
        )
        name = re.sub(r"[^\w -]", "", text.lower()).replace(" ", "-")
        names = (f"{name}-{number}" if number else name for number in count())
        anchor = next(anchor for anchor in names if anchor not in used)
        used.add(anchor)
        token.attrSet("id", anchor)


def title_anchor(body):
    """Return the anchor of the title, which the page shows in its header."""
    tokens = create_parser().parse(body)
    add_anchors(tokens)
    return next(
        (
            token.attrGet("id")
            for token in tokens
            if token.type == "heading_open" and token.tag == "h1" and not token.level
        ),
        "",
    )


def mark_ingredients(tokens):
    """Mark the tables whose columns are clear without their headings."""
    for index, token in enumerate(tokens):
        if token.type != "table_open":
            continue
        end = next(i for i in range(index, len(tokens)) if tokens[i].type == "tr_close")
        cells = [part.content for part in tokens[index:end] if part.type == "inline"]
        if cells == INGREDIENTS:
            token.attrSet("class", "ingredients")


def link_pages(tokens, source, pages):
    """Let relative links lead to the pages of other recipes.

    Links to other files of the repository become text, as the site lacks these files.
    So do links to embedded images, which may be shown but not opened as a page.
    """
    for token in tokens:
        link_pages(token.children or (), source, pages)
        link = token.attrGet("href") or ""
        if link.lower().startswith("data:"):
            del token.attrs["href"]
            continue
        # Neither links to other sites nor to a section of the same recipe
        if re.match(r"[a-z][a-z0-9+.-]*:|//|#|\Z", link, re.IGNORECASE):
            continue
        url = urlsplit(link)
        # As on GitHub, a leading "/" stands for the root of the repository.
        start = source.parent.parent if url.path.startswith("/") else source.parent
        target = Path(os.path.normpath(start / unquote(url.path).lstrip("/")))
        if target in pages:
            fragment = f"#{url.fragment}" if url.fragment else ""
            token.attrSet("href", f"{quote(target.stem)}.html{fragment}")
        else:
            del token.attrs["href"]


def remove_print_only(tokens):
    """Remove the sections to fill in on paper."""
    kept = []
    keep = True
    for token, heading in zip(tokens, [*tokens[1:], None]):
        if token.type == "heading_open" and token.tag == "h2" and not token.level:
            keep = heading.content not in PRINT_ONLY
        if keep:
            kept.append(token)
    tokens[:] = kept


def render_sections(body, source=ROOT, pages=()):
    """Return a recipe without its title as HTML.

    The source is the file of the recipe, the pages are the files of all published ones.
    """
    parser = create_parser()
    tokens = parser.parse(body)
    add_checkboxes(tokens)
    add_anchors(tokens)
    mark_ingredients(tokens)
    link_pages(tokens, source, pages)
    remove_print_only(tokens)
    # The page shows the title in its header.
    titles = [
        index
        for index, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag == "h1" and not token.level
    ]
    for index in reversed(titles):
        del tokens[index : index + 3]
    starts = [
        index
        for index, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag == "h2" and not token.level
    ]
    # An introduction is optional.
    intro = tokens[: starts[0] if starts else len(tokens)]
    html = parser.renderer.render(intro, parser.options, {}).strip()
    sections = [f"<div>\n{html}\n</div>"] if html else []
    for start, end in zip(starts, [*starts[1:], len(tokens)]):
        anchor = tokens[start].attrs.pop("id")
        html = parser.renderer.render(tokens[start:end], parser.options, {})
        # The anchor can differ, for example if the recipe has the same title.
        aside = tokens[start + 1].content == "Zutaten"
        style = ' class="aside"' if aside else ""
        sections.append(f'<section id="{escape(anchor)}"{style}>\n{html}</section>')
    return "\n".join(sections)


def table_text(body):
    """Return the visible text of all tables, such as the ingredients."""
    parser = create_parser()
    tokens = parser.parse(body)
    remove_print_only(tokens)
    cells = (
        parser.renderer.render([token], parser.options, {})
        for previous, token in pairwise(tokens)
        if previous.type == "td_open"
    )
    # The cells contain only tags from the renderer, as it escapes all other text.
    text = unescape(re.sub(r"<[^>]*>", "", " ".join(cells)))
    return text.replace("\N{SOFT HYPHEN}", "")


def fill(name, **values):
    """Fill in a template. The values are HTML."""
    return Template((SITE / name).read_text(encoding="utf-8")).substitute(values)


def load(path):
    """Return the values that both the start page and the recipe page show."""
    meta, body = read_recipe(path)
    info = {label: plain(meta.get(key)) for key, label in INFO.items()}
    return {
        "body": body,
        "path": path,
        "draft": bool(meta.get("draft")),
        "name": path.stem,
        "category": re.sub(r"^\d+ – ", "", make_index.category_name(path.parent)),
        "title": plain(meta.get("title")),
        "description": plain(meta.get("description")),
        "version": plain(meta.get("version")) or "unknown",
        "info": {
            label: value
            for label, value in info.items()
            if value and not is_zero(value)
        },
        "search": " ".join([*map(plain, meta.get("tags") or []), table_text(body)]),
    }


def pdf_links(repository_url, tag, assets):
    """Return the links to the uploaded files of a release by their original name.

    GitHub changes names with spaces or special characters. The action that publishes
    the release then keeps the original name as the label.
    """
    # The tag can contain "/" and "#".
    url = f"{repository_url}/releases/download/{quote(tag, safe='')}"
    return {
        asset.get(key): f"{url}/{quote(asset['name'])}"
        for key in ("label", "name")
        for asset in assets
        if asset["state"] == "uploaded"
    }


def recipe_page(recipe, pages, color, pdf, notice):
    """Return the page of a recipe."""
    title = escape(recipe["title"])
    link = f'<a href="{escape(pdf)}">PDF öffnen</a>' if pdf else ""
    return fill(
        "recipe.html",
        notice=notice,
        color=color,
        category=escape(recipe["category"]),
        title=title,
        heading=f'<h1 id="{escape(title_anchor(recipe["body"]))}">{title}</h1>',
        description=escape(recipe["description"]),
        version=escape(recipe["version"]),
        info="".join(
            f"<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>"
            for label, value in recipe["info"].items()
        ),
        pdf=link,
        sections=render_sections(recipe["body"], recipe["path"], pages),
    )


def start_page(categories, notice):
    """Return the start page with the recipes of each category."""
    bands = []
    for index, (category, recipes) in enumerate(categories.items()):
        items = "\n".join(
            f'<li data-search="{escape(recipe["search"])}">'
            f'<a href="{quote(recipe["name"])}.html">{escape(recipe["title"])}</a>'
            f'<p>{escape(recipe["description"])}</p>'
            f'<small>{escape(recipe["info"].get(INFO["total_time"], ""))}</small></li>'
            for recipe in recipes
        )
        bands.append(
            f'<section class="band" data-color="{index % COLORS}">\n'
            f"<h2>{escape(category)}</h2>\n<ul>\n{items}\n</ul>\n</section>"
        )
    return fill("index.html", notice=notice, categories="\n".join(bands))


def build(output, root=ROOT, pdfs=None, development=False):
    """Write all pages to the output directory, with the links from pdf_links."""
    if development and pdfs is not None:
        raise ValueError("the PDFs of a release do not match the development version")
    if any(output.glob("*.html")):
        raise ValueError(f"{output} already contains a site, delete it first")
    categories = {}
    for path in find_recipes(root.resolve()).values():
        recipe = load(path)
        if not recipe["draft"]:
            categories.setdefault(recipe["category"], []).append(recipe)
    if not categories:
        raise ValueError("no recipes found")
    pages = {recipe["path"] for recipes in categories.values() for recipe in recipes}
    missing = {f"{path.stem}.pdf" for path in pages}.difference(pdfs or ())
    if pdfs is not None and missing:
        raise ValueError(f"the release has no {', '.join(sorted(missing))}")

    notice = NOTICE if development else ""
    files = {"index.html": start_page(categories, notice)}
    for index, recipes in enumerate(categories.values()):
        for recipe in recipes:
            pdf = pdfs and pdfs[f"{recipe['name']}.pdf"]
            page = recipe_page(recipe, pages, index % COLORS, pdf, notice)
            files[f"{recipe['name']}.html"] = page

    output.mkdir(parents=True, exist_ok=True)
    for name in ASSETS:
        shutil.copy(SITE / name, output)
    try:
        for name, page in files.items():
            (output / name).write_text(page, encoding="utf-8")
    except BaseException:
        # Leave no pages behind, so that an interrupted build can be repeated
        for name in files:
            (output / name).unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(description="Build the cookbook website.")
    arguments.add_argument("output", type=Path)
    arguments.add_argument("--recipes", type=Path, default=ROOT, help="repository")
    arguments.add_argument("--development", action="store_true", help="show a notice")
    arguments.add_argument(
        "--repository-url", help="address of the repository on GitHub"
    )
    arguments.add_argument("--release-tag", help="tag of the release with the PDFs")
    arguments.add_argument("--assets", type=Path, help="files of the release as JSON")
    args = arguments.parse_args()
    release = (args.repository_url, args.release_tag, args.assets)
    if any(release) and not all(release):
        arguments.error("the options for a release belong together")
    links = None
    if all(release):
        files = json.loads(args.assets.read_text(encoding="utf-8"))["assets"]
        links = pdf_links(args.repository_url, args.release_tag, files)
    build(args.output, args.recipes, links, args.development)
