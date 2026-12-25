"""Build the PDFs of a release with Pandoc and XeLaTeX and check their text."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from check_recipes import ROOT, find_recipes, read_recipe
from test_check_recipes import release_script

# Values with quotes, comments, line breaks and LaTeX or Markdown syntax.
RECIPE = r"""---
title: 'Test & \textbf{Name} $x$'
version: '1.0--b # \textbf{x} {} $%&_~^ \undefined' # comment
servings: '2 # *große* \textbf{Teller}' # comment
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

Text
"""
INFO = r"Portionen: 2 # *große* \textbf{Teller} · Vorbereitung: 15 Minuten Zutaten"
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
        cls.recipes = find_recipes(ROOT)
        for name, path in cls.recipes.items():
            (root / name).parent.mkdir(exist_ok=True)
            shutil.copy(path, root / name)
        (root / "99_Test").mkdir()
        (root / "99_Test/special.md").write_text(RECIPE, encoding="utf-8")
        (root / "tools").symlink_to(ROOT / "tools")
        subprocess.run(
            ["bash", "-c", release_script()],
            cwd=root,
            check=True,
            env={**os.environ, "GITHUB_REF_NAME": "test"},
        )
        cls.texts = {path.stem: pdf_text(path) for path in (root / "dist").iterdir()}
        cls.combined = cls.texts.pop("KochenMitKI_test")

    def test_files(self):
        """There is one PDF per recipe."""
        names = [path.stem for path in self.recipes.values()] + ["special"]
        self.assertCountEqual(self.texts, names)

    def test_recipes(self):
        """Both PDFs show servings, total time and version of every recipe."""
        for path in self.recipes.values():
            meta, _ = read_recipe(path)
            with self.subTest(path.stem):
                info = re.compile(
                    rf"Portionen: {re.escape(str(meta['servings']))} · "
                    rf"[^·]+ · ([^·]+ · )?Gesamt: {re.escape(meta['total_time'])}"
                )
                self.assertRegex(self.texts[path.stem], info)
                self.assertRegex(self.combined, info)
                version = meta["version"]
                self.assertIn(f"Rezeptversion {version} 1", self.texts[path.stem])
                self.assertIn(f"{path.stem} (v{version})", self.combined)

    def test_special_values(self):
        """Values appear literally and below an underlined title."""
        single = self.texts["special"]
        self.assertIn(r"Test & \textbf{Name} $x$", single)
        self.assertIn(f"Setext {INFO}", single)
        self.assertIn(f"Rezeptversion {VERSION} 1", single)
        self.assertIn(f"Setext {INFO}", self.combined)
        self.assertIn(f"special (v{VERSION})", self.combined)

    def test_omitted_times(self):
        """Neither PDF of the recipe with special values shows empty or zero times."""
        _, title, combined = self.combined.partition("Setext Portionen:")
        self.assertTrue(title)
        for text in (self.texts["special"], combined):
            self.assertNotRegex(text, r"\b0 Minuten")
            self.assertNotIn("Kochzeit", text)
            self.assertNotIn("Gesamt", text)


if __name__ == "__main__":
    unittest.main()
