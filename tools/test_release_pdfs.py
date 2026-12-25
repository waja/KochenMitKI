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


def pdf_text(path):
    """Return the text of a PDF with single spaces."""
    result = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        check=True,
        capture_output=True,
        text=True,
    )
    return " ".join(result.stdout.split())


def squash(text):
    """Return only letters and digits, as line breaks and quotes differ in PDFs."""
    return re.sub(r"[\W_]", "", text)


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
        cls.texts = {path.stem: pdf_text(path) for path in (root / "dist").iterdir()}
        cls.combined = cls.texts.pop(combined)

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
            info = "".join(squash(label + value) for label, value in shown.items())
            # The last match is the recipe itself, not the table of contents.
            start = re.compile(f"{squash(titles[0])}(.*?){squash(sections[0][0])}")
            for text in (self.texts[stem], self.combined):
                with self.subTest(stem, combined=text is self.combined):
                    line = start.findall(squash(text))[-1]
                    self.assertTrue(line.startswith(info), line)
                    for label in values.keys() - shown.keys():
                        self.assertNotIn(label, line)
            version = plain(meta["version"])
            self.assertIn(f"Rezeptversion {version} 1", self.texts[stem])
            self.assertIn(f"{stem} (v{version})", self.combined)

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
