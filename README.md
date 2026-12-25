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

## Kategorien

<!-- AUTO-GENERATED CATEGORIES: START -->

- [01 – Indisch](01_Indisch/)
- [02 – Levante / Orientalisch](02_Levante/)
- [03 – Asiatisch](03_Asiatisch/)
- [04 – Mediterran](04_Mediterran/)

<!-- AUTO-GENERATED CATEGORIES: END -->

## Releases

Zu jedem [Release](https://github.com/waja/KochenMitKI/releases) gibt es die Rezepte als PDF:
jedes Rezept einzeln und die ganze Sammlung in einer Datei. Die Sammlung nennt am Anfang den Tag,
das Datum und die Version jedes enthaltenen Rezepts. Rezepte mit `draft: true` sind nicht enthalten.

- **Release veröffentlichen:** Einen Tag pushen, der mit `v` beginnt, zum Beispiel `v1.0`. Der
  Workflow [`release.yml`](.github/workflows/release.yml) prüft die Rezepte, baut die PDFs und hängt
  sie an ein neues Release an.
- **PDFs nur testen:** Den Workflow unter „Actions“ mit „Run workflow“ starten. Die PDFs liegen
  danach als Artefakt `pdfs` am Workflow-Lauf, ein Release entsteht dabei nicht.

Die Version eines Rezepts ist unabhängig vom Tag des Releases. Sie ändert sich nur mit dem Rezept.
