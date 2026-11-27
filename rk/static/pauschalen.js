// Pauschalentabelle: Suche nach Land oder Stadt.
document.getElementById("suche").addEventListener("input", function () {
  const q = this.value.trim().toLowerCase();
  for (const tr of document.querySelectorAll("#pauschaltabelle tbody tr:not(.neu)")) {
    const t = Array.from(tr.querySelectorAll("input[type=text]")).map(i => i.value.toLowerCase()).join(" ");
    tr.hidden = q && !t.includes(q);
  }
});
