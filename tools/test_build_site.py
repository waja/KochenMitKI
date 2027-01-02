"""Tests for build_site.py."""

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

import yaml
from build_site import (
    build,
    pdf_links,
    render_sections,
    table_text,
    title_anchor,
)
from check_recipes import ROOT, find_recipes, read_recipe

RECIPE = """---
title: "{title}"
draft: {draft}
total_time: "10 Minuten"
tags:
  - schnell
---

# {title}

## Zutaten

| Menge | Zutat  |
| ----- | ------ |
| 1     | Karotte |

## Bewertung

`__` / 5
"""


class RenderTest(unittest.TestCase):
    """Recipes become HTML without markup of their own."""

    def test_html(self):
        """HTML appears as text, and comments disappear."""
        html = render_sections(
            "## A\n\n<script></script>\n\n<b>a</b><!-- -->\n\n[c](javascript:d)\n"
        )
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;b&gt;a", html)
        self.assertNotRegex(html, "<script|<b>|<!--|href")
        html = render_sections('## A\n\n<div title="<!--">\nb <!-- c -->\n</div>\n')
        self.assertIn("&lt;!--&quot;&gt;\nb \n&lt;/div&gt;", html)

    def test_embedded_images(self):
        """Embedded SVG images are shown, but links cannot open them as a page."""
        for data in ("svg+xml;base64,PHN2Zy8+", "svg+xml,%3Csvg/%3E", "png;base64,YQ"):
            html = render_sections(
                f"## A\n\n![b](data:image/{data})\n\n[c](data:image/{data})\n\n"
                f"![d][e] [f][e]\n\n[e]: data:image/{data}\n"
            )
            self.assertEqual(html.count('<img src="data:image/'), 2, html)
            self.assertNotIn("href", html)
        html = render_sections("## A\n\n![b](data:text/html,c) [d](DATA:text/html,e)\n")
        self.assertNotRegex(html, "<img|href")

    def test_spaces_in_paths(self):
        """Spaces in the path of an image work as in the PDFs."""
        source = '<img src="https://e.org/a%20b{}.png" alt="c"{} />'
        for path, suffix, title in (
            ("a b.png", "", ""),
            ("a%20b.png", "", ""),
            ("a  b.png 'T'", "", "T"),
            ('a b.png "T U"', "", "T U"),
            ("a b.png (T)", "", "T"),
            ("a b (1).png", "%20(1)", ""),
        ):
            attribute = f' title="{title}"' if title else ""
            image = source.format(suffix, attribute)
            for text in (
                f"![c](https://e.org/{path})",
                f"![c][d]\n\n[d]: https://e.org/{path}\n[e]: f",
            ):
                with self.subTest(text):
                    html = render_sections(f"## A\n\n{text}\n")
                    self.assertIn(f"<p>{image}</p>\n</section>", html)
        for text in ("`![c](https://a b)`", "[d](javascript:e f)", "[g]: h i"):
            html = render_sections(f"## A\n\n{text}\n")
            self.assertIn(text.strip("`"), html)

    def test_tasks(self):
        """Only list items with "[ ]" or "[x]" become checkboxes."""
        html = render_sections("## Vorbereitung\n\n- [ ] a **b**\n- c\n\n[ ] d\n")
        self.assertEqual(html.count("checkbox"), 1)
        self.assertIn("<span>a <strong>b</strong></span></label>", html)
        html = render_sections("## Vorbereitung\n\n- [x] a\n- [X] b\n- [y] c\n")
        self.assertEqual(html.count('type="checkbox" checked>'), 2)
        self.assertIn("<li>[y] c</li>", html)
        html = render_sections("## Vorbereitung\n\n- ###\n- ### [ ] a\n-\n")
        self.assertNotIn("checkbox", html)

    def test_print_only(self):
        """The section to fill in on paper is left out."""
        html = render_sections(
            "## Zutaten\n\na\n\n## Bewertung\n\nb\n\n## Tipps\n\nc\n"
        )
        self.assertEqual(re.findall("<h2>(.*)</h2>", html), ["Zutaten", "Tipps"])

    def test_anchors(self):
        """Headings have the same unique anchors as on GitHub."""
        html = render_sections(
            "# Soße\n\n## Tipps & Tricks\n\n### 1. **Rote** `Soße`\n\n### Soße\n\n"
            "> ### [Soße](a)\n\n### !\n\n## Soße 1\n"
        )
        self.assertEqual(
            re.findall('id="([^"]*)"', html),
            ["tipps--tricks", "1-rote-soße", "soße-1", "soße-2", "-1", "soße-1-1"],
        )

    def test_title_anchor(self):
        """The title has its own anchor, and equal headings get other ones."""
        for title, anchor in {
            "Crème brûlée (süß) & Soße": "crème-brûlée-süß--soße",
            "Cr&egrave;me **1/2**": "crème-12",
            "Zutaten": "zutaten",
        }.items():
            self.assertEqual(title_anchor(f"# {title}\n\n## Zutaten\n"), anchor)
        html = render_sections("# Zutaten\n\n## Zutaten\n\n### Zutaten\n")
        self.assertEqual(re.findall('id="([^"]*)"', html), ["zutaten-1", "zutaten-2"])

    def test_ingredients_beside_steps(self):
        """The style sheet finds the section with the ingredients, and only this one."""
        style = (ROOT / "site/style.css").read_text(encoding="utf-8")
        self.assertIn(".recipe > .aside {", style)
        html = render_sections("# Zutaten\n\n## Zutaten\n\na\n\n## Zubereitung\n")
        self.assertEqual(
            re.findall("<section (.*)>", html),
            ['id="zutaten-1" class="aside"', 'id="zubereitung"'],
        )

    def test_table_headings(self):
        """Only the headings of ingredients can be hidden."""
        table = "## A\n\n| {} | {} |\n| - | - |\n| a | b |\n"
        html = render_sections(table.format("Menge", "Zutat"))
        self.assertIn('<table class="ingredients">', html)
        html = render_sections(table.format("Kühlschrank", "Gefrierfach"))
        self.assertIn("<table>", html)

    def test_introduction(self):
        """Text between the title and the first section is kept, but not the title."""
        html = render_sections("<!-- a -->\n\n# b\n\n> c <i>\n\n## Zutaten\n\nd\n")
        self.assertRegex(
            html, r"(?s)^<div>\n<blockquote>.*c &lt;i&gt;.*</div>\n<section"
        )
        self.assertNotIn("<h1", html)
        html = render_sections("<!-- a -->\n\n# b\n\n## Zutaten\n\nd\n")
        self.assertTrue(html.startswith("<section"))
        html = render_sections("## Zutaten\n\nd\n\n# b\n\ne\n")
        self.assertNotIn("<h1", html)
        self.assertIn("<p>e</p>", html)

    def test_table_text(self):
        """The search finds the text that the page shows, not its Markdown."""
        for cell, text in {
            "Cr&egrave;me fra&#xEE;che": "Crème fraîche",
            "Salz &amp; Pfeffer &lt;b&gt;": "Salz & Pfeffer <b>",
            "&amp;egrave;": "&egrave;",
            "**Rot**kohl [Bete](https://example.org)": "Rotkohl Bete",
            "Zwie&shy;bel <!-- a --><b>": "Zwiebel <b>",
        }.items():
            with self.subTest(cell):
                self.assertEqual(table_text(f"| A |\n| - |\n| {cell} |\n"), text)
        table = "\n\n| A |\n| - |\n| {} |\n\n"
        parts = ["## Zutaten", "## Bewertung", "### Notizen", "## Tipps"]
        body = "".join(part + table.format(part[-3:]) for part in parts)
        self.assertEqual(table_text(body), "ten pps")


class BuildTest(unittest.TestCase):
    """The website has a start page and a page for each recipe."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.site = self.root / "site"

    def add(self, name, title="A & <b>", draft="false"):
        """Write a recipe."""
        path = self.root / "01_Test" / f"{name}.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(RECIPE.format(title=title, draft=draft), encoding="utf-8")

    def read(self, name):
        """Return a page."""
        return (self.site / name).read_text(encoding="utf-8")

    def test_repository(self):
        """Every link on the start page of the real recipes has a page."""
        build(self.site)
        links = re.findall(r'<li [^>]*><a href="([^"]+)"', self.read("index.html"))
        released = [
            path
            for path in find_recipes(ROOT).values()
            if not read_recipe(path)[0].get("draft")
        ]
        self.assertEqual(len(links), len(released))
        for link in links:
            self.assertTrue((self.site / unquote(link)).is_file(), link)

    def test_drafts(self):
        """Drafts are left out, and a site without recipes is an error."""
        self.add("Entwurf", draft="true")
        with self.assertRaises(ValueError):
            build(self.site, self.root)
        self.add("Fertig")
        build(self.site, self.root)
        self.assertNotIn("Entwurf", self.read("index.html"))
        self.assertFalse((self.site / "Entwurf.html").exists())

    def test_text(self):
        """Titles are escaped, and the search finds ingredients."""
        self.add("Rezept")
        build(self.site, self.root)
        for page in ("index.html", "Rezept.html"):
            self.assertIn("A &amp; &lt;b&gt;", self.read(page))
        # GitHub ignores the tag, but keeps the spaces.
        self.assertIn('<h1 id="a--">A &amp; &lt;b&gt;</h1>', self.read("Rezept.html"))
        self.assertRegex(self.read("index.html"), 'data-search="schnell[^"]*Karotte')

    def test_search(self):
        """The search finds decoded ingredients, and the attribute stays escaped."""
        self.add("Rezept")
        path = self.root / "01_Test" / "Rezept.md"
        text = path.read_text(encoding="utf-8")
        cell = "Cr&egrave;me &quot;&gt;&lt;script&gt;"
        text = text.replace("Karotte", cell)
        text += "\n## Bewertung\n\n| A |\n| - |\n| Papier |\n"
        path.write_text(text, encoding="utf-8")
        build(self.site, self.root)
        page = self.read("index.html")
        self.assertIn("Crème &quot;&gt;&lt;script&gt;", page)
        self.assertNotIn('"><script>', page)
        self.assertNotIn("Papier", page)
        self.assertIn("Crème", self.read("Rezept.html"))

    def test_links(self):
        """Links between recipes lead to their pages, links to other sites stay."""
        for name in ("Rezept", "Grün #1", "Entwurf"):
            self.add(name, draft=str(name == "Entwurf").lower())
        path = self.root / "01_Test" / "Rezept.md"
        text = path.read_text(encoding="utf-8")
        page = "Gr%C3%BCn%20%231.html"
        links = {
            "Gr%C3%BCn%20%231.md": page,
            "<./../01_Test/Grün %231.md#zutaten>": f"{page}#zutaten",
            "/01_Test/Gr%C3%BCn%20%231.md": page,
            "https://example.org/Rezept.md": "https://example.org/Rezept.md",
            "//example.org/Rezept.md": "//example.org/Rezept.md",
            "http://[": "http://%5B",
            "#zutaten": "#zutaten",
            "Entwurf.md": None,
            "../README.md": None,
            "../../Rezept.md": None,
        }
        lines = "".join(f"- [**a**]({link})\n" for link in links)
        path.write_text(f"{text}\n## Notizen\n\n{lines}", encoding="utf-8")
        build(self.site, self.root)
        found = re.findall(r"<a([^>]*)><strong>a<", self.read("Rezept.html"))
        self.assertEqual(
            found, [f' href="{link}"' if link else "" for link in links.values()]
        )

    def test_versions(self):
        """Only a release links to PDFs, and only development has a notice."""
        self.add("Rezept")
        link = "https://example.org/v1/Rezept.pdf"
        build(self.site, self.root, {"Rezept.pdf": link})
        self.assertIn(f'"{link}"', self.read("Rezept.html"))
        self.assertNotIn("notice", self.read("Rezept.html"))
        self.site = self.root / "development"
        build(self.site, self.root, development=True)
        self.assertNotIn(".pdf", self.read("Rezept.html"))
        for page in ("index.html", "Rezept.html"):
            self.assertIn('class="notice"', self.read(page))

    def test_pdf_links(self):
        """The tag and the filename are one encoded path segment each."""
        asset = {"name": "a #+1.pdf", "state": "uploaded"}
        for tag, segment in {
            "v1.0": "v1.0",
            "release/1.0": "release%2F1.0",
            "v1#a": "v1%23a",
            "v1?a": "v1%3Fa",
            "v1%2Fa": "v1%252Fa",
        }.items():
            link = f"/a/b/releases/download/{segment}/a%20%23%2B1.pdf"
            self.assertEqual(
                pdf_links("https://github.com/a/b", tag, [asset])["a #+1.pdf"],
                f"https://github.com{link}",
            )

    def test_renamed_pdfs(self):
        """Links use the names from GitHub, and uploads must be complete."""
        self.add("Grün #1")
        self.add("Rezept")
        asset = {"name": "Grun.1.pdf", "label": "Grün #1.pdf", "state": "uploaded"}
        other = {"name": "Rezept.pdf", "label": "", "state": "uploaded"}
        url = "https://github.com/a/b"
        with self.assertRaisesRegex(ValueError, "no Grün #1.pdf"):
            incomplete = [asset | {"state": "starter"}, other]
            build(self.site, self.root, pdf_links(url, "v1", incomplete))
        build(self.site, self.root, pdf_links(url, "v1", [asset, other]))
        for page, name in {"Grün #1": "Grun.1", "Rezept": "Rezept"}.items():
            link = f'"{url}/releases/download/v1/{name}.pdf"'
            self.assertIn(link, self.read(f"{page}.html"))

    def test_old_site(self):
        """A second build cannot leave pages of old recipes behind."""
        self.add("Rezept")
        build(self.site / "development", self.root)
        build(self.site, self.root)
        for name in ("index.html", "Rezept.html"):
            with self.assertRaisesRegex(ValueError, "already contains a site"):
                build(self.site, self.root)
            (self.site / name).unlink()

    def test_other_repository(self):
        """A release shows only its own recipes, not those of this checkout."""
        self.add("Rezept")
        build(self.site, self.root)
        self.assertEqual(
            {page.name for page in self.site.glob("*.html")},
            {"index.html", "Rezept.html"},
        )

    def test_missing_pdfs(self):
        """A missing PDF is an error before any page is written, except for drafts."""
        self.add("Rezept")
        self.add("Entwurf", draft="true")
        for pdfs in ({}, {"Anderes.pdf": "a"}):
            with self.assertRaisesRegex(ValueError, "no Rezept.pdf"):
                build(self.site, self.root, pdfs)
        self.assertFalse(self.site.exists())
        build(self.site, self.root, {"Rezept.pdf": "a"})

    def test_development_pdfs(self):
        """The PDFs of a release can differ from the recipes in development."""
        self.add("Rezept")
        with self.assertRaisesRegex(ValueError, "do not match"):
            build(self.site, self.root, {"Rezept.pdf": "a"}, development=True)
        self.assertFalse(self.site.exists())

    def test_interrupted_build(self):
        """A build that stopped between two pages can be repeated without old pages."""
        self.add("Alt")
        self.add("Rezept")
        write = Path.write_text

        def interrupt(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if path.name == "Alt.html":
                raise KeyboardInterrupt

        with (
            mock.patch.object(Path, "write_text", interrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            build(self.site, self.root)
        self.add("Alt", draft="true")
        build(self.site, self.root)
        self.assertEqual(
            {page.name for page in self.site.glob("*.html")},
            {"index.html", "Rezept.html"},
        )


class WorkflowTest(unittest.TestCase):
    """The website is published after a release, but not for pull requests."""

    def test_permissions(self):
        """Only the deployment can write, and it skips pull requests."""
        text = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        workflow = yaml.safe_load(text)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        build_job, deploy = workflow["jobs"]["build"], workflow["jobs"]["deploy"]
        self.assertNotIn("permissions", build_job)
        self.assertEqual(deploy["permissions"], {"pages": "write", "id-token": "write"})
        self.assertEqual(deploy["if"], "github.event_name != 'pull_request'")
        self.assertEqual(deploy["needs"], "build")

    def test_hidden_files(self):
        """The page of a recipe can start with a dot and must be published."""
        text = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        upload = yaml.safe_load(text)["jobs"]["build"]["steps"][-1]
        self.assertIn("upload-pages-artifact", upload["uses"])
        self.assertIs(upload["with"]["include-hidden-files"], True)

    def test_release_workflow_name(self):
        """GitHub ignores an unknown workflow name without an error."""
        pages, release = (
            yaml.safe_load(
                (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8")
            )
            for name in ("pages", "release")
        )
        # YAML 1.1 reads the key "on" as true.
        self.assertEqual(pages[True]["workflow_run"]["workflows"], [release["name"]])


if __name__ == "__main__":
    unittest.main()
