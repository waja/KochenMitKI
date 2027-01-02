const search = document.getElementById("search");

// Ignore differences that nobody sees: soft hyphens and the encoding of accents
function normalize(text) {
  return text.replaceAll("\u00ad", "").normalize().toLowerCase();
}

function filterRecipes() {
  const words = normalize(search.value).split(/\s+/);
  let found = false;
  for (const category of document.querySelectorAll("main > section")) {
    let visible = false;
    for (const recipe of category.querySelectorAll("li")) {
      const text = normalize(`${recipe.textContent} ${recipe.dataset.search}`);
      recipe.hidden = !words.every((word) => text.includes(word));
      visible ||= !recipe.hidden;
    }
    category.hidden = !visible;
    found ||= visible;
  }
  document.getElementById("no-results").hidden = found;
}

search.addEventListener("input", filterRecipes);
// Browsers can restore the text after a reload.
filterRecipes();
