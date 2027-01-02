# Recipe structure

Copy [`REZEPT_TEMPLATE.md`](REZEPT_TEMPLATE.md) into a category directory and fill it in.
Category directories are named `<number>_<name>`, such as `05_Suppen`, where the number consists
only of the digits `0` to `9`. Recipes belong directly in them, files in subdirectories are
ignored. Filenames must be unique across all categories, because the release names the PDFs after
them. For the same reason, they must not contain control characters, line breaks or any of `"`, `<`,
`>`, `:`, `|`, `*`, `?` and `\`, because workflow artifacts reject or change such names.
The template is the schema: `make check-recipes` compares every recipe with it.

## Frontmatter

- Keep every key, even for simple dishes. Use the empty value where nothing applies
  (`[]`, `""`, `0`, `false`).
- Keep the value types of the template. `servings` may also be a text such as `"2–3"`.
- `vegetarian`, `vegan` and `gluten_free` are strictly `true` or `false`. Use `true` only if it
  is certain for the ingredients used. If it depends on the product, choose `false` and explain it
  in `notes`.
- Cheese often contains animal rennet, so a recipe with such cheese is `vegetarian: false`. State
  this and the alternative with microbial rennet in `notes` and under `Tipps & Tricks`, because the
  PDFs do not show `notes`.
- The PDFs show `servings`, `prep_time`, `cook_time` and `total_time` below the title. Empty values
  and times of zero are left out. The PDF of a single recipe shows `version` in its footer.
- A time is zero if it consists only of zeros and German units from seconds to days, such as
  `"0 Minuten"`, `"0:00"` or `"0 Std. und 0 Min."`. Every other text is shown, so use `""` instead
  of values such as `"0 Wochen"` or `"0 Minuten (roh)"`.
- `draft: true` leaves a recipe out of the release PDFs. `index.md` still lists it.
- `last_modified` is the date of the last change to the ingredients, quantities, times or steps.
  Changes to the structure or added hints do not count.
- `version` lives only here, not in the filename or the body.

## Images and other files

Recipes must not embed images or other files from the repository, in Markdown, HTML or LaTeX. Paths
that work on GitHub do not work in the PDFs. `make check-recipes` rejects local images and the
common LaTeX commands that can load files, such as `\includegraphics`, `\input`, `\openin` and
`\csname`, even in code. Images from the web are allowed.

The PDFs show LaTeX and math in recipes as plain text and are not built with local images, even if
the check missed them. Images from the web are downloaded only for a release or a manual run of the
release workflow, so the PDF test of a pull request does not find wrong addresses. Use PNG or
JPEG files, as a release with an SVG file fails.

## Links to other recipes

Link to the file of the other recipe with a relative path, such as
`[Name](../02_Levante/Tahini_Joghurt_Creme.md)`. In the PDF of a recipe, the link opens the PDF of
the other recipe, which must be in the same directory. In the collection, it leads to the page of
the recipe. Links to drafts and to other files of the repository become plain text in the PDFs.
In the PDF of a recipe, this also applies to links to a file name with other characters than
ASCII letters, digits, `.`, `_` and `-`.

## Sections

The order is fixed. Leave out optional sections that a dish does not need, instead of keeping
them empty.

| Section        | Required | Content                                                        |
| -------------- | -------- | -------------------------------------------------------------- |
| Zutaten        | yes      | Table; for several components one `###` heading and table each |
| Vorbereitung   | no       | Checklist of everything that happens before cooking            |
| Zubereitung    | yes      | Numbered steps; for longer recipes `### 1. Phase` headings     |
| Beilagen       | no       | Matching side dishes                                           |
| Varianten      | no       | Substitutions and additions                                    |
| Tipps & Tricks | no       | Hints that help while cooking or storing                       |
| Bewertung      | no       | Rating form                                                    |
| Notizen        | no       | Free text                                                      |

To change the structure, edit the template. The check picks up new keys and sections from there.
