"""Tests for check_recipes.py."""

import tempfile
import unittest
from pathlib import Path

from check_recipes import find_recipes, parse_body


def headings(body):
    """Return the level-1 and level-2 headings that the checker finds."""
    titles, sections = parse_body(body)
    return titles, [name for name, _ in sections]


class ParseBodyTest(unittest.TestCase):
    """Only headings that are rendered as such are counted."""

    def test_comment_opener_in_code_block(self):
        """It does not hide the rest of the recipe."""
        for fence in ("```", "~~~~"):
            body = f"# A\n\n{fence}html\n<!-- open\n{fence}\n\n## B\n\nText\n"
            self.assertEqual(headings(body), (["A"], ["B"]))

    def test_unclosed_comment(self):
        """It hides the rest of the recipe."""
        self.assertEqual(headings("# A\n\n## B\n\n<!-- open\n\n## C\n"), (["A"], ["B"]))

    def test_hidden_headings(self):
        """Headings in comments and code blocks are ignored."""
        hidden = "# X\n\n## X\n\nX\n===\n\nX\n---\n"
        for start, end in (("<!--", "-->"), ("```", "```"), ("~~~", "~~~")):
            body = f"# A\n\n{start}\n{hidden}{end}\n\n## B\n"
            self.assertEqual(headings(body), (["A"], ["B"]))

    def test_code_fence_in_comment(self):
        """It does not start a code block."""
        self.assertEqual(headings("# A\n\n<!--\n```\n-->\n\n## B\n"), (["A"], ["B"]))

    def test_underlined_headings(self):
        """They are equivalent to headings with "#"."""
        self.assertEqual(headings("A\n===\n\nB\n---\n\nText\n"), (["A"], ["B"]))

    def test_multiline_heading(self):
        """All lines of an underlined heading belong to its name."""
        self.assertEqual(headings("# A\n\nX\nB\n---\n"), (["A"], ["X\nB"]))

    def test_hash_in_heading(self):
        """A leading "#1" is text, closing hashes are not."""
        self.assertEqual(headings("#1 A\n===\n\n## B ##\n"), (["#1 A"], ["B"]))

    def test_code_block_in_list(self):
        """It ends within the list."""
        body = "# A\n\n- ```text\n  # X\n  ```\n\n## B\n\n# C\n"
        self.assertEqual(headings(body), (["A", "C"], ["B"]))

    def test_empty_sections(self):
        """A comment alone is not content."""
        body = "## A\n\n<!-- comment -->\n\n## B\n\n- item\n\n## C\n"
        self.assertEqual(parse_body(body)[1], [("A", False), ("B", True), ("C", False)])

    def test_horizontal_rules(self):
        """Dashes only underline a heading below a text line."""
        for before in ("Text\n", "- item", "1. item", "> quote", "### C", "```\n```"):
            body = f"# A\n\n## B\n\n{before}\n---\n"
            self.assertEqual(headings(body), (["A"], ["B"]))


class FindRecipesTest(unittest.TestCase):
    """The checker selects the same files as the release workflow."""

    def test_selection(self):
        """Only regular Markdown files in category directories are recipes."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name in (
                "01_A/recipe.md",
                "01_A/sub/nested.md",
                "01_A/README.md",
                "01_A/directory.md/note.txt",
                "00_Template/other.md",
                "docs/other.md",
                "02_root.md",
            ):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            (root / "01_A/link.md").symlink_to(root / "docs/other.md")
            (root / "01_A/linked").symlink_to(root / "docs")
            (root / "03_Linked").symlink_to(root / "docs")

            self.assertEqual(
                list(find_recipes(root)), ["01_A/recipe.md", "01_A/sub/nested.md"]
            )


if __name__ == "__main__":
    unittest.main()
