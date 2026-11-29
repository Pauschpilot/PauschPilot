// Hinweise (i) an den Eingabefeldern: Antippen oder Anklicken öffnet den Text, ein zweiter Klick,
// ein Klick daneben oder Escape schließt ihn. Mit der Maus reicht auch das Darüberfahren.
// Ob die Hinweise erscheinen, stellt jede Person im Profil ein.
// Der Text wird am Fenster ausgerichtet (position: fixed), damit ihn keine Tabelle und kein Rand abschneidet.
// Er steht über dem (i), damit das Feld darunter frei bleibt – man soll den Hinweis lesen und dabei ausfüllen
// können. Nur wenn oben kein Platz ist, kommt er unter das Feld (nicht dazwischen).
(function () {
  "use strict";
  const RAND = 8;
  const ABSTAND = 7;

  // Das Feld, das der Hinweis erklärt: Eingabe zur Beschriftung, bei einer Tabellenüberschrift die Tabelle
  function feldZu(tipp) {
    const label = tipp.closest("label");
    if (label) {
      const ziel = label.htmlFor ? document.getElementById(label.htmlFor) : label.querySelector("input, select, textarea");
      if (ziel) return ziel;
    }
    const th = tipp.closest("th");
    if (th) return th.closest("table");
    const box = tipp.closest(".feld, fieldset");
    return box ? box.querySelector("input:not([type=hidden]), select, textarea") : null;
  }

  function platziere(tipp) {
    const knopf = tipp.querySelector(".tipp-knopf");
    const text = tipp.querySelector(".tipp-text");
    if (!knopf || !text) return;
    const k = knopf.getBoundingClientRect();
    text.style.position = "fixed";
    const versteckt = getComputedStyle(text).display === "none";
    if (versteckt) text.style.display = "block";  // kurz einblenden, um die Größe zu messen
    const breite = text.offsetWidth;
    const hoehe = text.offsetHeight;
    if (versteckt) text.style.display = "";
    const links = Math.max(RAND, Math.min(k.left - 10, window.innerWidth - breite - RAND));
    let oben = k.top - hoehe - ABSTAND;
    let nachOben = true;
    if (oben < RAND) {
      // Oben ist kein Platz: unter das Feld, damit es sichtbar bleibt – passt das nicht ins Fenster, direkt unters (i)
      nachOben = false;
      const feld = feldZu(tipp);
      const unterFeld = feld ? Math.max(k.bottom, feld.getBoundingClientRect().bottom) + ABSTAND : k.bottom + ABSTAND;
      oben = unterFeld + hoehe <= window.innerHeight - RAND ? unterFeld : k.bottom + ABSTAND;
    }
    text.style.left = links + "px";
    text.style.top = oben + "px";
    text.classList.toggle("nach-oben", nachOben);
    text.classList.toggle("abgesetzt", !nachOben && oben > k.bottom + ABSTAND + 1);  // Pfeil zeigt dann ins Leere
    text.style.setProperty("--pfeil", Math.max(6, k.left + k.width / 2 - links - 6) + "px");
  }

  function setze(tipp, offen) {
    tipp.classList.toggle("offen", offen);
    const knopf = tipp.querySelector(".tipp-knopf");
    if (knopf) knopf.setAttribute("aria-expanded", offen ? "true" : "false");
    if (offen) platziere(tipp);
  }

  function schliesseAlle(ausser) {
    document.querySelectorAll(".tipp.offen").forEach(function (t) { if (t !== ausser) setze(t, false); });
  }

  document.addEventListener("click", function (ev) {
    const knopf = ev.target.closest ? ev.target.closest(".tipp-knopf") : null;
    if (knopf) {
      ev.preventDefault();  // nicht das Feld aktivieren, in dessen Beschriftung das (i) steht
      const tipp = knopf.parentElement;
      const offen = !tipp.classList.contains("offen");
      schliesseAlle(tipp);
      setze(tipp, offen);
      return;
    }
    if (!(ev.target.closest && ev.target.closest(".tipp-text"))) schliesseAlle(null);
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    const offen = document.querySelector(".tipp.offen");
    if (!offen) return;
    schliesseAlle(null);
    const knopf = offen.querySelector(".tipp-knopf");
    if (knopf) knopf.focus();
  });

  // Darüberfahren und Tastatur: vor dem Einblenden an die richtige Stelle setzen
  document.addEventListener("mouseover", function (ev) {
    const tipp = ev.target.closest ? ev.target.closest(".tipp") : null;
    if (tipp && !tipp.classList.contains("offen")) platziere(tipp);
  });
  document.addEventListener("focusin", function (ev) {
    if (ev.target.classList && ev.target.classList.contains("tipp-knopf")) platziere(ev.target.parentElement);
  });

  // Beim Scrollen oder Ändern der Fenstergröße mitwandern
  function nachfuehren() {
    document.querySelectorAll(".tipp.offen, .tipp:hover").forEach(platziere);
  }
  window.addEventListener("scroll", nachfuehren, true);
  window.addEventListener("resize", nachfuehren);
})();
