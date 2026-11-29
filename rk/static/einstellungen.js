// Systemeinstellungen: Standardkonten eintragen und Live-Vorschau der Farben.
// Die Daten (Konten, Adresse der Vorschau) stehen im JSON-Block #einstellungen-daten der Seite.
(function () {
  "use strict";
  const block = document.getElementById("einstellungen-daten");
  if (!block) return;
  let daten;
  try { daten = JSON.parse(block.textContent); } catch (e) { console.error("Einstellungen: Seitendaten unlesbar", e); return; }
  const konten = daten.konten || {};

  // Standardkonten eintragen: fehlt ein Feld, bleibt es einfach leer (statt das Skript abbrechen zu lassen)
  function eintragen(k, vorsilbe) {
    if (!k) { console.warn("Einstellungen: keine Standardkonten für diese Auswahl"); return; }
    for (const feld in k) {
      const ziel = document.querySelector("[name=" + vorsilbe + feld + "]");
      if (ziel) ziel.value = k[feld];
    }
  }
  const knopf = document.getElementById("standardkonten");
  if (knopf) knopf.addEventListener("click", function () {
    const skr = document.getElementById("skr").value;
    const gewaehlt = document.querySelector("input[name=abrechnungsart]:checked");
    eintragen(konten[skr + "-" + (gewaehlt ? gewaehlt.value : "unternehmer")], "");
  });
  const knopfAn = document.getElementById("standardkonten_an");
  if (knopfAn) knopfAn.addEventListener("click", function () {
    eintragen(konten[document.getElementById("skr").value + "-arbeitnehmer"], "an_");
  });

  // Farben: Live-Vorschau mit der Prüfung auf dem Server (speichert nichts)
  const felder = ["farbe_kopf", "farbe_akzent", "farbe_zweit"];
  const url = daten.vorschau;
  const wurzel = document.documentElement;
  const meta = document.querySelector("meta[name=theme-color]");
  const stoerung = document.getElementById("farben-stoerung");
  if (!url || !document.getElementById(felder[0])) return;  // Seite ohne Farbbereich
  let timer = null, laufend = 0;

  // Vorschau nicht erreichbar: sichtbar sagen statt still nichts zu tun (Speichern prüft die Farben trotzdem)
  function gestoert(grund) {
    console.warn("Farbvorschau nicht erreichbar:", grund);
    if (stoerung) stoerung.hidden = false;
  }

  function hex(t) {
    t = (t || "").trim().replace(/^#/, "");
    if (/^[0-9a-fA-F]{3}$/.test(t)) t = t.split("").map((c) => c + c).join("");
    return /^[0-9a-fA-F]{6}$/.test(t) ? "#" + t.toUpperCase() : null;
  }
  function textfeld(f) { return document.getElementById(f); }
  function waehler(f) { return document.querySelector("input[type=color][data-fuer=" + f + "]"); }

  function vorlagenMarkieren() {
    document.querySelectorAll(".vorlage").forEach((b) => {
      const gleich = felder.every((f) => hex(textfeld(f).value) === b.dataset[f]);
      b.setAttribute("aria-pressed", gleich ? "true" : "false");
    });
  }

  async function pruefe() {
    const nr = ++laufend;
    const form = new FormData();
    felder.forEach((f) => form.append(f, textfeld(f).value));
    let j;
    try {
      const antwort = await fetch(url, {method: "POST", body: form, headers: {"X-CSRF-Token": (window.PP || {}).csrf}});
      if (!antwort.ok) { if (nr === laufend) gestoert("HTTP " + antwort.status); return; }
      j = await antwort.json();
    } catch (e) { if (nr === laufend) gestoert(e); return; }
    if (nr !== laufend) return;
    if (stoerung) stoerung.hidden = true;
    for (const [name, wert] of Object.entries(j.variablen)) wurzel.style.setProperty(name, wert);
    if (meta) meta.content = j.variablen["--kopf"];
    felder.forEach((f) => {
      const box = document.getElementById("fehler-" + f);
      const fehler = j.fehler[f];
      box.hidden = !fehler;
      textfeld(f).classList.toggle("ungueltig", !!fehler);
      if (fehler) {
        box.querySelector(".text").textContent = fehler.text;
        const knopf = box.querySelector("button");
        knopf.dataset.vorschlag = fehler.vorschlag;
        knopf.textContent = "Vorschlag " + fehler.vorschlag + " übernehmen";
      }
    });
    vorlagenMarkieren();
  }
  function spaeter() { clearTimeout(timer); timer = setTimeout(pruefe, 120); }
  function setze(f, wert) { textfeld(f).value = wert; waehler(f).value = wert.toLowerCase(); }

  felder.forEach((f) => {
    waehler(f).addEventListener("input", () => { textfeld(f).value = waehler(f).value.toUpperCase(); spaeter(); });
    textfeld(f).addEventListener("input", () => { const h = hex(textfeld(f).value); if (h) waehler(f).value = h.toLowerCase(); spaeter(); });
    document.querySelector("#fehler-" + f + " button").addEventListener("click", (ev) => {
      setze(f, ev.currentTarget.dataset.vorschlag); pruefe();
    });
  });
  document.querySelectorAll(".vorlage").forEach((b) => b.addEventListener("click", () => {
    felder.forEach((f) => setze(f, b.dataset[f]));
    pruefe();
  }));
})();
