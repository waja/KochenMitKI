"""Tests for check_recipes.py."""

import importlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from check_recipes import (
    ROOT,
    TEMPLATE,
    check_body,
    check_filename,
    check_local_files,
    check_nested_sections,
    check_recipe,
    find_duplicates,
    find_recipes,
    parse,
    parse_body,
)
from prepare_recipe import (
    add_info,
    escape_latex,
    escape_markdown,
    is_zero,
    prepare,
)

sys.path.insert(0, str(ROOT / "bin"))
make_index = importlib.import_module("make_index")

LINT_FILES = (".github/workflows/lint-frontmatter.yml", "tools/tasks.mk")


def release_script():
    """Return the shell script that builds the PDFs of a release."""
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(workflow)["jobs"]["build_pdfs"]["steps"]
    return next(step["run"] for step in steps if "recipe_list" in step.get("run", ""))


def guard_script():
    """Return the shell script that runs directly before a release is published."""
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    return yaml.safe_load(workflow)["jobs"]["publish_release"]["steps"][-2]["run"]


def headings(body):
    """Return the level-1 and level-2 headings that the checker finds."""
    titles, sections = parse_body(body)
    return titles, [name for name, _ in sections]


class WorkflowTest(unittest.TestCase):
    """The release workflow checks the recipes before it builds PDFs."""

    def test_check_before_pdfs(self):
        """Without a successful check, no event builds or publishes PDFs."""
        jobs = yaml.safe_load(
            (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        )["jobs"]
        # No condition may skip the check.
        self.assertEqual(
            jobs["lint-frontmatter"],
            {"uses": "./.github/workflows/lint-frontmatter.yml"},
        )
        for name, needed, condition in (
            ("test_pdfs", "lint-frontmatter", "github.event_name == 'pull_request'"),
            ("build_pdfs", "lint-frontmatter", "github.event_name != 'pull_request'"),
            ("publish_release", "build_pdfs", "github.event_name == 'push'"),
        ):
            with self.subTest(name):
                self.assertEqual(jobs[name]["needs"], needed)
                # Functions such as always() would ignore a failed check.
                self.assertEqual(jobs[name]["if"], condition)

    def test_events(self):
        """Only tags that start with "v" can reach the release job."""
        text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        # YAML 1.1 reads the key "on" as true.
        events = yaml.safe_load(text)[True]
        self.assertEqual(set(events), {"pull_request", "push", "workflow_dispatch"})
        self.assertEqual(events["push"], {"tags": ["v*"]})

    def test_permissions(self):
        """The steps that build PDFs get no credentials and can only read."""
        text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        workflow = yaml.safe_load(text)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertNotRegex(text, r"secrets|GITHUB_TOKEN")
        builds = text[: text.index("\n  publish_release:")]
        self.assertNotIn("github.token", builds)
        for name in ("test_pdfs", "build_pdfs"):
            self.assertNotIn("permissions", workflow["jobs"][name])
            checkout = workflow["jobs"][name]["steps"][0]
            self.assertIs(checkout["with"]["persist-credentials"], False)

    def test_artifact(self):
        """The release job gets all PDFs of the build, including hidden files."""
        jobs = yaml.safe_load(
            (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        )["jobs"]
        upload = jobs["build_pdfs"]["steps"][-1]
        download, _, publish = jobs["publish_release"]["steps"]
        self.assertIn("actions/upload-artifact@", upload["uses"])
        self.assertIn("actions/download-artifact@", download["uses"])
        self.assertEqual(upload["with"]["name"], download["with"]["name"])
        self.assertIs(upload["with"]["include-hidden-files"], True)
        self.assertIs(upload["with"]["overwrite"], True)
        self.assertEqual(upload["with"]["path"], "dist/*.pdf")
        self.assertEqual(download["with"]["path"], "dist")
        self.assertEqual(publish["with"]["files"], "dist/*.pdf")

    def test_network(self):
        """Pull requests build PDFs without a network, releases download images."""
        jobs = yaml.safe_load(
            (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        )["jobs"]
        scripts = [step.get("run", "") for step in jobs["test_pdfs"]["steps"]]
        builds = [script for script in scripts if "test_release_pdfs" in script]
        self.assertEqual(len(builds), 1)
        self.assertRegex(
            builds[0],
            r"(?s)^sudo \S+ unshare --net .*--no-new-privs python3 tools/test_release_pdfs",
        )
        self.assertNotIn("unshare", release_script())


class PublishTest(unittest.TestCase):
    """A release is published once, with the PDFs of the tagged commit."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        self.git("init", "--quiet")
        self.git("commit", "--quiet", "--allow-empty", "--message=1")
        self.built = self.git("rev-parse", "HEAD")
        # A stand-in for gh that lists the releases in a file and fails without it.
        gh = self.root / "bin/gh"
        gh.parent.mkdir()
        gh.write_text(f"#!/bin/sh\ncat '{self.root}/releases'\n", encoding="utf-8")
        gh.chmod(0o755)
        self.list_releases("v0.9", "v1.0.1", "xv1.0")

    def git(self, *arguments):
        """Run Git in the repository and return its output."""
        command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org"]
        command += ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
        return subprocess.run(
            [*command, *arguments],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def list_releases(self, *tags):
        """Set the tags of the existing releases."""
        text = "".join(f"{tag}\n" for tag in tags)
        (self.root / "releases").write_text(text, encoding="utf-8")

    def guard(self, tag="v1.0", built=None):
        """Run the check before publishing and return its error, if it fails."""
        process = subprocess.run(
            ["bash", "-c", guard_script()],
            check=False,
            capture_output=True,
            text=True,
            env={
                "PATH": f"{self.root}/bin:{os.environ['PATH']}",
                "BUILT_COMMIT": self.built if built is None else built,
                "GITHUB_REF": f"refs/tags/{tag}",
                "GITHUB_REF_NAME": tag,
                "GITHUB_REPOSITORY": self.root.name,
                "GITHUB_SERVER_URL": f"file://{self.root.parent}",
            },
        )
        return process.stderr or "failed" if process.returncode else None

    def test_new_tag(self):
        """Lightweight and annotated tags of the built commit are published."""
        self.git("tag", "v1.0")
        self.git("tag", "--annotate", "--message=2", "v2/0")
        # A branch with the same name is not the tag.
        self.git("commit", "--quiet", "--allow-empty", "--message=2")
        self.git("branch", "v1.0")
        self.assertIsNone(self.guard())
        self.assertIsNone(self.guard("v2/0"))
        self.list_releases()
        self.assertIsNone(self.guard())

    def test_existing_release(self):
        """A published release or a draft is not changed."""
        self.git("tag", "v1.0")
        self.list_releases("v1.0", "v0.9")
        self.assertIn("already exists", self.guard())

    def test_unknown_releases(self):
        """Without the list of releases, nothing is published."""
        self.git("tag", "v1.0")
        (self.root / "releases").unlink()
        self.assertIsNotNone(self.guard())

    def test_moved_tag(self):
        """PDFs of another commit than that of the tag are not published."""
        self.git("tag", "v1.0")
        self.assertIn("not at the commit", self.guard(built=""))
        self.git("commit", "--quiet", "--allow-empty", "--message=2")
        for options in ((), ("--annotate", "--message=2")):
            self.git("tag", "--force", *options, "v1.0")
            self.assertIn("not at the commit", self.guard())
        self.git("tag", "--delete", "v1.0")
        self.assertIn("not at the commit", self.guard())
        self.assertIn("not at the commit", self.guard(built=""))

    def test_workflow(self):
        """The check gets the built commit, and runs of a tag wait for each other."""
        jobs = yaml.safe_load(
            (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        )["jobs"]
        build, publish = jobs["build_pdfs"], jobs["publish_release"]
        self.assertEqual(
            publish["concurrency"],
            {
                "group": "publish-release-${{ github.ref }}",
                "cancel-in-progress": False,
            },
        )
        self.assertEqual(
            build["outputs"], {"commit": "${{ steps.commit.outputs.commit }}"}
        )
        step = next(step for step in build["steps"] if step.get("id") == "commit")
        output = self.root / "output"
        subprocess.run(
            ["bash", "-c", step["run"]],
            cwd=self.root,
            check=True,
            env={**os.environ, "GITHUB_OUTPUT": str(output)},
        )
        self.assertEqual(output.read_text(encoding="utf-8"), f"commit={self.built}\n")
        guard, release = publish["steps"][-2:]
        self.assertEqual(
            guard["env"]["BUILT_COMMIT"], "${{ needs.build_pdfs.outputs.commit }}"
        )
        self.assertNotIn("if", guard)
        self.assertNotIn("continue-on-error", guard)
        self.assertNotIn("if", release)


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

    def test_nested_headings(self):
        """Headings in lists and quotes are headings, too, but not the title."""
        body = "# A\n\n- # B\n- ## C\n\n> D\n> ===\n"
        self.assertEqual(headings(body), (["A", None, None], ["C"]))

    def test_section_content(self):
        """A comment alone is not content."""
        for content, expected in (
            ("", False),
            ("<!-- comment -->", False),
            ("<!-- a -->\n<!-- b -->", False),
            ("<!-- open", False),
            ("<!-- a --> Text <!-- b -->", True),
            ("```html\n<!-- code -->\n```", True),
            ("    <!-- code -->", True),
            ("- item", True),
            ("---", True),
            ("### B", False),
            ("### B\n\nText", True),
        ):
            with self.subTest(content):
                sections = parse_body(f"## A\n\n{content}\n")[1]
                self.assertEqual(sections, [("A", expected)])

    def test_nested_section_content(self):
        """Sections in quotes and lists have content like any other."""
        for body, expected in (
            ("> ## A\n>\n> Text\n", True),
            ("> ## A\n>\n> ```\n> code\n> ```\n", True),
            ("- ## A\n\n  Text\n", True),
            ("> ## A\n\nText\n", True),
            ("> ## A\n", False),
            ("> ## A\n>\n> <!-- comment -->\n", False),
        ):
            with self.subTest(body):
                self.assertEqual(parse_body(body)[1], [("A", expected)])

    def test_nested_sections(self):
        """The check rejects sections in quotes and lists."""
        for body in ("> ## A\n", "- ## A\n", "> A\n> ---\n", "1. > ## A\n"):
            with self.subTest(body):
                self.assertEqual(
                    check_nested_sections(body),
                    ["section 'A' must not be in a list or quote"],
                )
        for body in ("## A\n\n> ### B\n", "> ```\n> ## A\n> ```\n"):
            with self.subTest(body):
                self.assertEqual(check_nested_sections(body), [])

    def test_horizontal_rules(self):
        """Dashes only underline a heading below a text line."""
        for before in ("Text\n", "- item", "1. item", "> quote", "### C", "```\n```"):
            body = f"# A\n\n## B\n\n{before}\n---\n"
            self.assertEqual(headings(body), (["A"], ["B"]))


class CheckLocalFilesTest(unittest.TestCase):
    """Recipes must not embed files from the repository."""

    def test_local_images(self):
        """They are found wherever Markdown renders an image."""
        for body in (
            "![Bild](../assets/a.png)",
            "![Bild](/assets/a.png)",
            "- Text ![](a.png 'Titel')",
            "| A |\n| - |\n| ![Bild](a.png) |",
            "[![Bild](a.png)](https://example.org)",
            "![Bild][a]\n\n[a]: a.png",
            "## A ![Bild](a.png)",
            "![Bild](file:assets/a.png)",
            "![Bild](file:///assets/a.png)",
            "![Bild](assets/mein bild.png)",
            "![Bild]( <assets/mein bild.png>)",
            "<div>![Bild](a.png)</div>",
            "<div>\n![Bild](a.png)\n</div>",
            '<img alt="Bild" src="../assets/a.png">',
            "Text <img src='a.png'> Text",
            "<img src='a.png' alt='Text src=https://example.org/a.png'>",
            "<IMG alt='a > b'\nsrc = \"Oma's bild.png\"/>",
            "![Bild](mein bild.png 'Titel')",
            "![Bild](assets/a(b).png)",
            "![Bild](mein bild (1).png)",
            "![Bild](Oma's bild.png)",
            "![Bild](mein\nbild.png)",
            "![Bild][a]\n\n[a]: mein bild.png",
            "![Bild][a]\n\n> [a]: mein bild.png",
            "> ![Bild][a]\n>\n> [a]: mein bild.png",
            "- ![Bild][a]\n\n- [a]: mein bild.png",
            "1. - ![Bild][a]\n\n     [a]: mein bild.png",
            "<div>![Bild][a]</div>\n\n[a]: a.png",
            "Text[^1]\n\n[^1]: ![Bild](a.png)",
            "Text[^1]\n\n[^1]:\n    ![Bild](a.png)",
            "Text[^1]\n\n[^1]:\n\n    ![Bild](a.png)",
            "Text[^1]\n\n[^1]: Text\n\n    ![Bild](a.png)",
            "Text[^1]\n\n> [^1]: ![Bild](a.png)",
            "![Text ![Bild](a.png)](https://example.org/b.png)",
            '<div title="<!--">![Bild](a.png)</div>',
            "<div title='<!-- > -->'><img src='a.png'></div>",
        ):
            with self.subTest(body):
                self.assertEqual(len(check_local_files(f"# A\n\n{body}\n")), 1)

    def test_latex_files(self):
        """Commands that load files are found regardless of arguments and context."""
        for body in (
            r"\includegraphics{assets/bild.png}",
            r"\includegraphics[width=5cm]{../assets/bild.png}",
            r"\includegraphics* [width=5cm] {/assets/mein bild}",
            "\\includegraphics\n  [width=5cm]\n  {bild.png}",
            r"\input{assets/text.tex}",
            r"\input assets/text",
            r"\include{text}",
            r"\includepdf{a.pdf}",
            r"\lstinputlisting{a.txt}",
            r"\InputIfFileExists{a.tex}{}{}",
            r'\XeTeXpicfile "a.png"',
            r"\csname input\endcsname{a.tex}",
            r"\openin1=a.tex \read1 to\x \x",  # codespell:ignore openin
            r"\newread\f \openin\f=a.tex",  # codespell:ignore openin
            r"\special{pdf:image (a.png)}",
            r"Text \input{a.tex} Text",
            r"$\input{a.tex}$",
            r"`\input{a.tex}`{=latex}",
            "```{=latex}\n\\input{a.tex}\n```",
            "\\begin{center}\n\n    \\input{a.tex}\n\n\\end{center}",
            "<div>\\input{a.tex}</div>",
        ):
            with self.subTest(body):
                self.assertEqual(len(check_local_files(f"# A\n\n{body}\n")), 1)

    def test_other_text(self):
        """Web images, links, code, comments and other LaTeX load no local files."""
        for body in (
            "![Bild](https://example.org/a.png)",
            "![Bild](https://example.org/mein bild.png)",
            "<div>![Bild](https://example.org/a.png)</div>",
            '<img data-src="a" src="https://example.org/a.png">',
            "<img src='https://example.org/a.png' alt='Text src=a.png'>",
            "\\newpage",
            r"\textbf{Text} \vspace{1cm} $\frac{1}{2}$ \index{input}",
            "input, include und includegraphics",
            "[Rezept](a.md)",
            "`![Bild](a.png)`",
            "```\n![Bild](a.png)\n```",
            "```\n![Bild](a\n```\n\n```\n![Bild](a.png)\n```",
            "- ~~~\n  ![Bild](a\n  ~~~\n\n  ~~~\n  ![Bild](a.png)\n  ~~~",
            "Text[^1]\n\n[^1]:\n        ![Bild](a.png)",
            "Text[^1]\n\n[^1]: Text\n\n        ![Bild](a.png)",
            "<!-- ![Bild](a.png) -->",
            "Text <!-- ![Bild](a.png) <img src='a.png'> --> Text",
            "`![Bild](mein bild.png)` und `<img src='a.png'>`",
            r"\![Bild](mein bild.png) und \<img src='a.png'>",
            "<pre>![Bild](a.png)</pre>",
            '<div title="<!--">Text</div> <!-- ![Bild](a.png) -->',
            "<textarea>\n![Bild](a.png)\n</textarea>",
            "![Bild][a]\n\n[a]: https://example.org/mein bild.png",
            "Text &lt;img src='a.png'&gt; und &#33;[Bild](a.png)",
            "Fertig!",
        ):
            with self.subTest(body):
                self.assertEqual(check_local_files(f"# A\n\n{body}\n"), [])

    def test_recipe(self):
        """The check of a recipe reports them."""
        schema, _, sections = parse(TEMPLATE)
        allowed = [name for name, _ in sections]
        text = TEMPLATE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "recipe.md"
            path.write_text(text, encoding="utf-8")
            before = check_recipe(path, schema, allowed)
            path.write_text(
                f"{text}\n![Bild](a.png)\n\n\\input{{a.tex}}\n", encoding="utf-8"
            )
            after = check_recipe(path, schema, allowed)
            path.write_text(text.replace("## Bew", "> ## Bew"), encoding="utf-8")
            nested = check_recipe(path, schema, allowed)
        error = "section 'Bewertung' must not be in a list or quote"
        self.assertEqual(nested, [*before, error])
        self.assertEqual(
            after,
            [
                *before,
                "local images are not supported: a.png",
                r"LaTeX commands that can load files are not supported: \input",
            ],
        )


class FindRecipesTest(unittest.TestCase):
    """The checker, the index, the release and the lint select the same files."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root)

    def select(self):
        """Return the recipes that all of them agree on."""
        checked = list(find_recipes(self.root))

        with patch.object(make_index, "ROOT", self.root):
            indexed = [
                path.relative_to(self.root).as_posix()
                for category in make_index.find_categories()
                for path in make_index.find_recipes(category)
            ]

        self.assertEqual(checked, indexed)
        self.assertEqual(checked, self.find(".github/workflows/release.yml"))
        for path in LINT_FILES:
            linted = self.find(path)
            recipes = [name for name in linted if not name.startswith("00_Template/")]
            self.assertEqual(checked, recipes)
        return checked

    def find(self, path):
        """Return the files that the find command for recipes in a file selects."""
        text = (ROOT / path).read_text(encoding="utf-8")
        command = re.search(r"find \. -regex .*?(?=-print0|-exec)", text, re.DOTALL)[0]
        result = subprocess.run(
            ["bash", "-c", command + "-print0"],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )
        return sorted(name[2:] for name in result.stdout.split("\0")[:-1])

    def create(self, *names):
        """Create empty files."""
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def release(self):
        """Run the release script on the test files."""
        if not (self.root / "tools").exists():
            (self.root / "tools").symlink_to(ROOT / "tools")
        # A stand-in for pandoc that writes all input files to the output file.
        pandoc = self.root / "bin/pandoc"
        pandoc.parent.mkdir(exist_ok=True)
        pandoc.write_text(
            '#!/bin/bash\nwhile [ "$1" != -o ]; do shift; done\ncat "${@:3}" > "$2"\n',
            encoding="utf-8",
        )
        pandoc.chmod(0o755)
        subprocess.run(
            ["bash", "-c", release_script()],
            cwd=self.root,
            check=True,
            env={
                "PATH": f"{pandoc.parent}:{os.environ['PATH']}",
                "GITHUB_REF_NAME": "test",
            },
        )

    def test_category_names(self):
        """Categories start with a number and an underscore."""
        self.create("01_A/a.md", "2_B/b.md", "103_C_D/c.md")
        self.create("01foo_bar/x.md", "01-A/x.md", "A_01/x.md", "_A/x.md", "٣_A/x.md")
        self.create("00_Template/x.md", "docs/x.md", "docs/01_A/x.md")
        self.assertEqual(self.select(), ["01_A/a.md", "103_C_D/c.md", "2_B/b.md"])

    def test_lint_covers_template(self):
        """The frontmatter lint checks the template, but no notes below it."""
        self.create("00_Template/README.md", "00_Template/a.md", "00_Template/b/c.md")
        for path in LINT_FILES:
            self.assertEqual(self.find(path), ["00_Template/a.md"])

    def test_files(self):
        """Recipes are regular Markdown files directly within a category."""
        self.create("01_A/recipe.md", "01_A/sub/nested.md", "01_A/note.txt")
        self.create("01_A/README.md", "01_A/index.md", "01_A/combined.md")
        self.create("01_A/old.bak.md", "01_A/directory.md/note.txt", "02_root.md")
        self.create("docs/other.md")
        (self.root / "01_A/link.md").symlink_to(self.root / "docs/other.md")
        (self.root / "03_Linked").symlink_to(self.root / "docs")
        self.assertEqual(self.select(), ["01_A/recipe.md"])

    def test_unsupported_filenames(self):
        """The check finds and rejects recipes whose PDF cannot be transferred."""
        names = [f"01_A/a{char}b.md" for char in '\t\n"*:<>?\\|']
        self.create("01_A/Süß & (sauer), 1½ 'x' [y].md", "01_A/.hidden.md", *names)
        found = self.select()
        rejected = [name for name in found if check_filename(self.root / name)]
        self.assertEqual(rejected, names)
        self.assertEqual(len(found), len(names) + 2)
        self.assertTrue(check_filename(Path("01_A/a\rb.md")))
        errors = check_recipe(self.root / names[0], {}, [])
        self.assertIn("rename the file", errors[0])

    def test_hidden_file(self):
        """The release builds and uploads the PDF of a recipe that starts with a dot."""
        self.create("01_A/.hidden.md")
        text = "---\nversion: 1.0\n---\nText\n"
        (self.root / "01_A/.hidden.md").write_text(text, encoding="utf-8")
        self.assertEqual(self.select(), ["01_A/.hidden.md"])
        self.release()
        self.assertTrue((self.root / "dist/.hidden.pdf").is_file())

    def test_drafts(self):
        """The release leaves out drafts and fails if there is no other recipe."""
        self.create("01_A/draft.md", "01_A/ready.md")
        for name, draft in (("draft", "true"), ("ready", "false")):
            text = f"---\nversion: 1.0\ndraft: {draft}\n---\nText of {name}\n"
            (self.root / f"01_A/{name}.md").write_text(text, encoding="utf-8")

        self.release()
        built = sorted(path.name for path in (self.root / "dist").iterdir())
        self.assertEqual(built, ["KochenMitKI_test.pdf", "ready.pdf"])
        combined = self.root / "dist/KochenMitKI_test.pdf"
        text = combined.read_text(encoding="utf-8")
        self.assertIn("Text of ready", text)
        self.assertNotIn("draft", text)

        (self.root / "01_A/ready.md").unlink()
        with self.assertRaises(subprocess.CalledProcessError):
            self.release()

    def test_servings_and_times(self):
        """The PDFs show the YAML values, but no empty values and zero times."""
        self.create("01_A/a.md")
        for title in ("# A", "A\n==="):
            (self.root / "01_A/a.md").write_text(
                "---\nversion: '1.0 # b' # comment\nservings: '2 # b' # comment\n"
                "prep_time: |\n  15\n  Minuten\ncook_time: '0 Minuten'\n"
                f"total_time: '' # comment\n---\n\n{title}\n\n## B\n",
                encoding="utf-8",
            )
            expected = (
                f"{title}\n\n**Portionen:** 2 \\# b · **Vorbereitung:** 15 Minuten\n"
            )
            self.assertIn(expected, prepare("body", self.root / "01_A/a.md"))
        self.release()
        single, combined = (
            (self.root / f"dist/{name}.pdf").read_text(encoding="utf-8")
            for name in ("a", "KochenMitKI_test")
        )
        self.assertIn("- a (v1.0 \\# b)\n", combined)
        for text in (single, combined):
            self.assertIn(expected, text)
        version = (self.root / "pdf_version.tex").read_text(encoding="utf-8")
        self.assertEqual(version, "\\newcommand{\\recipeversion}{1.0 \\# b}\n")

    def test_nested_title(self):
        """The check rejects every recipe whose title cannot be followed by values."""
        meta, info = {"servings": 2}, "\n\n**Portionen:** 2\n\n"
        nested = "the only level-1 heading must be identical to 'title' and"
        for body in (
            "> # A\n> Text\n",
            "> A\n> ===\n",
            "- # A\n\n  Text\n",
            "1. # A\n   Text\n",
            "> - # A\n",
            "- > # A\n",
            "## A\n",
            "Text\n",
        ):
            with self.subTest(body):
                errors = check_body("A", *parse_body(body), [])
                self.assertTrue(errors[0].startswith(nested), errors)
                with self.assertRaises(ValueError):
                    add_info(meta, body)
                self.assertEqual(add_info({}, body), body)
                self.assertEqual(add_info(meta, f"{body}\n# B\n"), f"{body}\n# B{info}")
        for body in ("# A\n", "A\n===\n", "Text\n\n# A\n", "> Text\n\n# A #\n"):
            with self.subTest(body):
                errors = check_body("A", *parse_body(body), [])
                self.assertFalse(errors[0].startswith(nested), errors)
                self.assertIn(info, add_info(meta, body))

    def test_zero_times(self):
        """Times of zero are recognized in all spellings, other times are not."""
        for value in (
            *("0", "0 Minuten", "00 Minuten", "0,0 Minuten", "0.0 Std.", "0:00"),
            *("00:00 h", "0h", "0 Min.", "0 Stunden", "0 Stunden 0 Minuten"),
            *("0 Stunden und 0 Minuten", "0 s"),
        ):
            self.assertTrue(is_zero(value), value)
        for value in (
            *("0,5 Stunden", "00:30", "0:05", "10 Minuten", "100", "1 Stunde"),
            *("0 Stunden 20 Minuten", "0–10 Minuten", "über Nacht", "Minuten", ""),
            *("0 Stunden und 20 Minuten", "0 Minuten, plus Ruhezeit", "und"),
        ):
            self.assertFalse(is_zero(value), value)

    def test_escaping(self):
        """Frontmatter values cannot contain Markdown or LaTeX syntax."""
        text = r"\input{x}#$%&_~^"
        self.assertEqual(
            escape_latex(text),
            r"\textbackslash{}input\{x\}\#\$\%\&\_"
            r"\textasciitilde{}\textasciicircum{}",
        )
        self.assertEqual(escape_markdown(text), r"\\input\{x\}\#\$\%\&\_\~\^")

    def test_index_links(self):
        """Special characters in link targets are URL-encoded, slashes are not."""
        self.create("01_A b/new\nline (1).md")
        recipe = self.root / "01_A b/new\nline (1).md"
        recipe.write_text("---\ntitle: Title\n---\n", encoding="utf-8")
        with patch.object(make_index, "ROOT", self.root):
            categories = make_index.find_categories()
            recipes = make_index.generate_recipe_list(categories)
            links = make_index.generate_category_list(categories)
        self.assertIn("- [Title](01_A%20b/new%0Aline%20%281%29.md)", recipes)
        self.assertEqual(links, "- [01 – A b](01_A%20b/)")

    def test_duplicate_filenames(self):
        """Filenames are unique across categories, as they name the PDFs."""
        self.create("01_A/a.md", "01_A/b.md", "02_B/a.md", "03_C/c.md")
        self.assertEqual(find_duplicates(find_recipes(self.root)), ["02_B/a.md"])


if __name__ == "__main__":
    unittest.main()
