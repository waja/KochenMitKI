# Recipe structure

Copy [`REZEPT_TEMPLATE.md`](REZEPT_TEMPLATE.md) into a category directory and fill it in.
Category directories are named `<number>_<name>`, such as `05_Suppen`, where the number consists
only of the digits `0` to `9`. Recipes belong directly in them, files in subdirectories are
ignored. Filenames must be unique across all categories, because the release names the PDFs after
them.
The template is the schema: `make check-recipes` compares every recipe with it.

## Frontmatter

- Keep every key, even for simple dishes. Use the empty value where nothing applies
  (`[]`, `""`, `0`, `false`).
- Keep the value types of the template. `servings` may also be a text such as `"2–3"`.
- `vegetarian`, `vegan` and `gluten_free` are strictly `true` or `false`. If it depends on the
  product used, choose `false` and explain it in `notes`.
- `version` lives only here, not in the filename or the body.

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
