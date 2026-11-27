// Statistik: Tooltips der Diagramme.
(function () {
  "use strict";
  const tip = document.getElementById("tooltip");
  function zeige(el, x, y) {
    let zeilen = [];
    try { zeilen = JSON.parse(el.dataset.zeilen || "[]"); } catch (e) { zeilen = []; }
    tip.replaceChildren();
    const titel = document.createElement("div");
    titel.className = "tip-titel";
    titel.textContent = el.dataset.titel || "";
    tip.appendChild(titel);
    for (const [wert, name, farbe] of zeilen) {
      const z = document.createElement("div");
      z.className = "tip-zeile";
      if (farbe) { const k = document.createElement("i"); k.style.background = farbe; z.appendChild(k); }
      const w = document.createElement("strong"); w.textContent = wert; z.appendChild(w);
      if (name) { const n = document.createElement("span"); n.textContent = name; z.appendChild(n); }
      tip.appendChild(z);
    }
    tip.hidden = false;
    const r = tip.getBoundingClientRect();
    let left = x + 14, top = y + 14;
    if (left + r.width > window.innerWidth - 8) left = x - r.width - 14;
    if (top + r.height > window.innerHeight - 8) top = y - r.height - 14;
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = Math.max(8, top) + "px";
  }
  function verstecke() { tip.hidden = true; }
  document.querySelectorAll("[data-titel]").forEach(function (el) {
    el.addEventListener("pointermove", function (e) { zeige(el, e.clientX, e.clientY); });
    el.addEventListener("pointerleave", verstecke);
    el.addEventListener("focus", function () { const r = el.getBoundingClientRect(); zeige(el, r.left + r.width / 2, r.top); });
    el.addEventListener("blur", verstecke);
  });
})();
