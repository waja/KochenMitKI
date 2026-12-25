"""Build the PDFs of a release with Pandoc and XeLaTeX and check their text."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from check_recipes import ROOT, find_recipes, parse
from prepare_recipe import INFO, is_zero, plain
from test_check_recipes import release_script

END = "Schluss des Rezepts mit Sonderzeichen"

# Values with quotes, comments, line breaks and LaTeX or Markdown syntax.
SPECIAL = rf"""---
title: 'Test & \textbf{{Name}} $x$'
version: '1.0--b # \textbf{{x}} {{}} $%&_~^ \undefined' # comment
servings: '2 # *große* \textbf{{Teller}}' # comment
prep_time: |
  15
  Minuten
cook_time: '0 Minuten'
total_time: '' # comment
lang: de
---

Setext
======

## Zutaten

{END}
"""

# Recipes with only a total time and without any times.
TOTAL = """---
title: "Nur Gesamtzeit"
version: "1.0"
servings: 2
prep_time: ""
cook_time: "00 Minuten"
total_time: "0,5 Stunden"
lang: "de"
---

# Nur Gesamtzeit

## Zutaten

Text
"""
NO_TIMES = TOTAL.replace("0,5 Stunden", "0:00").replace("Nur Gesamtzeit", "Ohne Zeiten")

SPECIAL_INFO = (
    r"Portionen: 2 # *große* \textbf{Teller} · Vorbereitung: 15 Minuten Zutaten"
)
VERSION = r"1.0--b # \textbf{x} {} $%&_~^ \undefined"


def pdf_pages(path):
    """Return the text of each page of a PDF with single spaces."""
    result = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        check=True,
        capture_output=True,
        text=True,
    )
    return [" ".join(page.split()) for page in result.stdout.split("\f")]


def words(text):
    """Return a pattern for a heading, whose quotes and line breaks differ in PDFs."""
    return r"[\W_]*".join(re.sub(r"[\W_]", "", text))


def literal(text):
    """Return a pattern for this text with line breaks and quotes as in PDFs."""
    chars = [re.escape(char) for char in text.replace(" ", "")]
    return "(?:- | )?".join(chars).replace('"', '["”]')


def split_recipes(pages, recipes):
    """Return the text of each recipe in the collection, given in the same order."""
    texts = {}
    # Going backwards never reaches the table of contents and keeps recipes with
    # the same title apart, as every recipe starts on a new page.
    for stem, (_, titles, _) in reversed(recipes.items()):
        start = len(pages) - 1
        while start >= 0 and not re.match(words(titles[0]), pages[start]):
            start -= 1
        if start < 0:
            raise AssertionError(f"{stem} is missing in the collection")
        texts[stem] = " ".join(pages[start:])
        pages = pages[:start]
    return texts


def unused(name, taken):
    """Return the name, extended until it is not taken."""
    while name in taken:
        name += "x"
    return name


class ReleaseTest(unittest.TestCase):
    """The release contains all recipes and shows their frontmatter values."""

    @classmethod
    def setUpClass(cls):
        """Build all recipes and one with special values in a temporary directory."""
        with tempfile.TemporaryDirectory() as directory:
            cls.build(Path(directory).resolve())

    @classmethod
    def build(cls, root):
        """Run the release script in a directory and read the PDFs."""
        recipes = find_recipes(ROOT)
        for name, path in recipes.items():
            (root / name).parent.mkdir(exist_ok=True)
            shutil.copy(path, root / name)
        stems = {path.stem for path in recipes.values()}
        category = root / unused("99_Test", {path.name for path in root.iterdir()})
        category.mkdir()
        cls.special = unused("special", stems)
        for name, text in (
            (cls.special, SPECIAL),
            (unused("total", stems), TOTAL),
            (unused("without_times", stems), NO_TIMES),
        ):
            (category / f"{name}.md").write_text(text, encoding="utf-8")
        cls.recipes = {path.stem: parse(path) for path in find_recipes(root).values()}

        combined = unused("KochenMitKI_test", cls.recipes)
        (root / "tools").symlink_to(ROOT / "tools")
        subprocess.run(
            ["bash", "-c", release_script()],
            cwd=root,
            check=True,
            env={
                **os.environ,
                "GITHUB_REF_NAME": combined.removeprefix("KochenMitKI_"),
            },
        )
        pages = {path.stem: pdf_pages(path) for path in (root / "dist").iterdir()}
        order = (root / "recipe_list.txt").read_text(encoding="utf-8").split("\0")[:-1]
        stems = [Path(name).stem for name in order]
        cls.sections = split_recipes(
            pages[combined], {stem: cls.recipes[stem] for stem in stems}
        )
        cls.combined = " ".join(pages.pop(combined))
        cls.texts = {stem: " ".join(text) for stem, text in pages.items()}

    def test_files(self):
        """There is one PDF per recipe."""
        self.assertCountEqual(self.texts, self.recipes)

    def test_recipes(self):
        """Both PDFs show exactly the nonempty and nonzero values of every recipe."""
        for stem, (meta, titles, sections) in self.recipes.items():
            values = {label: plain(meta[key]) for key, label in INFO.items()}
            shown = {
                label: value
                for label, value in values.items()
                if value and not is_zero(value)
            }
            info = " · ".join(f"{label}: {value}" for label, value in shown.items())
            # The last match is the recipe itself, not the table of contents.
            start = re.compile(f"{words(titles[0])}(.*?){words(sections[0][0])}")
            for text in (self.texts[stem], self.sections[stem]):
                with self.subTest(stem, combined=text is self.sections[stem]):
                    line = start.findall(text)[-1]
                    # The pattern itself would be an unreadable message.
                    found = re.match(rf"[\W_]*{literal(info)}(?!\w)", line)
                    self.assertTrue(found, f"{info!r} not found in {line!r}")
                    for label in values.keys() - shown.keys():
                        self.assertNotIn(f"{label}:", line)
            version = plain(meta["version"]) or "unknown"
            self.assertIn(f"Rezeptversion {version} 1", self.texts[stem])
            self.assertIn(f"{plain(stem)} (v{version})", self.combined)

    def test_special_values(self):
        """Values appear literally and below an underlined title."""
        single = self.texts[self.special]
        self.assertIn(r"Test & \textbf{Name} $x$", single)
        self.assertIn(f"Setext {SPECIAL_INFO}", single)
        self.assertIn(f"Rezeptversion {VERSION} 1", single)
        self.assertIn(f"Setext {SPECIAL_INFO}", self.combined)
        self.assertIn(f"{self.special} (v{VERSION})", self.combined)

    def test_omitted_times(self):
        """Neither PDF of the recipe with special values shows empty or zero times."""
        for text in (self.texts[self.special], self.combined):
            self.assertEqual(text.count(END), 1)
            _, title, text = text.partition(END)[0].rpartition("Setext Portionen:")
            self.assertTrue(title)
            self.assertNotRegex(text, r"\b0 Minuten")
            self.assertNotIn("Kochzeit", text)
            self.assertNotIn("Gesamt", text)


if __name__ == "__main__":
    unittest.main()
