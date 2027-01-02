"""Build the PDFs of a release with Pandoc and XeLaTeX and check their text.

The copies of the recipes for this test have a marker paragraph at the start of their
text and directly before and after the title. The text between the last two is exactly
the title with the values below it, regardless of the position on the page, the title
and the text of the recipe.
"""

# pylint: disable=too-many-lines
import base64
import errno
import hashlib
import http.server
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unicodedata
import unittest
from pathlib import Path

import yaml
from check_recipes import ROOT, check_local_files, find_recipes, parse, read_recipe
from markdown_it import MarkdownIt
from prepare_recipe import INFO, escape_markdown, is_zero, plain
from test_check_recipes import release_script

# Values with quotes, comments, line breaks and LaTeX or Markdown syntax.
SPECIAL = r"""---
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
ALL_TIMES = (
    TOTAL.replace("Nur Gesamtzeit", "Mit Zeiten")
    .replace('prep_time: ""', 'prep_time: "10 Minuten"')
    .replace("00 Minuten", "20 Minuten")
    # A table whose cells are wrapped.
    .replace(
        "\nText\n",
        f"\n| A | B |\n|---|---|\n|{15 * ' Karotte'} |{15 * ' Kilo'} |\n"
        # It continues on the next page.
        + "".join(f"| Zutat {number} | {number + 1} g |\n" for number in range(60)),
    )
)

# Recipes with the same title. The first one has no values, but text that looks like
# them, an introduction before the title and several pages.
SAME_TITLE = (
    """---
title: "Gleicher Name"
version: ""
servings: ""
prep_time: ""
cook_time: "0 Stunden und 0 Minuten"
total_time: ""
lang: "de"
---

Einleitung

# Gleicher Name

Gleicher Name Portionen: 3

## Zutaten
"""
    + 60 * """
Gleicher Name

Portionen: 3 Zutaten
"""
)
SAME_TITLE_VALUES = SAME_TITLE.replace('servings: ""', "servings: 4").replace(
    'version: ""', f'version: "1.0{"-lange-Version" * 8}"'
)

# A title with a link that is defined in the text of the recipe.
REFERENCE = TOTAL.replace("Nur Gesamtzeit", "[Suppe][rezept]").replace(
    "\nText\n", "\nText\n\n[rezept]: https://example.org\n"
)
# An image in one recipe that only another recipe defines, so neither has an image.
IMAGE = TOTAL.replace("\nText\n", "\nText ![Bild][datei]\n")
IMAGE_PATH = TOTAL.replace("\nText\n", "\nText\n\n[datei]: geheim.png\n")
# Text that looks like the markers of another recipe.
MARKERS = TOTAL.replace("\nText\n", "\nTITELANFANG0X Text TITELEN**DE**0X\n")
# Text before the title and in the table of contents that looks like the overview.
OVERVIEW = "Included recipe versions:"
INTRODUCTION = TOTAL.replace("\n# ", f"\n{OVERVIEW}\n\n# ").replace(
    "\nText\n", f"\nText\n\n## {OVERVIEW}\n\nText\n"
)

SPECIAL_INFO = r"Portionen: 2 # *große* \textbf{Teller} · Vorbereitung: 15 Minuten"
VERSION = r"1.0--b # \textbf{x} {} $%&_~^ \undefined"

# LaTeX and metadata that would read a file, also in ways that the check does not find.
SECRET = "GEHEIMNIS"
COMMANDS = r"""
\input{geheim.tex}

Text $\input{geheim.tex}$ und `\input{geheim.tex}`{=latex}

```{=latex}
\input{geheim.tex}
\^^69nput{geheim.tex}
\catcode`\!=0 !input{geheim.tex}
\makeatletter\@nameuse{input}{geheim.tex}\makeatother
```

\begin{center}
\csname input\endcsname{geheim.tex}
\openin1=geheim.tex \read1 to\x \x
\end{center}

\newcommand{\x}{\input{geheim.tex}} $\x$

---
header-includes: \AtBeginDocument{\input{geheim.tex}}
include-before: "`\\input{geheim.tex}`{=latex}"
title: Fremder Name
...

::: newpage
Neue Seite
:::

<div id="refs" entry-spacing="1}\item[] \input{geheim.tex}{">Abstand</div>

<div class="csl-bib-body" entry-spacing="1}\item[] \input{geheim.tex}{">Abstand</div>

<div id="ref-}\input{geheim.tex}{">Ziel</div>
"""

# Divs that links can refer to, even if the identifier looks like one of a bibliography.
TARGETS = """
[Link](#sauce) [Link](#ref-sauce) [Link](#ref-liste) [Link](#fehlt)

::: {#sauce}
Text
:::

::: {#ref-sauce}
Text
:::

::: {#ref-liste}
- Text
:::
"""
# The structure of the bibliographies that Pandoc creates.
BIBLIOGRAPHY = """
::: {#refs .references .csl-bib-body}
::: {#ref-buch .csl-entry}
Text
:::
:::

::: {#refs}
Text
:::
"""

# PDFs show the caption of a figure. The text of another image only appears if Pandoc
# cannot load the image, so it has marks. The cells and rows of tables have marks too.
IMAGE_MARK = "\ufffc"
ROW_MARK = "\u241e"
CELL_MARK = "\u241f"
MARK_FILTER = f"""
local function mark_image(image)
  local content = image.caption
  content:insert(1, pandoc.Str("{IMAGE_MARK}"))
  content:insert(pandoc.Str("{IMAGE_MARK}"))
  return content, false
end

-- Replace a table by its caption and one paragraph per row. The first row has two marks.
local function mark_table(element)
  local blocks = pandoc.List(element.caption.long)
  local mark = "{ROW_MARK}{ROW_MARK}"
  local function add(rows)
    for _, row in ipairs(rows) do
      local content = pandoc.List({{ pandoc.Str(mark) }})
      for _, cell in ipairs(row.cells) do
        content:extend(pandoc.utils.blocks_to_inlines(cell.contents))
        content:insert(pandoc.Str("{CELL_MARK}"))
      end
      blocks:insert(pandoc.Para(content))
      mark = "{ROW_MARK}"
    end
  end
  add(element.head.rows)
  for _, body in ipairs(element.bodies) do
    add(body.head)
    add(body.body)
  end
  add(element.foot.rows)
  return blocks
end

return {{
  {{ Table = mark_table }},
  {{
    traverse = "topdown",
    Figure = function(figure) return figure.caption.long, false end,
    Image = mark_image,
    LineBreak = function() return pandoc.Space() end,
  }},
}}
"""

# The variant of Markdown that the release uses.
FORMAT = "".join(re.findall(r"^from\+?=(\S+)", release_script(), re.MULTILINE))

# A PNG file with one pixel.
PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAA"
    "AElFTkSuQmCC"
)

DATA_IMAGE = TOTAL.replace(
    "\nText\n",
    f"\nVorher ![Bild](data:image/png;base64,{base64.b64encode(PIXEL).decode()}) nach\n",
)

# An SVG file with a visible text. The converter of Pandoc is rsvg-convert.
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="160"
  xmlns:xi="http://www.w3.org/2001/XInclude"><text y="20">SICHTBAR</text>{}</svg>"""
# Files that an SVG file could refer to, and all references that rsvg-convert supports.
SVG_FILES = {
    "geheim.txt": SECRET.encode(),
    "geheim.png": PIXEL,
    "geheim.svg": SVG.format(f'<text id="a" y="40">{SECRET}</text>').encode(),
    "geheim.css": b".geheim { display: inline }",
}
SVG_REFERENCES = (
    '<image href="{path}geheim.png" width="9" height="9"/>',
    '<image href="{path}geheim.svg" width="99" height="60"/>',
    '<use href="{path}geheim.svg#a"/>',
    (
        '<filter id="{id}"><feImage href="{path}geheim.png"/></filter>'
        '<rect width="9" height="9" filter="url(#{id})"/>'
    ),
    '<text y="40"><xi:include href="{path}geheim.txt" parse="text"/></text>',
    (
        '<style>@import url("{path}geheim.css");</style>'
        f'<text y="40" class="geheim" display="none">{SECRET}</text>'
    ),
)

# Pull requests must not skip the tests with the converter.
CONVERTER = os.environ.get("CI") or shutil.which("rsvg-convert")

BOTTOM = 45  # points at the bottom of a page that contain only the footer

# Attributes of an image that would be LaTeX code, except for the width.
ATTRIBUTES = (
    r'{width=1cm page="1]{x}FREMD" trim="1]{x}FREMD" latex-placement="h]FREMD"}'
)


def normalize(text):
    """Replace characters such as "²" or an italic "𝑎", as PDFs may differ in them."""
    return unicodedata.normalize("NFKC", text)


def mark(text, begin, markers):
    """Add marker paragraphs at the start of a recipe and before and after its title."""
    front, body = re.match(r"(---\n.*?\n---\n)(.*)", text, re.DOTALL).groups()
    tokens = MarkdownIt("commonmark").parse(body)
    start, end = next(token.map for token in tokens if token.tag == "h1")
    lines = body.split("\n")
    lines[end:end] = ["", markers[1], ""]
    lines[start:start] = ["", markers[0], ""]
    return f"{front}\n{begin}\n\n" + "\n".join(lines)


def pdf_pages(path, footer=False):
    """Return the text of each page of a PDF, either without or only its footer."""
    info = subprocess.run(
        ["pdfinfo", str(path)], check=True, capture_output=True, text=True
    )
    width, height = re.search(r"Page size: +([\d.]+) x ([\d.]+)", info.stdout).groups()
    split = int(float(height)) - BOTTOM
    area = ["-y", split, "-H", BOTTOM] if footer else ["-H", split]
    result = subprocess.run(
        # The raw order keeps wrapped text together, such as versions and table cells.
        [
            "pdftotext",
            "-raw",
            *map(str, area),
            "-W",
            str(int(float(width))),
            str(path),
            "-",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return [
        "\n".join(" ".join(line.split()) for line in page.split("\n") if line.strip())
        for page in normalize(result.stdout).split("\f")[:-1]
    ]


def count_images(path):
    """Return the number of images in a PDF."""
    process = subprocess.run(
        ["pdfimages", "-list", str(path)], check=True, capture_output=True
    )
    return process.stdout.count(b"\n") - 2


def visible(markdown, *options):
    """Return the text that Pandoc shows for Markdown, without empty lines."""
    result = subprocess.run(
        ["pandoc", f"--from={FORMAT}", "--to=plain", "--wrap=none", *options],
        input=markdown,
        check=True,
        capture_output=True,
        text=True,
    )
    lines = normalize(result.stdout).split("\n")
    return "\n".join(line for line in lines if line.strip())


def visible_in_pdf(markdown):
    """Return the visible text with marks for the text of images and for tables."""
    with tempfile.NamedTemporaryFile("w", suffix=".lua", encoding="utf-8") as file:
        file.write(MARK_FILTER)
        file.flush()
        return visible(markdown, f"--lua-filter={file.name}")


def frontmatter_values(text):
    """Return the decoded frontmatter values of a recipe."""
    match = re.match(r"---\n(.*?\n)---\n", text, re.DOTALL)
    return " ".join(map(plain, yaml.safe_load(match[1]).values())) if match else ""


def unused_markers(texts):
    """Return two words that appear in none of the texts, however they are formatted."""
    shown = [*map(visible, texts), *map(frontmatter_values, texts)]
    taken = re.sub(r"[\W_]", "", normalize("".join([*texts, *shown])))
    start, end = "TITELANFANG", "TITELENDE"
    while start in taken or end in taken:
        start, end = f"{start}X", f"{end}X"
    return start, end


def words(text):
    """Return a pattern for Markdown text, whose punctuation may differ in PDFs.

    Only the separators within numbers, such as "1,5" and "2–3", must be the same.
    """
    separators = ".,:/⁄–—-"
    other = rf"(?:_|[^\w{separators}])*"
    pattern = ""
    for char, gap, following in re.findall(r"([^\W_])([\W_]*)(?=(.?))", text):
        if char.isdecimal() and following.isdecimal():
            found = [re.escape(sign) for sign in gap if sign in separators]
            pattern += other.join([char, *found, ""])
        elif char.isdecimal():
            pattern += rf"{char}(?!\d|[.,]\d)[\W_]*"
        else:
            pattern += rf"{char}[\W_]*"
    # The number at the start can also be the end of a longer one.
    return rf"(?<!\d)(?<!\d[.,]){pattern}" if pattern[:1].isdecimal() else pattern


def missing_lines(shown, text):
    """Return the parts of the visible text that a PDF does not contain.

    These are lines outside of tables and the first missing row of each table.
    """
    lines = re.sub(rf"(?m)^{ROW_MARK}.*", "", shown)
    lines = re.split(rf"\n|{IMAGE_MARK}.*?{IMAGE_MARK}", lines)
    missing = [line for line in lines if not re.search(words(line), text)]
    position = 0
    for table in re.findall(
        rf"(?m)^{ROW_MARK * 2}.*(?:\n{ROW_MARK}(?!{ROW_MARK}).*)*", shown
    ):
        rows = [row for row in table.split("\n") if words(row)]
        if not rows:
            continue
        found, end = find_table([row_pattern(row) for row in rows], text, position)
        if found < len(rows):
            missing.append(rows[found])
        else:
            position = end
    return missing


def row_pattern(row):
    """Return a pattern for exactly the cells of a row, which may be wrapped anywhere."""
    pattern = ""
    for cell in row.strip(ROW_MARK).split(CELL_MARK):
        parts = re.split(rf"{IMAGE_MARK}(.*?){IMAGE_MARK}", cell)
        parts[1::2] = [f"(?:{words(part)})?" for part in parts[1::2]]
        parts[::2] = map(words, parts[::2])
        if any(parts):
            # The next cell or row is a new word.
            pattern += "".join(parts) + r"(?:(?<=[\W_])|\Z)"
    return pattern


def find_table(rows, text, position):
    """Return how many rows of a table directly follow each other, and their end.

    So every quantity belongs to the ingredient in the same row. The pages of the text
    end with a form feed. Only there, footnotes and the repeated header are allowed.
    """
    page_break = rf"(?:[^\f]*\f[\W_]*)?(?:{rows[0]})?"
    best = 0, position
    for start in re.compile(rf"(?<![^\W_]){rows[0]}").finditer(text, position):
        found, end = 1, start.end()
        for row in rows[1:]:
            match = re.compile(rf"[\W_]*{row}").match(text, end)
            match = match or re.compile(rf"{page_break}{row}").match(text, end)
            if not match:
                break
            found, end = found + 1, match.end()
        best = max(best, (found, end), key=lambda item: item[0])
        if found == len(rows):
            break
    return best


def literal(text):
    """Return a pattern for exactly this text, which may be wrapped anywhere."""
    parts = [
        r"(?:-?\n)?".join(re.escape(char) for char in word)
        for word in normalize(text).split()
    ]
    return r"\s".join(parts).replace('"', '["”]')


def footer_pattern(version, page):
    """Return a pattern for the footer of a single PDF."""
    return rf"{literal(f'Rezeptversion {version}')}\s{page}"


def title_pattern(title, info):
    """Return a pattern for the title of a recipe with the values below it."""
    return rf"[\W_]*{words(title)}[\W_]*{literal(info)}\s*"


def info_line(meta):
    """Return the nonempty and nonzero values of a recipe as shown in the PDFs."""
    values = {label: plain(meta[key]) for key, label in INFO.items()}
    return " · ".join(
        f"{label}: {value}"
        for label, value in values.items()
        if value and not is_zero(value)
    )


def unused(name, taken):
    """Return the name, extended until it is not taken."""
    while name in taken:
        name += "x"
    return name


class PatternTest(unittest.TestCase):
    """The patterns accept line breaks, but no other values."""

    def test_unused_markers(self):
        """Markers differ from existing text, even if only its formatting hides it."""
        self.assertEqual(unused_markers(["Text"]), ("TITELANFANG", "TITELENDE"))
        for text in ("TITELANFANG0X", "TITELEN**DE**", "TITELEND&#69;"):
            self.assertEqual(unused_markers([text]), ("TITELANFANGX", "TITELENDEX"))

    def test_unused_markers_yaml(self):
        """Markers differ from values that YAML decodes or that PDFs normalize."""
        for letter in ("\\x54", "\\uFF34", "\uff34"):
            with self.subTest(letter):
                text = f'---\nservings: "{letter}ITELENDE"\n---\n\n# Text\n'
                self.assertNotIn("TITELENDE", text)
                self.assertEqual(unused_markers([text]), ("TITELANFANGX", "TITELENDEX"))

    def test_list_numbers(self):
        """A file name or title does not become a list, even if it looks like one."""
        for text in (
            "1. Suppe",
            "10.",
            "a. Suppe",
            "IV. Suppe",
            "1) Suppe",
            "#. Suppe",
        ):
            with self.subTest(text):
                process = subprocess.run(
                    ["pandoc", f"--from={FORMAT}", "--to=html"],
                    input=f"- {escape_markdown(text)}",
                    check=True,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(process.stdout, f"<ul>\n<li>{text}</li>\n</ul>\n")

    def test_missing_lines(self):
        """Missing text is found, even if its heading remains or a row is wrapped."""
        steps = visible("### 1. Phase\n\n1. Karotte **kochen**\n2. Essen\n")
        self.assertEqual(
            missing_lines(steps, "1. Phase\n1. Karotte ko-\nchen 2. Essen"), []
        )
        self.assertEqual(
            missing_lines(steps, "1. Phase"), ["1.  Karotte kochen", "2.  Essen"]
        )
        self.assertEqual(missing_lines("5 kg\n10", "0,5 kg\n100"), ["5 kg", "10"])

    def test_table_rows(self):
        """Every quantity belongs to its ingredient, however the cells are wrapped."""
        table = (
            "| Zutat | Menge |\n|---|--:|\n| rote Karotte | 10 g |\n| Salz | 20 g |\n"
        )
        shown = visible_in_pdf(f"{table}\nTipp\n")
        for rows in (
            "rote Karotte 10 g\nSalz 20 g",
            "rote\nKarotte\n10 g\nSalz\n20\ng",
            "rote Karot-\nte   10\ng Salz 20 g",
            "rote Karotte 10 g\n\fZutat Menge\nSalz 20 g",
            "rote Karotte 10 g\n1 Fußnote\n\fZutat Menge\nSalz 20 g",
        ):
            with self.subTest(rows):
                text = f"Zutat Menge\n{rows}\nTipp"
                self.assertEqual(missing_lines(shown, text), [])
        for rows in (
            "rote Karotte 20 g\nSalz 10 g",
            "rote Karotte 100 g\nSalz 20 g",
            "rote Karotte 10 gross\nSalz 20 g",
            "rote Karotte\nSalz\n10 g\n20 g",
            "10 g\nrote Karotte 20 g\nSalz",
            "Salz 20 g",
            # The right quantity or row is only somewhere else.
            "rote Karotte 30 g\nSalz 20 g\nPfeffer 10 g",
            "rote Karotte 30 g\nSalz 20 g\nrote Karotte 10 g",
            "rote Karotte 30 g\nrote Karotte 10 g\nSalz 20 g",
            "rote Karotte 30 g\nSalz 20 g\n\frote Karotte 10 g",
        ):
            with self.subTest(rows):
                text = f"Zutat Menge\n{rows}\nTipp"
                self.assertEqual(len(missing_lines(shown, text)), 1)

    def test_tables(self):
        """Each of several tables must be there, also with the same rows or images."""
        table = "| Zutat | Menge |\n|---|---|\n| Salz ![Bild](a.png) | 10 g |\n"
        shown = visible_in_pdf(f"{table}\nText\n\n{table}")
        rows = "Zutat Menge\nSalz 10 g\n"
        self.assertEqual(missing_lines(shown, f"{rows}Text\n{rows}"), [])
        image = rows.replace("Salz", "Salz Bild")
        self.assertEqual(missing_lines(shown, f"{rows}Text\n{image}"), [])
        self.assertEqual(len(missing_lines(shown, f"{rows}Text\nZutat Menge")), 1)
        self.assertEqual(len(missing_lines(shown, f"{rows}Text")), 1)
        empty = visible_in_pdf("| | |\n|---|---|\n| | |\n")
        self.assertEqual(missing_lines(empty, "Text"), [])

    def test_missing_images(self):
        """The text of images can be missing, but not their caption or other text."""
        shown = visible_in_pdf("Vorher ![Bild](a.png) nach\n\n![Unterschrift](a.png)\n")
        self.assertEqual(missing_lines(shown, "Vorher nach\nUnterschrift"), [])
        self.assertEqual(missing_lines(shown, "Vorher Bild nach\nUnterschrift"), [])
        self.assertEqual(missing_lines(shown, "Vorher"), [" nach", "Unterschrift"])

    def test_footer(self):
        """The version is complete and separate from the page number."""
        for version, text in (
            ("1.0", "Rezeptversion 1.0 1"),
            ("1.0", "Rezeptversion 1.0\n1"),
            ("1.0-beta", "Rezeptversion 1.0-\nbeta 1"),
        ):
            self.assertRegex(text, rf"\A{footer_pattern(version, 1)}\Z")
        for version, text in (
            ("1.0", "Rezeptversion 1.01 1"),
            ("1.0", "Rezeptversion 1.01"),
            ("1.0", "Rezeptversion 1.0 11"),
            ("1.0", "Rezeptversion 1.0 1 1"),
            ("1.01", "Rezeptversion 1.0 1"),
            ("1.0 1", "Rezeptversion 1.01 1"),
        ):
            self.assertNotRegex(text, rf"\A{footer_pattern(version, 1)}\Z")

    def test_title(self):
        """Exactly the expected values follow the title, or none at all."""
        for info, text in (
            ("", "(Schnelle) Suppe"),
            ("Portionen: 2", "(Schnelle)\nSuppe\nPortionen: 2"),
            ("Gesamt: 0,5 Stunden", "(Schnelle) Suppe\nGesamt: 0,5 Stun-\nden"),
        ):
            pattern = title_pattern("(Schnelle) Suppe", info)
            self.assertRegex(text, rf"\A{pattern}\Z")
        for info, text in (
            ("", "Suppe\nPortionen: 2"),
            ("Portionen: 2", "Suppe"),
            ("Portionen: 2", "Suppe\nPortionen: 2,5"),
            ("Portionen: 2", "Suppe\nPortionen: 2 Teller"),
            ("Portionen: 2", "Suppe\nPortionen: 2 · Kochzeit: 0 Minuten"),
            ("Gesamt: 0,5 Stunden", "Suppe\nGesamt: 05 Stunden"),
        ):
            self.assertNotRegex(text, rf"\A{title_pattern('Suppe', info)}\Z")

    def test_title_numbers(self):
        """Separators within numbers are part of the title, but line breaks are not."""
        for title, text in (
            ("Suppe 1,5 Liter", "Suppe 1,5\nLiter"),
            ("Suppe 2–3 Portionen", "Suppe 2–\n3 Portionen"),
            ("Suppe 2 – 3", "Suppe 2 –\n3"),
            ("Suppe 15", "Suppe 15"),
            ("„Suppe“ 1, 2", '"Suppe" 1, 2'),
        ):
            self.assertRegex(text, rf"\A{title_pattern(title, '')}\Z")
        for title, text in (
            ("Suppe 1,5 Liter", "Suppe 15 Liter"),
            ("Suppe 1,5 Liter", "Suppe 1.5 Liter"),
            ("Suppe 15 Liter", "Suppe 1,5 Liter"),
            ("Suppe 2–3 Portionen", "Suppe 23 Portionen"),
        ):
            self.assertNotRegex(text, rf"\A{title_pattern(title, '')}\Z")


class ReleaseTest(unittest.TestCase):
    """The release contains all recipes and shows their frontmatter values."""

    @classmethod
    def setUpClass(cls):
        """Build all recipes and some with special values in a temporary directory."""
        with tempfile.TemporaryDirectory() as directory:
            cls.build(Path(directory).resolve())

    @classmethod
    def build(cls, root):
        """Run the release script in a directory and read the PDFs."""
        texts = {
            name: path.read_text(encoding="utf-8")
            for name, path in find_recipes(ROOT).items()
        }
        stems = {Path(name).stem for name in texts}
        category = unused("99_Test", {Path(name).parts[0] for name in texts})
        cls.special = unused("special", stems)
        cls.all_times = unused("all_times", stems)
        for stem, text in (
            (cls.special, SPECIAL),
            (cls.all_times, ALL_TIMES),
            ("total", TOTAL),
            ("without_times", NO_TIMES),
            ("same_title", SAME_TITLE),
            # File names are plain text, even if they look like Markdown.
            ("[Suppe](notizen)", SAME_TITLE_VALUES),
            (r"\input{x} *$y$* [Suppe][rezept]", REFERENCE),
            ("image", IMAGE),
            ("image_path", IMAGE_PATH),
            ("markers", MARKERS),
            ("data_image", DATA_IMAGE),
            ("draft", TOTAL.replace("---\n", "---\ndraft: true\n", 1)),
        ):
            texts[f"{category}/{unused(stem, stems)}.md"] = text
        # Only the introduction of the first recipe directly follows the overview.
        texts[f"000_Test/{unused('introduction', stems)}.md"] = INTRODUCTION
        start, end = unused_markers([*texts, *texts.values()])
        cls.markers = {
            Path(name).stem: (f"{start}{number}X", f"{end}{number}X")
            for number, name in enumerate(texts)
        }
        # Other text can precede the title, so the start of a recipe has its own marker.
        cls.begins = {
            Path(name).stem: f"{start}R{number}X" for number, name in enumerate(texts)
        }
        for name, text in texts.items():
            stem = Path(name).stem
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_text(
                mark(text, cls.begins[stem], cls.markers[stem]), encoding="utf-8"
            )
        cls.recipes = {
            path.stem: parse(path)
            for path in find_recipes(root).values()
            # The release leaves out drafts.
            if not read_recipe(path)[0].get("draft")
        }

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
        paths = {path.stem: path for path in (root / "dist").iterdir()}
        cls.pages = pdf_pages(paths.pop(combined))
        cls.combined = "\n".join(cls.pages)
        cls.collection = combined.replace("_", " – Collection ")
        cls.single_pages = {stem: pdf_pages(path) for stem, path in paths.items()}
        cls.texts = {stem: "\n".join(pages) for stem, pages in cls.single_pages.items()}
        cls.footers = {stem: pdf_pages(path, True) for stem, path in paths.items()}
        files = (root / "recipe_list.txt").read_text(encoding="utf-8").split("\0")
        cls.order = [Path(name).stem for name in files[:-1]]
        bodies = [read_recipe(root / name)[1] for name in files[:-1]]
        cls.expected = dict(zip(cls.order, map(visible_in_pdf, bodies)))

    def title(self, text, stem):
        """Return the title of a recipe and the values below it."""
        start, end = self.markers[stem]
        found = re.findall(f"{start}(.*?){end}", text, re.DOTALL)
        self.assertEqual(len(found), 1, f"{stem} must appear once")
        return found[0].strip()

    def test_files(self):
        """There is one PDF per recipe that is not a draft."""
        self.assertCountEqual(self.texts, self.recipes)
        self.assertCountEqual(self.order, self.recipes)

    def test_order(self):
        """The recipes in the collection have the same order as in the overview."""
        starts = [self.markers[stem][0] for stem in self.order]
        self.assertEqual(re.findall("|".join(starts), self.combined), starts)

    def test_new_pages(self):
        """Every recipe in the collection starts on a new page."""
        for stem in self.order:
            begin = self.begins[stem]
            with self.subTest(stem):
                found = [page for page in self.pages if begin in page]
                self.assertEqual(len(found), 1)
                self.assertTrue(found[0].startswith(begin), found[0])

    def test_sections(self):
        """Both PDFs contain all sections and the whole text of a recipe."""
        begins = "|".join(self.begins.values())
        for stem in self.order:
            sections = [name for name, _ in self.recipes[stem][2]]
            shown = self.expected[stem].split(self.markers[stem][1])[1]
            for pages in (self.single_pages[stem], self.pages):
                with self.subTest(stem, combined=pages is self.pages):
                    text = "\n\f".join(pages)
                    # The next recipe or the end of the PDF follows.
                    text = re.split(begins, text.split(self.markers[stem][1])[1])[0]
                    self.assertEqual(missing_lines(shown, text), [])
                    for name in sections:
                        match = re.search(rf"(?m)^[\W_]*{words(name)}$", text)
                        self.assertTrue(match, f"no section {name!r}")
                        text = text[match.end() :]

    def test_front_pages(self):
        """The collection has a title, and single PDFs a table of contents."""
        self.assertRegex(self.pages[0], rf"\A{literal(self.collection)}\s20\d\d-")
        # This also shows that Pandoc knows the language.
        self.assertIn("Inhaltsverzeichnis", self.texts[self.special])

    def test_values(self):
        """Both PDFs show exactly the nonempty and nonzero values below the title."""
        for stem in self.order:
            info = info_line(self.recipes[stem][0])
            title = self.title(self.expected[stem], stem)
            for text in (self.texts[stem], self.combined):
                with self.subTest(stem, combined=text is self.combined):
                    found = self.title(text, stem)
                    # The pattern itself would be an unreadable message.
                    match = re.fullmatch(title_pattern(title, info), found)
                    self.assertTrue(match, f"{title!r}, {info!r} expected: {found!r}")

    def test_footers(self):
        """Every page of a single PDF shows the version and the page number."""
        for stem, footers in self.footers.items():
            version = plain(self.recipes[stem][0]["version"]) or "unknown"
            for page, footer in enumerate(footers, 1):
                with self.subTest(stem, page=page):
                    match = re.fullmatch(footer_pattern(version, page), footer)
                    self.assertTrue(match, f"{version!r} expected: {footer!r}")

    def test_overview(self):
        """The collection lists all recipes with their literal file name and version."""
        entries = [
            f"{stem} (v{plain(self.recipes[stem][0]['version']) or 'unknown'})"
            for stem in self.order
        ]
        patterns = [rf"[\W_]*?{literal(entry)}" for entry in entries]
        # The table of contents and the first recipe may contain the same heading.
        text = self.combined.partition(self.markers[self.order[0]][0])[0]
        start = re.search(f"{OVERVIEW}(?={patterns[0]})", text)
        self.assertTrue(start, f"no overview that starts with {entries[0]!r}")
        text = text[start.end() :]
        for entry, pattern in zip(entries, patterns):
            match = re.match(pattern, text)
            self.assertTrue(match, f"{entry!r} expected: {text[:200]!r}")
            text = text[match.end() :]

    def test_special_values(self):
        """Values appear literally and below an underlined title."""
        self.assertIn(r"Test & \textbf{Name} $x$", self.texts[self.special])
        self.assertEqual(self.footers[self.special], [f"Rezeptversion {VERSION} 1"])
        self.assertIn(f"{self.special} (v{VERSION})", self.combined)
        for text in (self.texts[self.special], self.combined):
            self.assertEqual(self.title(text, self.special), f"Setext\n{SPECIAL_INFO}")

    def test_all_times(self):
        """All values appear, regardless of the fields that the tools know."""
        info = "Portionen: 2 · Vorbereitung: 10 Minuten · Kochzeit: 20 Minuten"
        for text in (self.texts[self.all_times], self.combined):
            title = " ".join(self.title(text, self.all_times).split())
            self.assertEqual(title, f"Mit Zeiten {info} · Gesamt: 0,5 Stunden")

    def test_omitted_times(self):
        """Neither PDF of the recipe with special values shows empty or zero times."""
        for text in (self.texts[self.special], self.combined):
            title = self.title(text, self.special)
            self.assertNotRegex(title, r"\b0 Minuten")
            self.assertNotIn("Kochzeit", title)
            self.assertNotIn("Gesamt", title)

    def test_references(self):
        """Recipes cannot define the images of other recipes."""
        for text in (IMAGE, IMAGE_PATH):
            self.assertEqual(check_local_files(text), [])
        self.assertIn("[Bild][datei]", self.combined)


class FileNameTest(unittest.TestCase):
    """The collection cannot replace the PDF of a recipe."""

    def test_collision(self):
        """A recipe named like the collection stops the release before any PDF."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "tools").symlink_to(ROOT / "tools")
            for name in ("01_Test/suppe.md", "02_Test/KochenMitKI_v1-0.md"):
                (root / name).parent.mkdir()
                (root / name).write_text(TOTAL, encoding="utf-8")
            pdf = root / "dist/KochenMitKI_v1-0.pdf"
            pdf.parent.mkdir()
            pdf.write_bytes(b"existing PDF")
            # A file in the artifact cannot contain these characters, a tag can.
            for tag in ("v1/0", 'v1"0', "v1<0", "v1>0", "v1|0"):
                with self.subTest(tag):
                    process = subprocess.run(
                        ["bash", "-c", release_script()],
                        cwd=root,
                        check=False,
                        capture_output=True,
                        text=True,
                        env={**os.environ, "GITHUB_REF_NAME": tag},
                    )
                    self.assertEqual(process.returncode, 1, process.stderr)
                    self.assertIn("02_Test/KochenMitKI_v1-0.md", process.stderr)
                    self.assertIn(f"the tag {tag} ", process.stderr)
                    self.assertEqual(list(pdf.parent.iterdir()), [pdf])
                    self.assertEqual(pdf.read_bytes(), b"existing PDF")


class RecipeLinkTest(unittest.TestCase):
    """Links to other recipes lead to their PDF or to their page in the collection."""

    def links(self, path):
        """Return the targets of the links in the text, by their text."""
        process = subprocess.run(
            ["pdftohtml", "-xml", "-i", "-stdout", str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
        links = re.findall(r'<a href="(.*?)">(VERWEIS\w+) *</a>', process.stdout)
        return {text: target for target, text in links}

    def test_links(self):
        """Links work in both PDFs, and those to other files become text."""
        names = (
            "01_Test/erstes.md",
            "02_Test/Nr #2 100%.md",
            "02_Test/zweites.md",
            "02_Test/entwurf.md",
        )
        text = (
            "\n[VERWEISa](../02_Test/zweites.md) "
            "[VERWEISc](%65rstes.md) [VERWEISb](../02_Test/zweites.md#zutaten)\n\n"
            "[VERWEISd](../02_Test/entwurf.md) [VERWEISe](../README.md) [VERWEISf](fehlt.md)\n\n"
            "[VERWEISg](https://example.org/zweites.md) [VERWEISh](#zutaten)\n\n"
            # A file with the name of a recipe, and a name that LaTeX would change
            "[VERWEISi](../notes/zweites.md) [VERWEISj](zweites.md) "
            "[VERWEISk](../02_Test/Nr%20%232%20100%25.md)\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "tools").symlink_to(ROOT / "tools")
            for name in names:
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_text(TOTAL, encoding="utf-8")
            (root / names[0]).write_text(
                TOTAL.replace("\nText\n", text), encoding="utf-8"
            )
            (root / names[3]).write_text(
                TOTAL.replace("---\n", "---\ndraft: true\n", 1), encoding="utf-8"
            )
            process = subprocess.run(
                ["bash", "-c", release_script()],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "GITHUB_REF_NAME": "test"},
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            # LaTeX warns about links without a target.
            self.assertNotRegex(process.stderr, r"Hyper\s+reference")
            single = self.links(root / "dist/erstes.pdf")
            collection = root / "dist/KochenMitKI_test.pdf"
            combined = self.links(collection)
            pages = len(pdf_pages(collection))
            shown = [
                subprocess.run(
                    ["pdftotext", str(path), "-"],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
                for path in (root / "dist/erstes.pdf", collection)
            ]
        # Links that become text keep their text.
        for output in shown:
            for letter in "defijk":
                self.assertIn(f"VERWEIS{letter}", output)
        web = {"VERWEISg": "https://example.org/zweites.md"}
        self.assertEqual(
            single,
            {
                "VERWEISa": "zweites.pdf",
                "VERWEISb": "zweites.pdf",
                "VERWEISc": "erstes.pdf",
                "VERWEISh": "erstes.html#1",
                **web,
            },
        )
        # Every recipe has one page, and they are the last pages.
        first, special, second = (
            f"KochenMitKI_test.html#{pages - offset}" for offset in (2, 1, 0)
        )
        self.assertEqual(
            combined,
            {
                "VERWEISa": second,
                "VERWEISb": second,
                "VERWEISc": first,
                "VERWEISh": first,
                "VERWEISk": special,
                **web,
            },
        )


class ImageHandler(http.server.BaseHTTPRequestHandler):
    """Serve an image, or redirect to that image or to a local file."""

    def do_GET(self):  # pylint: disable=invalid-name
        """Answer a request."""
        self.server.paths.add(self.path)
        redirect = self.server.redirects.get(self.path)
        self.send_response(302 if redirect else 200)
        if redirect:
            self.send_header("Location", redirect)
        self.send_header("Content-Type", "image/png")
        self.end_headers()
        self.wfile.write(b"" if redirect else PIXEL)

    def log_message(self, *_):
        """Do not log requests."""


class UntrustedRecipeTest(unittest.TestCase):
    """The PDFs cannot contain other files, even if the recipes were not checked."""

    def build(self, text):
        """Build the PDFs of a recipe, return the process, their text and images."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "tools").symlink_to(ROOT / "tools")
            (root / "01_Test").mkdir()
            (root / "01_Test/recipe.md").write_text(text, encoding="utf-8")
            (root / "geheim.tex").write_text(SECRET, encoding="utf-8")
            process = subprocess.run(
                ["bash", "-c", release_script()],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                env={
                    **os.environ,
                    "GITHUB_REF_NAME": "test",
                    "no_proxy": "127.0.0.1",
                },
            )
            paths = sorted((root / "dist").iterdir())
            images = [count_images(path) for path in paths]
            return process, ["\n".join(pdf_pages(path)) for path in paths], images

    def test_latex(self):
        """LaTeX and metadata in the text are text."""
        process, texts, _ = self.build(TOTAL.replace("\nText\n", COMMANDS))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(len(texts), 2)
        for text in texts:
            self.assertNotIn(SECRET, text)
            self.assertEqual(text.count("Fremder Name"), 1)
            self.assertIn("Neue Seite", text)
            # Each command is visible, except for line breaks and ligatures.
            self.assertGreaterEqual(text.count("geheim.tex"), 10)

    def test_link_targets(self):
        """Links to a div work in both PDFs, also with an identifier such as "ref-x"."""
        process, texts, _ = self.build(TOTAL.replace("\nText\n", TARGETS))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(len(texts), 2)
        # LaTeX warns about links without a target. The collection has a prefix.
        missing = re.findall(r"Hyper\s+reference\s+`(?:\S+__)?(.*?)'", process.stderr)
        self.assertEqual(missing, ["fehlt", "fehlt"], process.stderr)

    def test_bibliography(self):
        """A div cannot become a bibliography, and those have no targets for links."""
        for text, labels in ((TARGETS, 3), (BIBLIOGRAPHY, 0)):
            with self.subTest(text):
                process = subprocess.run(
                    [
                        "pandoc",
                        f"--from={FORMAT}",
                        "--to=latex",
                        f"--lua-filter={ROOT / 'tools/pdf_filter.lua'}",
                    ],
                    input=text,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(process.stdout.count(r"\label{"), labels)
                self.assertNotRegex(process.stdout, "CSLReferences|bibitem")

    def test_web_images(self):
        """Both PDFs contain images from the web, but no local file behind them."""
        with tempfile.NamedTemporaryFile(suffix=".png") as file:
            file.write(PIXEL)
            file.flush()
            with http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), ImageHandler
            ) as server:
                server.paths = set()
                target = Path(file.name).as_uri()
                server.redirects = {"/moved.png": "/image.png", "/redirect.png": target}
                threading.Thread(target=server.serve_forever, daemon=True).start()
                url = f"http://127.0.0.1:{server.server_port}"
                for name, attributes, expected in (
                    ("image", "", 2),
                    ("image", ATTRIBUTES, 2),
                    ("moved", "", 2),
                    ("redirect", "", 0),
                ):
                    with self.subTest(name, attributes=attributes):
                        # Without other text in the paragraph, the image is a figure.
                        text = f"\n![Bild]({url}/{name}.png){attributes}\n"
                        text = TOTAL.replace("\nText\n", text)
                        process, texts, images = self.build(text)
                        # A redirect to a file is a broken image and may stop the build.
                        self.assertIn(f"/{name}.png", server.paths)
                        self.assertEqual(sum(images), expected, process.stderr)
                        if expected:
                            self.assertEqual(process.returncode, 0, process.stderr)
                            self.assertEqual(len(images), 2)
                            self.assertNotIn("FREMD", "".join(texts))
                        elif process.returncode:
                            # Pandoc 3.1 and 3.7 do not follow the redirect, but use its
                            # empty answer as the image, which is named after its hash.
                            empty = hashlib.sha1(b"").hexdigest()
                            self.assertRegex(
                                process.stderr.replace("\n", ""),
                                rf"Unable to load picture.*/{empty}\.png",
                            )
                        else:
                            # Pandoc 3.9 omits the image and reports the target.
                            self.assertEqual(len(images), 2)
                            self.assertRegex(
                                process.stderr,
                                rf"(?s)Could not fetch resource {url}/{name}\.png.*{target}",
                            )
                server.shutdown()

    def build_svg(self, svg):
        """Build the PDFs of a recipe with an SVG image."""
        data = base64.b64encode(svg.encode()).decode()
        text = f"\n![Bild](data:image/svg+xml;base64,{data})\n"
        return self.build(TOTAL.replace("\nText\n", text))

    @unittest.skipUnless(CONVERTER, "rsvg-convert is not installed")
    def test_svg_images(self):
        """SVG images are visible with everything that they contain themselves."""
        image = base64.b64encode(PIXEL).decode()
        svg = '<!DOCTYPE svg [<!ENTITY text "INTERN">]>' + SVG.format(
            f'<image href="data:image/png;base64,{image}" width="9" height="9"/>'
            '<text y="40">&text;</text>'
        )
        process, texts, images = self.build_svg(svg)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(images, [1, 1])
        for text in texts:
            self.assertIn("SICHTBAR", text)
            self.assertIn("INTERN", text)

    @unittest.skipUnless(CONVERTER, "rsvg-convert is not installed")
    def test_svg_references(self):
        """SVG images are visible, but without the local files that they refer to."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name, content in SVG_FILES.items():
                (root / name).write_bytes(content)
            # The converter allows files next to the SVG file. This shows that each
            # reference works and that the PDF would reveal the file.
            for reference in SVG_REFERENCES:
                with self.subTest(reference):
                    svg = SVG.format(reference.format(path="", id="a"))
                    (root / "bild.svg").write_text(svg, encoding="utf-8")
                    subprocess.run(
                        ["rsvg-convert", "-f", "pdf", "-o", "bild.pdf", "bild.svg"],
                        cwd=root,
                        check=True,
                    )
                    text = "\n".join(pdf_pages(root / "bild.pdf"))
                    self.assertIn("SICHTBAR", text)
                    self.assertTrue(SECRET in text or count_images(root / "bild.pdf"))
            # Pandoc converts a copy in its own temporary directory.
            paths = (f"{root.as_uri()}/", f"{root}/", f"../{root.name}/")
            svg = SVG.format(
                "".join(
                    reference.format(path=path, id=f"a{number}")
                    for number, path in enumerate(paths)
                    for reference in SVG_REFERENCES
                )
            )
            process, texts, images = self.build_svg(svg)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(images, [0, 0])
        for text in texts:
            self.assertIn("SICHTBAR", text)
            self.assertNotIn(SECRET, text)

    @unittest.skipUnless(CONVERTER, "rsvg-convert is not installed")
    def test_svg_entities(self):
        """The converter does not load external entities and rejects their use."""
        with tempfile.NamedTemporaryFile(suffix=".txt") as file:
            file.write(SECRET.encode())
            file.flush()
            entity = f'<!ENTITY datei SYSTEM "{Path(file.name).as_uri()}">'
            svg = SVG.format('<text y="40">&datei;</text>')
            process, texts, _ = self.build_svg(f"<!DOCTYPE svg [{entity}]>{svg}")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("Entity 'datei' not defined", process.stderr)
        self.assertEqual(texts, [])

    @unittest.skipUnless(os.environ.get("CI"), "only pull requests have no network")
    def test_network(self):
        """Other hosts are unreachable, which does not stop the build."""
        address = "192.0.2.1"  # reserved for documentation
        with socket.socket() as client:
            client.settimeout(5)
            self.assertEqual(client.connect_ex((address, 80)), errno.ENETUNREACH)
        text = f"\n![Ersatztext](http://{address}/bild.png)\n"
        process, texts, images = self.build(TOTAL.replace("\nText\n", text))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(images, [0, 0])
        for text in texts:
            self.assertIn("Ersatztext", text)

    def test_local_images(self):
        """Neither PDF is built with a local image, however it is written."""
        for image in (
            "![Bild](geheim.png)",
            "![Bild](/tmp/geheim.png)",
            "![Bild](file:geheim.png)",
            "![Bild](//geheim.png)",
            "![Bild][a]\n\n[a]: geheim.png",
            "Text[^1]\n\n[^1]:\n    ![Bild](geheim.png)",
            "<div>![Bild](geheim.png)</div>",
        ):
            with self.subTest(image):
                process, texts, _ = self.build(
                    TOTAL.replace("\nText\n", f"\n{image}\n")
                )
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("local images are not supported", process.stderr)
                self.assertEqual(texts, [])


if __name__ == "__main__":
    unittest.main()
