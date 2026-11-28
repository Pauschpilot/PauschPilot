// Ecken eines Belegfotos verschieben (Seite „Ecken prüfen“). Die vier Punkte liegen in einer SVG-Ebene über dem
// Foto; ihre Lage geht relativ (0 bis 1) im versteckten Feld „ecken“ an den Server. Ohne Skript gilt der Vorschlag.
(function () {
  "use strict";
  const svg = document.getElementById("ecken-svg");
  const feld = document.getElementById("ecken");
  if (!svg || !feld) return;
  const breite = svg.viewBox.baseVal.width, hoehe = svg.viewBox.baseVal.height;
  const linie = document.getElementById("ecken-linie");
  const punkte = Array.prototype.slice.call(svg.querySelectorAll("circle.ecke"));
  let ecken;
  try { ecken = JSON.parse(feld.value); } catch (e) { return; }
  if (!Array.isArray(ecken) || ecken.length !== 4 || punkte.length !== 4) return;

  function rund(w) { return Math.round(Math.min(1, Math.max(0, w)) * 10000) / 10000; }
  function zeichne() {
    linie.setAttribute("points", ecken.map(function (p) { return (p[0] * breite) + "," + (p[1] * hoehe); }).join(" "));
    punkte.forEach(function (c, i) { c.setAttribute("cx", ecken[i][0] * breite); c.setAttribute("cy", ecken[i][1] * hoehe); });
    feld.value = JSON.stringify(ecken.map(function (p) { return [rund(p[0]), rund(p[1])]; }));
  }
  function lage(ev) {
    const r = svg.getBoundingClientRect();
    return [rund((ev.clientX - r.left) / r.width), rund((ev.clientY - r.top) / r.height)];
  }
  let aktiv = -1;
  punkte.forEach(function (c, i) {
    c.addEventListener("pointerdown", function (ev) {
      aktiv = i;
      c.setPointerCapture(ev.pointerId);
      c.classList.add("zieht");
      ev.preventDefault();
    });
    c.addEventListener("pointermove", function (ev) {
      if (aktiv !== i) return;
      ecken[i] = lage(ev);
      zeichne();
    });
    function los() { aktiv = -1; c.classList.remove("zieht"); }
    c.addEventListener("pointerup", los);
    c.addEventListener("pointercancel", los);
    // Tastatur: Pfeiltasten verschieben um 0,5 % (mit Umschalt um 2 %)
    c.addEventListener("keydown", function (ev) {
      const schritt = ev.shiftKey ? 0.02 : 0.005;
      const d = { ArrowLeft: [-schritt, 0], ArrowRight: [schritt, 0], ArrowUp: [0, -schritt], ArrowDown: [0, schritt] }[ev.key];
      if (!d) return;
      ecken[i] = [rund(ecken[i][0] + d[0]), rund(ecken[i][1] + d[1])];
      zeichne();
      ev.preventDefault();
    });
  });
  svg.classList.add("bereit");
  zeichne();
})();
