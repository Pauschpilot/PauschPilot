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
    const liste = window.RK.laender;
    let wahl = tag.land_gewaehlt || tag.land;
    // Eintrag aus der Tabelle eines anderen Jahres (umbenanntes Land, Stadt ohne eigenen Satz): den Eintrag zeigen,
    // mit dem gerechnet wird; steht auch der nicht in der Auswahl, bleibt der gewählte zusätzlich stehen
    if (!liste.includes(wahl) && liste.includes(tag.land)) wahl = tag.land;
    for (const l of (liste.includes(wahl) ? liste : [wahl].concat(liste))) {
      const o = el("option", {value: l}, l);
      if (l === wahl) o.selected = true;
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

  // Länderauswahl des Jahres, in dem die Reise beginnt: Das BMF benennt Länder um und führt Städte nicht jedes Jahr
  // eigens (2027: „Tschechien“ statt „Tschechische Republik“, kein eigener Satz mehr für Paris oder London). Ändert
  // sich mit dem Datum die Auswahl, wird sie ausgetauscht und das Land auf den Eintrag gestellt, der in diesem Jahr
  // gilt – beides kommt mit der Berechnung vom Server. Antwort: {liste: Auswahl ausgetauscht, land: Land geändert}.
  const UEBRIGEN = " – im Übrigen";
  let auswahlJahr = null;   // Jahr der Tabelle, aus der die Auswahl gerade stammt
  const letzteWahl = {};    // Jahr der Tabelle → dort zuletzt gewähltes Land (für den Weg zurück, z. B. Paris)
  let stadtHinweis = null;  // {land, text}: Das Land steht nach dem Wechsel des Jahres auf „im Übrigen“

  function landName(eintrag) { return eintrag.split(" – ")[0]; }

  function aktualisiereLaender(liste, land, jahr, gesendet) {
    const feld = document.getElementById("land");
    const bisher = window.RK.laender || [];
    const nichts = {liste: false, land: false};
    if (!feld || !Array.isArray(liste) || !liste.length) return nichts;
    if (liste.length === bisher.length && liste.every((l, i) => l === bisher[i])) { auswahlJahr = jahr; return nichts; }
    const vorher = feld.value;
    if (auswahlJahr !== null) letzteWahl[auswahlJahr] = vorher;
    auswahlJahr = jahr;
    window.RK.laender = liste;
    // Der Eintrag vom Server gilt für das Land, mit dem gerechnet wurde. Hat die Person inzwischen ein anderes
    // gewählt (langsame Verbindung), bleibt ihre Wahl stehen.
    const unberuehrt = vorher === gesendet;
    let wahl = (unberuehrt && liste.includes(land)) ? land : vorher;
    // Zurück in einem Jahr, in dem schon etwas gewählt war: Die Wahl von damals gilt wieder, wenn es dasselbe Land ist
    const frueher = letzteWahl[jahr];
    if (unberuehrt && frueher && frueher !== wahl && liste.includes(frueher) && landName(frueher) === landName(wahl)) wahl = frueher;
    feld.replaceChildren();
    for (const l of (liste.includes(wahl) ? liste : [wahl].concat(liste))) {
      feld.appendChild(el("option", {value: l}, l + (l === "Deutschland" ? " (Inland)" : "")));
    }
    feld.value = wahl;
    // Aus „Frankreich“ (ganzes Land) ist „Frankreich – im Übrigen“ geworden: Die Städte mit eigenem Satz nennen,
    // sonst geht bei einem Reiseziel, das das Ortsverzeichnis nicht kennt, der höhere Satz verloren
    stadtHinweis = null;
    if (wahl !== vorher && wahl.endsWith(UEBRIGEN) && !vorher.endsWith(UEBRIGEN)) {
      const name = wahl.slice(0, -UEBRIGEN.length);
      const staedte = liste.filter(l => l.startsWith(name + " – ") && l !== wahl).map(l => l.slice(name.length + 3));
      if (staedte.length) {
        stadtHinweis = {land: wahl, text: "Im Jahr " + (form.beginn_datum.value || "").slice(0, 4) + " haben in " + name
          + " einzelne Orte einen eigenen Satz: " + staedte.join("; ") + ". Das Land steht jetzt auf „" + wahl
          + "“ – warst du an einem dieser Orte, wähl ihn bitte unter „Land“."};
      }
    }
    return {liste: true, land: wahl !== vorher};
  }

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
      const wechsel = aktualisiereLaender(j.laender, j.land, j.auswahl_jahr, daten.get("land"));
      // „Land je Tag“: Einträge aus der bisherigen Auswahl auf den Eintrag stellen, mit dem der Tag gerechnet wurde
      let tageGeaendert = false;
      if (wechsel.liste && tageweise.checked) {
        for (const t of j.tage) {
          const a = angaben[t.datum];
          if (a && a.land && !window.RK.laender.includes(a.land) && window.RK.laender.includes(t.land)) {
            a.land = t.land;
            t.land_gewaehlt = t.land;
            tageGeaendert = true;
          }
        }
      }
      zeigeTage(j.tage);
      if (wechsel.land || tageGeaendert) {
        // Das Land steht jetzt auf dem Eintrag des neuen Jahres: noch einmal rechnen, damit Tage und Hinweise dazu
        // passen (die Beträge bleiben gleich), und nachsehen, ob der Eintrag zum Reiseziel passt (Paris hat 2026
        // einen eigenen Satz) – außer die Person hat genau dieses Paar schon selbst so gewählt
        berechne();
        if (wechsel.land && ortAn && zielFeld.value.trim()) pruefeOrt(!geklaert.has(paar(zielFeld.value, landFeld.value)));
      }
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
      // bleibt stehen, solange das Land auf dem Eintrag „im Übrigen“ steht, auf den der Jahreswechsel es gestellt hat
      if (stadtHinweis && form.land.value !== stadtHinweis.land) stadtHinweis = null;
      if (stadtHinweis) w.appendChild(el("li", {}, stadtHinweis.text));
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
  // Land passend zum Reiseziel (rk/orte.py): Für einen bekannten Ort im Ausland stellt PauschPilot das Land selbst
  // ein und sagt Bescheid (mit „Rückgängig“). Gibt es den Ort in mehreren Ländern, fragt der Hinweis nach. Passen Ort
  // und Land beim Speichern nicht zusammen, fragt ein Fenster. Mit „Land je Tag“ wird nichts automatisch geändert.
  const zielFeld = form.elements.namedItem("ziel");
  const landFeld = document.getElementById("land");
  const landHinweis = document.getElementById("land-hinweis");
  const landFenster = document.getElementById("land-fenster");
  const geklaert = new Set();  // Ort und Land, die die Person selbst so gewählt oder bestätigt hat
  let ortPruefung = null;  // letzte Antwort, mit Ort und Land, für die sie gilt
  let wartendesSpeichern = null;
  let landAutomatisch = false;
  let speichernPruefung = false;  // nach einem Speicherversuch ändert nichts mehr das Land von selbst (bis zur nächsten Eingabe)
  const ortAn = !!(zielFeld && landFeld && landHinweis && landFenster && window.RK.ortApi);

  function paar(ort, land) { return ort.trim().toLowerCase() + "|" + land; }

  function setzeLand(wert) {
    if (!Array.from(landFeld.options).some(o => o.value === wert)) return false;
    landAutomatisch = true;
    landFeld.value = wert;
    landFeld.dispatchEvent(new Event("change", {bubbles: true}));  // rechnet neu
    landAutomatisch = false;
    return true;
  }

  function zeigeLandHinweis(teile) {
    landHinweis.replaceChildren(...teile);
    landHinweis.hidden = !teile.length;
  }

  function hinweisKnopf(text, aktion) {
    const k = el("button", {type: "button", class: "knopf knopf-klein"}, text);
    k.addEventListener("click", aktion);
    return k;
  }

  // Land aus dem Hinweis übernehmen: passt dann zum Ort
  function uebernimmLand(ort, land) {
    if (setzeLand(land)) ortPruefung = {ort: ort, land: land, j: {status: "passt"}};
    zeigeLandHinweis([]);
  }

  async function frageOrt(ort, land) {
    const url = new URL(window.RK.ortApi, location.href);
    url.searchParams.set("ort", ort);
    url.searchParams.set("land", land);
    url.searchParams.set("jahr", (form.beginn_datum.value || "").slice(0, 4));  // Auswahl wie im Formular
    const id = form.elements.namedItem("id");
    if (id && id.value) url.searchParams.set("id", id.value);
    try {
      const antwort = await fetch(url, {headers: {"Accept": "application/json"}});
      return antwort.ok ? await antwort.json() : null;
    } catch (e) {
      return null;  // ohne Antwort eben kein Hinweis
    }
  }

  async function pruefeOrt(einstellen) {
    const ort = zielFeld.value.trim(), land = landFeld.value;
    if (!ort) { ortPruefung = null; zeigeLandHinweis([]); return null; }
    const j = await frageOrt(ort, land);
    if (zielFeld.value.trim() !== ort || landFeld.value !== land) return null;  // inzwischen geändert
    ortPruefung = j ? {ort: ort, land: land, j: j} : null;
    if (!j || j.status === "passt" || j.status === "unbekannt") { zeigeLandHinweis([]); return j; }
    if (j.status === "eindeutig" && einstellen && !speichernPruefung && !tageweise.checked && setzeLand(j.land)) {
      ortPruefung = {ort: ort, land: j.land, j: {status: "passt"}};
      zeigeLandHinweis([
        el("span", {}, "Passend zu „" + ort + "“ steht das Land jetzt auf „" + j.land + "“" + j.zusatz + "."),
        hinweisKnopf("Rückgängig", () => {
          geklaert.add(paar(ort, land));
          setzeLand(land);
          zeigeLandHinweis([]);
          landFeld.focus();
        }),
      ]);
    } else if (j.status === "eindeutig") {
      zeigeLandHinweis([
        el("span", {}, "Passend zu „" + ort + "“ wäre das Land „" + j.land + "“" + j.zusatz + "."),
        hinweisKnopf("Übernehmen", () => uebernimmLand(ort, j.land)),
      ]);
    } else {
      zeigeLandHinweis([el("span", {}, "„" + ort + "“ gibt es in mehreren Ländern. Welches ist richtig?")]
        .concat(j.auswahl.map(l => hinweisKnopf(l, () => uebernimmLand(ort, l)))));
    }
    return j;
  }

  function ortGeklaert() {
    const ort = zielFeld.value.trim(), land = landFeld.value;
    if (!ort || tageweise.checked || geklaert.has(paar(ort, land))) return true;
    if (!ortPruefung || ortPruefung.ort !== ort || ortPruefung.land !== land) return false;  // erst nachsehen
    return ortPruefung.j.status === "passt" || ortPruefung.j.status === "unbekannt";
  }

  function speichernFortsetzen(submitter) {
    if (form.requestSubmit) form.requestSubmit(submitter || undefined); else form.submit();
  }

  async function pruefeVorSpeichern(submitter) {
    const ort = zielFeld.value.trim(), land = landFeld.value;
    speichernPruefung = true;
    const j = (ortPruefung && ortPruefung.ort === ort && ortPruefung.land === land) ? ortPruefung.j : await pruefeOrt(false);
    if (!j || j.status === "passt" || j.status === "unbekannt") {
      geklaert.add(paar(ort, land));
      speichernFortsetzen(submitter);
      return;
    }
    document.getElementById("land-frage").textContent = j.status === "eindeutig"
      ? "Passend zu „" + ort + "“ wäre das Land „" + j.land + "“" + j.zusatz + ". Gewählt ist „" + land + "“."
      : "„" + ort + "“ liegt laut Ortsverzeichnis nicht in „" + land + "“, sondern zum Beispiel in: " + j.auswahl.join(", ") + ".";
    wartendesSpeichern = submitter || null;
    if (typeof landFenster.showModal === "function") landFenster.showModal();
    else landFenster.setAttribute("open", "");
  }

  if (ortAn) {
    zielFeld.addEventListener("input", () => { speichernPruefung = false; });
    zielFeld.addEventListener("change", () => { pruefeOrt(true); });
    landFeld.addEventListener("change", () => {
      if (landAutomatisch) return;
      geklaert.add(paar(zielFeld.value, landFeld.value));  // selbst gewählt
      zeigeLandHinweis([]);
    });
    landFenster.addEventListener("click", (ev) => {
      const wahl = ev.target.dataset ? ev.target.dataset.wahl : "";
      if (!wahl) return;
      if (typeof landFenster.close === "function") landFenster.close(); else landFenster.removeAttribute("open");
      if (wahl === "weiter") {
        geklaert.add(paar(zielFeld.value, landFeld.value));
        speichernFortsetzen(wartendesSpeichern);
      } else {
        landFeld.focus();
      }
    });
    // Läuft vor der Grenzfall-Rückfrage darunter: erst das Land, dann die Grenzfälle
    form.addEventListener("submit", (ev) => {
      if (ortGeklaert()) return;
      ev.preventDefault();
      ev.stopImmediatePropagation();
      pruefeVorSpeichern(ev.submitter);
    });
    if (zielFeld.value.trim()) pruefeOrt(false);  // gespeicherte Reise oder Vorlage: nur Hinweis, nichts ändern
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
