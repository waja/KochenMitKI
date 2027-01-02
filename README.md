# Kochbuch

Vegetarische Rezeptsammlung · Version 1.0

Eine persönliche Sammlung vegetarischer Rezepte. Diese Sammlung ist dem Umstand geschuldet,
dass ich (auch) ungern Lebensmittel wegwerfe. Ich nutze TooGoodToGo und hole mir oft eine
"Gammeltüte", also Obst und Gemüse, was noch gut ist. Der Inhalt ist vorher nicht bekannt.
Ich muss mich also keine Gedanken machen, was ich zum Kochen einkaufen soll.
Mit den dann schnell zu verwertenden Zutaten bewerfe ich ein LLM meiner Wahl und was ich sonst
noch im Vorrat habe. Mithilfe meiner Vorlieben bekomme ich dann genug Vorschläge, was ich kochen
könnte, welche ich auch selbst gut beeinflussen kann.
Diese Rezepte sind Ergebnisse dieses Hobbies.

Zum Kochen gibt es die Rezepte auch als [Webseite](https://waja.github.io/KochenMitKI/) mit Suche.
Neue Rezepte stehen vor dem nächsten Release schon im
[Entwicklungsstand](https://waja.github.io/KochenMitKI/development/).

## Kategorien

<!-- AUTO-GENERATED CATEGORIES: START -->

- [01 – Indisch](01_Indisch/)
- [02 – Levante / Orientalisch](02_Levante/)
- [03 – Asiatisch](03_Asiatisch/)
- [04 – Mediterran](04_Mediterran/)

<!-- AUTO-GENERATED CATEGORIES: END -->

## Releases

Every [release](https://github.com/waja/KochenMitKI/releases) contains the recipes as PDFs: each
recipe on its own and the whole collection in one file. The collection starts with the release tag,
the build date and the version of every included recipe. Recipes with `draft: true` are left out.

- **Publish a release:** Push a new tag that starts with `v`, for example `v1.0`. The workflow
  [`release.yml`](.github/workflows/release.yml) checks the recipes, builds the PDFs and attaches
  them to a new release. Do not create the release yourself, and do not move or reuse a tag: the
  workflow does not change an existing release or draft, and it stops if the tag has moved.
- **Only test the PDFs:** Start the workflow under "Actions" with "Run workflow". The PDFs are then
  available as the artifact `pdfs` of the workflow run. This does not create a release.

The version of a recipe is independent of the release tag. It changes only with the recipe.
