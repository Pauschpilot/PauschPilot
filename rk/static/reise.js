(function () {
  "use strict";
  const form = document.getElementById("reiseform");
  if (!form) return;
  // Daten der Seite (Adresse der Berechnung, Länder, Rolle) stehen im JSON-Block #reise-daten
  const datenblock = document.getElementById("reise-daten");
  window.RK = datenblock ? JSON.parse(datenblock.textContent) : {};
  const tbody = document.querySelector("#tagtabelle tbody");
  const feldTage = document.getElementById("tage_json");
  const tageweise = document.getElementById("laender_tageweise");
  const fruehstueck = document.getElementById("fruehstueck_inkl");
  const ohneUeb = document.getElementById("feld-ohne-uebernachtung");
  let angaben = {};
  try { angaben = JSON.parse(feldTage.value || "{}") || {}; } catch (e) { angaben = {}; }

  let timer = null;
  let laufend = 0;

  function speichereAngaben() { feldTage.value = JSON.stringify(angaben); }

  function kalendertage() {
    const b = form.beginn_datum.value, e = form.ende_datum.value;
    if (!b || !e) return 0;
    return Math.round((new Date(e) - new Date(b)) / 86400000) + 1;
  }

  const reisender = document.getElementById("reisender");

  // Übernachtungspauschalen gibt es nur bei Erstattung an Arbeitnehmer (Mitarbeiter, angestellter GF)
  function mitNacht() {
    if (reisender) return reisender.selectedOptions.length > 0 && reisender.selectedOptions[0].dataset.an === "1";
    return !!window.RK.an;
  }

  function aktualisiereSichtbarkeit() {
    // „Ohne Übernachtung“ bleibt sichtbar (kein Springen), ist aber erst ab zwei Kalendertagen wählbar
    const mehrereTage = kalendertage() >= 2;
    ohneUeb.querySelector("input").disabled = !mehrereTage;
    ohneUeb.classList.toggle("inaktiv", !mehrereTage);
    // Hinweis zu den Mahlzeiten: Arbeitnehmer werden gekürzt, Unternehmer nicht
    const an = mitNacht();
    document.querySelectorAll(".nur-arbeitnehmer").forEach(n => { n.hidden = !an; });
    document.querySelectorAll(".nur-unternehmer").forEach(n => { n.hidden = an; });
  }

  // Grenzfälle aus der letzten Berechnung: vor dem Speichern fragt ein Fenster nach
  const fenster = document.getElementById("grenzfall-fenster");
  let grenzfaelle = [];
  let rueckfrage = "";
  let bestaetigt = false;
  let wartendesAbsenden = null;

  function zeigeGrenzfallFenster(submitter) {
    const liste = document.getElementById("grenzfall-liste");
    liste.replaceChildren(...grenzfaelle.map(t => el("li", {}, t)));
    document.getElementById("grenzfall-rueckfrage").textContent = rueckfrage;
    wartendesAbsenden = submitter || null;
    if (typeof fenster.showModal === "function") fenster.showModal();
    else fenster.setAttribute("open", "");
  }

  if (fenster) {
    fenster.addEventListener("click", (ev) => {
      const wahl = ev.target.dataset ? ev.target.dataset.wahl : "";
      if (!wahl) return;
      if (typeof fenster.close === "function") fenster.close(); else fenster.removeAttribute("open");
      if (wahl === "weiter") {
        bestaetigt = true;
        if (form.requestSubmit) form.requestSubmit(wartendesAbsenden || undefined); else form.submit();
      }
    });
  }

  function el(tag, attrs, text) {
    const n = document.createElement(tag);
    for (const k in (attrs || {})) {
      if (k === "class") n.className = attrs[k]; else n.setAttribute(k, attrs[k]);
    }
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function landAuswahl(tag) {
    const s = el("select", {"aria-label": "Land am " + tag.datum_text});
    for (const l of window.RK.laender) {
      const o = el("option", {value: l}, l);
      if (l === (tag.land_gewaehlt || tag.land)) o.selected = true;
      s.appendChild(o);
    }
    s.addEventListener("change", () => {
      angaben[tag.datum] = Object.assign(angaben[tag.datum] || {}, {land: s.value});
      speichereAngaben(); berechne();
    });
    return s;
  }

  function haken(tag, k, name) {
    const c = el("input", {type: "checkbox", "aria-label": name + " am " + tag.datum_text});
    c.checked = !!tag[k];
    c.addEventListener("change", () => {
      angaben[tag.datum] = Object.assign(angaben[tag.datum] || {}, {[k]: c.checked});
      if (!c.checked && ZUZAHLUNG[k]) delete angaben[tag.datum][ZUZAHLUNG[k]];
      speichereAngaben(); berechne();
    });
    return c;
  }

  // Zuzahlung zu einer gestellten Mahlzeit (nur Arbeitnehmer): mindert die Kürzung dieser Mahlzeit
  const ZUZAHLUNG = {f: "zf", m: "zm", a: "za"};

  function zuzahlungFeld(tag, k, name) {
    const feld = ZUZAHLUNG[k];
    const wert = (angaben[tag.datum] || {})[feld] || "";
    const i = el("input", {type: "text", inputmode: "decimal", class: "zuzahlung", placeholder: "Zuz. €",
                           autocomplete: "off", maxlength: "9",
                           "aria-label": "Zuzahlung zum " + name + " am " + tag.datum_text + " in Euro",
                           title: "Selbst bezahlt? Betrag eintragen – er mindert die Kürzung für diese Mahlzeit"});
    i.value = wert;
    i.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); i.blur(); } });
    i.addEventListener("change", () => {
      const text = i.value.trim();
      angaben[tag.datum] = angaben[tag.datum] || {};
      if (text) angaben[tag.datum][feld] = text; else delete angaben[tag.datum][feld];
      speichereAngaben(); berechne();
    });
    return i;
  }

  function zeigeTage(tage) {
    const vorhanden = new Set(tage.map(t => t.datum));
    for (const d of Object.keys(angaben)) if (!vorhanden.has(d)) delete angaben[d];
    speichereAngaben();
    tbody.replaceChildren();
    for (const t of tage) {
      const tr = el("tr", {class: "art-" + t.art + (t.betrag_cent === 0 ? " ohne" : "")});
      tr.appendChild(el("td", {title: t.datum_text}, t.datum_kurz));
      tr.appendChild(el("td", {class: "sp-art"}, t.art_text));
      tr.appendChild(el("td", {class: "r"}, t.stunden));
      const tdLand = el("td", {class: "sp-land", title: t.land});
      tdLand.appendChild(tageweise.checked ? landAuswahl(t) : document.createTextNode(t.land));
      tr.appendChild(tdLand);
      for (const [k, n] of [["f", "Frühstück"], ["m", "Mittagessen"], ["a", "Abendessen"]]) {
        const td = el("td", {class: "m"});
        if (t[k] && mitNacht()) {
          const box = el("span", {class: "mahl-zelle"});
          box.appendChild(haken(t, k, n));
          box.appendChild(zuzahlungFeld(t, k, n));
          td.appendChild(box);
        } else {
          td.appendChild(haken(t, k, n));
        }
        tr.appendChild(td);
      }
      if (window.RK.nachtSpalte) {
        const td = el("td", {class: "m"});
        if (!mitNacht()) {
          td.appendChild(el("span", {class: "leise", title: "Übernachtungspauschalen gibt es nur bei Erstattung an Arbeitnehmer"}, "–"));
        } else if (t.nacht_moeglich) {
          // Haken und darunter der Betrag: grau = möglicher Satz, dunkel = wird erstattet (immer sichtbar, damit nichts springt)
          const titel = "Übernachtung ohne Hotelrechnung in der Nacht nach diesem Tag: " + t.nacht_satz + " (" + t.land + ")";
          const box = el("label", {class: "nacht-zelle", title: titel});
          box.appendChild(haken(t, "u", "Übernachtung ohne Hotelrechnung"));
          box.appendChild(el("span", {class: "nacht-betrag" + (t.u ? " aktiv" : "")}, t.nacht_satz));
          td.appendChild(box);
        } else {
          td.appendChild(el("span", {class: "leise", title: "Keine Übernachtung nach diesem Tag"}, "–"));
        }
        tr.appendChild(td);
      }
      tr.appendChild(el("td", {class: "r"}, t.brutto));
      tr.appendChild(el("td", {class: "r"}, t.kuerzung));
      const tdB = el("td", {class: "r"}); tdB.appendChild(el("strong", {}, t.betrag)); tr.appendChild(tdB);
      tbody.appendChild(tr);
      if (t.hinweise && t.hinweise.length) {
        const hr = el("tr", {class: "hinweiszeile"});
        hr.appendChild(el("td", {colspan: "11"}, t.hinweise.join(" ")));
        tbody.appendChild(hr);
      }
    }
  }

  function setze(id, wert) { const n = document.getElementById(id); if (n) n.textContent = wert; }

  function zeigeFehler(liste) {
    tbody.replaceChildren();
    const tr = el("tr"); tr.appendChild(el("td", {colspan: "11", class: "fehler-text"}, liste.join(" ")));
    tbody.appendChild(tr);
    for (const id of ["s-brutto", "s-kuerzung", "s-vma", "s-fahrt", "s-uebernachtung", "s-gesamt"]) setze(id, "–");
    setze("s-dauer", "");
  }

  async function berechneJetzt() {
    const nr = ++laufend;
    speichereAngaben();
    const daten = new FormData(form);
    try {
      const antwort = await fetch(window.RK.api, {method: "POST", body: daten});
      const j = await antwort.json();
      if (nr !== laufend) return;
      const w = document.getElementById("warnungen");
      w.replaceChildren();
      if (!j.ok) { grenzfaelle = []; zeigeFehler(j.fehler); return; }
      grenzfaelle = j.grenzfaelle || [];
      rueckfrage = j.rueckfrage || "";
      zeigeTage(j.tage);
      setze("s-brutto", j.summen.brutto);
      setze("s-kuerzung", j.summen.kuerzung === "0,00 €" ? "–" : "-" + j.summen.kuerzung);
      setze("s-vma", j.summen.vma);
      setze("s-fahrt", j.summen.fahrt);
      setze("s-uebernachtung", j.summen.uebernachtung);
      setze("s-gesamt", j.summen.gesamt);
      setze("s-dauer", j.dauer + " unterwegs, " + j.anzahl_tage + (j.anzahl_tage === 1 ? " Kalendertag" : " Kalendertage"));
      // Erst der Grund, warum ein Tag mit einer anderen Reise verrechnet wurde (mit Link), dann die Warnungen
      for (const v of (j.verrechnet || [])) {
        const li = el("li", {class: "verrechnet"});
        li.append(v.vor);
        v.mit.forEach((m, i) => {
          if (i) li.append(", ");
          // Neuer Tab, damit die Angaben in diesem Formular nicht verloren gehen
          li.appendChild(m.url ? el("a", {href: m.url, target: "_blank", rel: "noopener",
                                          title: m.nr + " in neuem Tab öffnen"}, m.nr)
                               : document.createTextNode(m.nr));
        });
        li.append(v.nach);
        w.appendChild(li);
      }
      for (const text of j.warnungen) w.appendChild(el("li", {}, text));
    } catch (e) {
      if (nr === laufend) zeigeFehler(["Die Berechnung ist gerade nicht erreichbar. Bitte Seite neu laden."]);
    }
  }

  function berechne() {
    clearTimeout(timer);
    timer = setTimeout(berechneJetzt, 200);
  }

  form.addEventListener("input", (ev) => {
    if (ev.target.closest("#tagtabelle")) return;
    aktualisiereSichtbarkeit(); berechne();
  });
  form.addEventListener("change", (ev) => {
    if (ev.target.closest("#tagtabelle")) return;
    if (ev.target === fruehstueck) {
      for (const d in angaben) delete angaben[d].f;
    }
    if (ev.target === tageweise && !tageweise.checked) {
      for (const d in angaben) delete angaben[d].land;
    }
    aktualisiereSichtbarkeit(); berechne();
  });
  if (reisender) {
    reisender.addEventListener("change", () => {
      if (!mitNacht()) for (const d in angaben) { delete angaben[d].u; delete angaben[d].zf; delete angaben[d].zm; delete angaben[d].za; }
      aktualisiereSichtbarkeit();
      // „Zurück zur Übersicht“ führt zu den Reisen der gewählten Person
      const zurueck = document.getElementById("zurueck");
      if (zurueck) {
        const url = new URL(zurueck.href, location.href);
        url.searchParams.set("wer", reisender.value === String(window.RK.ich) ? "ich" : reisender.value);
        zurueck.href = url.pathname + url.search;
      }
    });
  }
  form.addEventListener("submit", (ev) => {
    speichereAngaben();
    if (fenster && grenzfaelle.length && !bestaetigt) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      zeigeGrenzfallFenster(ev.submitter);
    }
  });

  // Ende automatisch mitziehen, wenn der Beginn nach dem Ende liegt
  form.beginn_datum.addEventListener("change", () => {
    if (form.ende_datum.value < form.beginn_datum.value) form.ende_datum.value = form.beginn_datum.value;
  });

  aktualisiereSichtbarkeit();
  berechneJetzt();
})();
