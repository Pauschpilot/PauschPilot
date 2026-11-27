// Hilfe-Seite: Suche filtert Abschnitte und Fragen.
(function () {
  const feld = document.getElementById("hilfe-suche");
  const abschnitte = Array.from(document.querySelectorAll(".hilfe-abschnitt"));
  const links = Array.from(document.querySelectorAll("#hilfe-inhalt a"));
  const treffer = document.getElementById("hilfe-treffer");
  const leer = document.getElementById("hilfe-leer");
  const norm = (t) => t.toLocaleLowerCase("de").normalize("NFC");
  function filtern() {
    const begriff = norm(feld.value.trim());
    let anzahl = 0;
    abschnitte.forEach(function (a) {
      let passt = !begriff || norm(a.textContent).includes(begriff);
      a.querySelectorAll("details.frage").forEach(function (d) {
        const p = !begriff || norm(d.textContent).includes(begriff);
        d.hidden = !p;
        d.open = Boolean(begriff) && p;
      });
      a.hidden = !passt;
      if (passt) anzahl += 1;
      const link = links.find((l) => l.getAttribute("href") === "#" + a.id);
      if (link) link.parentElement.hidden = !passt;
    });
    leer.hidden = !begriff || anzahl > 0;
    treffer.textContent = begriff ? (anzahl === 1 ? "1 Abschnitt gefunden" : anzahl + " Abschnitte gefunden") : "";
  }
  feld.addEventListener("input", filtern);
  feld.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { feld.value = ""; filtern(); }
  });
})();
