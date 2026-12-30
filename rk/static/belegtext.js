// Angaben aus der Rechnung übernehmen (Bewirtungsbeleg, ab 2.1).
// Der Browser erkennt den Text auf der aufbereiteten Fassung eines Rechnungsfotos selbst – mit Tesseract.js aus
// /static/ocr, ohne fremden Server. Das Ergebnis (Zeilen und Wörter mit ihrer Lage) geht an PauschPilot und wird bei
// der Anlage gespeichert (rk/belegtext.py); beim nächsten Öffnen ist es sofort da.
// Bedienung: Feld wählen, dann eine Zeile auf dem Bild antippen – der Text landet bereinigt im Feld. Mit Maus oder
// Stift lässt sich auch ein Rahmen um einzelne Wörter ziehen. Übernommen wird alles erst mit „Beleg speichern“.
// Geht auch vor dem Speichern: Für ein gewähltes, noch nicht gespeichertes Foto bereitet der Server eine Fassung auf
// (/bewirtung/foto-vorschau, speichert nichts); der erkannte Text geht im Feld „ocr_vorab“ mit „Beleg speichern“ an
// den Server und wird mit der neuen Anlage gespeichert.
"use strict";

// ---------------------------------------------------------------- Bereinigen (auch in tests/test_belegtext.py geprüft)
const Belegtext = (function () {
  const MONATE = {
    jan: 1, januar: 1, january: 1, janv: 1, gen: 1, ene: 1, feb: 2, februar: 2, february: 2, fev: 2, febr: 2,
    mar: 3, maerz: 3, marz: 3, march: 3, mars: 3, apr: 4, april: 4, avr: 4, abr: 4, mai: 5, may: 5, mag: 5, mayo: 5,
    jun: 6, juni: 6, june: 6, juin: 6, giu: 6, juli: 7, jul: 7, july: 7, juil: 7, lug: 7, aug: 8, august: 8, aout: 8,
    ago: 8, sep: 9, sept: 9, september: 9, set: 9, okt: 10, oktober: 10, oct: 10, october: 10, ott: 10,
    nov: 11, november: 11, dez: 12, dezember: 12, dec: 12, december: 12, dic: 12
  };

  function einzeilig(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  // Verwechslungen der Texterkennung in Zahlen: O → 0, l/I/| → 1 – nur in Wörtern, die schon Ziffern enthalten
  function ziffern(text) {
    return String(text || "").replace(/[0-9OoIl|.,:\-\/]+/g, function (wort) {
      return /\d/.test(wort) ? wort.replace(/[Oo]/g, "0").replace(/[Il|]/g, "1") : wort;
    });
  }

  // Text für Lokal, Anschrift: Leerraum vereinheitlichen, Striche und Sternchen am Rand weg
  function text(roh) {
    return einzeilig(roh).replace(/^[\s*#=~_|.,:;\-–—]+/, "").replace(/[\s*#=~_|,:;\-–—]+$/, "");
  }

  // Betrag: der letzte Geldbetrag der Zeile (Preise stehen rechts), deutsch geschrieben: „1234,50“. Sonst "".
  function betrag(roh) {
    const t = ziffern(einzeilig(roh))
      .replace(/(^|[^\d.,])\d{1,2}[.\/-]\d{1,2}[.\/-](?:\d{4}|\d{2})(?![\d.,])/g, "$1 ")  // Datum ist kein Betrag
      .replace(/(^|[^\d.,:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])/g, "$1 ")                 // Uhrzeit auch nicht
      .replace(/(\d)\s+([.,])\s*(\d)/g, "$1$2$3").replace(/(\d)([.,])\s+(\d{2})(?!\d)/g, "$1$2$3")
      .replace(/(^|[\s€$£:])([.,]\d{2})(?![\d%])/g, "$10$2");                            // „.50“ → „0.50“
    const treffer = t.match(/\d{1,3}(?:[.,' ]\d{3})+(?:[.,]\d{1,2})?(?!\d)|\d+(?:[.,]\d{1,2})?(?!\d)/g);
    if (!treffer) return "";
    // Ein Betrag mit Cent hat Vorrang vor Zahlen wie Tisch, MwSt-Satz oder Belegnummer daneben
    const mitCent = treffer.filter(function (x) { return /[.,]\d{1,2}$/.test(x) && !/^\d{1,3}(?:[.,]\d{3})+$/.test(x); });
    let z = (mitCent.length ? mitCent[mitCent.length - 1] : treffer[treffer.length - 1]).replace(/[' ]/g, "");
    const komma = /[.,]\d{1,2}$/.test(z) && !/^\d{1,3}(?:[.,]\d{3})+$/.test(z);
    let ganz = z, rest = "";
    if (komma) {
      ganz = z.slice(0, z.search(/[.,]\d{1,2}$/));
      rest = z.slice(ganz.length + 1);
    }
    ganz = ganz.replace(/[.,]/g, "").replace(/^0+(?=\d)/, "");
    if (!ganz) ganz = "0";
    if (rest.length === 1) rest += "0";
    return rest ? ganz + "," + rest : ganz + ",00";
  }

  function _iso(j, m, t) {
    if (j < 100) j += 2000;
    const d = new Date(Date.UTC(j, m - 1, t));
    if (j < 2000 || j > 2099 || d.getUTCFullYear() !== j || d.getUTCMonth() !== m - 1 || d.getUTCDate() !== t) return "";
    return j + "-" + String(m).padStart(2, "0") + "-" + String(t).padStart(2, "0");
  }

  // Datum für das Datumsfeld („2026-12-13“): 13.12.2026, 13.12.26, 2026-12-13, 13/12/2026, 12/13/2026 (wenn eindeutig),
  // 13. Dezember 2026, 13 Dec 2026, Dec 13, 2026. Sonst "".
  function datum(roh) {
    const t = ziffern(einzeilig(roh));
    let m = t.match(/(\d{4})[-.\/](\d{1,2})[-.\/](\d{1,2})(?!\d)/);
    if (m) return _iso(+m[1], +m[2], +m[3]);
    m = t.match(/(?:^|\D)(\d{1,2})\s?[.\/-]\s?(\d{1,2})\s?[.\/-]\s?(\d{4}|\d{2})(?!\d)/);
    if (m) {
      const a = +m[1], b = +m[2], j = +m[3];
      if (b > 12 && a <= 12) return _iso(j, a, b);  // amerikanisch: Monat/Tag/Jahr
      return _iso(j, b, a);
    }
    // Monatsnamen im Originaltext suchen („Okt“ soll nicht zu „0kt“ werden)
    const klein = einzeilig(roh).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    m = klein.match(/(\d{1,2})\.?\s*([a-z]{3,9})\.?\s*(\d{4})/);
    if (m && MONATE[m[2]]) return _iso(+m[3], MONATE[m[2]], +m[1]);
    m = klein.match(/([a-z]{3,9})\.?\s*(\d{1,2}),?\s*(\d{4})/);
    if (m && MONATE[m[1]]) return _iso(+m[3], MONATE[m[1]], +m[2]);
    return "";
  }

  // Rechnungsnummer: Beschriftung wie „Beleg-Nr.:“ weg, dann das erste Stück mit Ziffern
  function nummer(roh) {
    let t = einzeilig(roh);
    // Beschriftung nur, wenn danach ein Trennzeichen oder eine Ziffer kommt („Nordsee“ bleibt „Nordsee“)
    const beschriftung = /^(?:rechnungs?|rg|beleg|bon|kassenbon|quittung|invoice|receipt|bill|facture|ricevuta|fattura|factura|ticket|transaktion|trans|tse)?[\s.-]*(?:nummer|nr|no|num|n°|nº|#)?(?=[\s.:#°º-]|\d|$)[\s.:#°º-]*/i;
    for (let i = 0; i < 3; i++) {
      const neu = t.replace(beschriftung, "");
      if (neu === t) break;
      t = neu;
    }
    t = text(t);
    const teile = t.split(" ");
    const mitZiffer = teile.find(function (w) { return /\d/.test(w); });
    return (mitZiffer && teile.length > 1 ? mitZiffer : t).replace(/[.,:;]+$/, "");
  }

  function fuer(art, roh) {
    if (art === "betrag") return betrag(roh);
    if (art === "datum") return datum(roh);
    if (art === "nummer") return nummer(roh);
    return text(roh);
  }

  return { text: text, betrag: betrag, datum: datum, nummer: nummer, fuer: fuer };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Belegtext;

// ---------------------------------------------------------------- Fenster „Angaben aus der Rechnung übernehmen“
(function () {
  if (typeof document === "undefined") return;
  const fenster = document.getElementById("ocr-fenster");
  if (!fenster || typeof fenster.showModal !== "function") return;
  const knoepfe = document.querySelectorAll("[data-ocr-anlage]");
  const auswahl = document.querySelector("[data-ocr-auswahl]");
  const vorabFeld = document.querySelector("[data-ocr-vorab]");

  const basis = fenster.dataset.ocr;
  const bild = fenster.querySelector("[data-ocr-img]");
  const rahmen = fenster.querySelector("[data-ocr-rahmen]");
  const warten = fenster.querySelector("[data-ocr-warten]");
  const wartenText = fenster.querySelector("[data-ocr-warten-text]");
  const wartenBalken = fenster.querySelector("[data-ocr-warten-balken]");
  const flaeche = fenster.querySelector("[data-ocr-flaeche]");
  const ebene = fenster.querySelector("[data-ocr-ebene]");
  const statusText = fenster.querySelector("[data-ocr-status]");
  const balken = fenster.querySelector("[data-ocr-balken]");
  const liste = fenster.querySelector("[data-ocr-liste]");
  const neuKnopf = fenster.querySelector("[data-ocr-neu]");
  const eckenStart = fenster.querySelector("[data-ocr-ecken-start]");
  function knoepfeFrei(frei) { neuKnopf.disabled = !frei; eckenStart.disabled = !frei || !(anlage && anlage.ecken); }
  const reihen = Array.prototype.slice.call(fenster.querySelectorAll("[data-ocr-feld]"));
  const wahlen = Array.prototype.slice.call(fenster.querySelectorAll("[data-ocr-wahl]"));
  const csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

  let formular = null, anlage = null, zeilen = [], aktiv = "", vorher = {}, ergaenzt = {}, marken = {}, laeuft = 0;

  function formFeld(name) { return formular ? formular.elements.namedItem(name) : null; }
  function reihe(name) { return reihen.find(function (r) { return r.dataset.ocrFeld === name; }); }
  function eingabe(name) { const r = reihe(name); return r ? r.querySelector("input") : null; }

  function melde(text, fortschritt) {
    statusText.textContent = text;
    wartenText.textContent = text;
    [balken, wartenBalken].forEach(function (b) {
      if (typeof fortschritt === "number") { b.hidden = false; b.value = fortschritt; } else { b.hidden = true; }
    });
  }
  // Eieruhr über dem Foto, solange es lädt oder der Text erkannt wird. Ist danach gar kein Foto da (Fehler),
  // bleibt nur der Hinweis stehen – sonst wäre dort eine leere Fläche.
  function warte(an) {
    flaeche.setAttribute("aria-busy", an ? "true" : "false");
    const ohneFoto = rahmen.classList.contains("ohne-bild");
    warten.hidden = !an && !ohneFoto;
    warten.classList.toggle("ruhe", !an);
  }
  let bildFehlt = false;  // Foto ließ sich nicht laden: die Zeilen gibt es dann nur als Liste
  bild.addEventListener("load", function () {
    bildFehlt = false;
    rahmen.classList.remove("ohne-bild");
    if (warten.classList.contains("ruhe")) warten.hidden = true;
  });
  bild.addEventListener("error", function () {
    if (!bild.getAttribute("src")) return;
    bildFehlt = true;
    rahmen.classList.add("ohne-bild");  // kein kaputtes Bildsymbol
    if (flaeche.getAttribute("aria-busy") !== "true") { fertigMeldung(); warte(false); }
  });

  // ------------------------------------------------ Zielfeld wählen
  function waehle(name) {
    aktiv = name;
    wahlen.forEach(function (k) {
      const an = k.dataset.ocrWahl === name;
      k.classList.toggle("aktiv", an);
      k.setAttribute("aria-pressed", an ? "true" : "false");
    });
    reihen.forEach(function (r) { r.classList.toggle("aktiv", r.dataset.ocrFeld === name); });
  }

  function naechstesLeeres(nach) {
    const namen = reihen.map(function (r) { return r.dataset.ocrFeld; });
    const ab = namen.indexOf(nach) + 1;
    return namen.slice(ab).concat(namen.slice(0, ab)).find(function (n) {
      return n !== nach && !(formFeld(n) && formFeld(n).value.trim());
    });
  }

  // ------------------------------------------------ Wert ins Formular schreiben
  function setze(name, wert) {
    const feld = formFeld(name), spiegel = eingabe(name);
    if (!feld) return;
    const max = feld.maxLength > 0 ? feld.maxLength : 200;
    feld.value = String(wert).slice(0, max);
    if (spiegel) spiegel.value = feld.value;
    feld.dispatchEvent(new Event("input", { bubbles: true }));
    feld.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Ausgewählte Wörter (Liste von [Zeile, Wort]) dem aktiven Feld zuordnen
  function uebernehmen(auswahl) {
    if (!aktiv || !auswahl.length) return;
    const r = reihe(aktiv), art = r.dataset.ocrArt;
    const nachZeile = {};
    auswahl.forEach(function (p) { (nachZeile[p[0]] = nachZeile[p[0]] || []).push(p[1]); });
    const teile = Object.keys(nachZeile).map(Number).sort(function (a, b) { return a - b; }).map(function (zi) {
      return nachZeile[zi].sort(function (a, b) { return a - b; }).map(function (wi) { return zeilen[zi].woerter[wi].t; }).join(" ");
    });
    const roh = teile.join(art === "anschrift" ? ", " : " ");
    let wert = Belegtext.fuer(art, roh);
    if (!wert) {
      melde(art === "betrag" ? "In der Auswahl steht kein Betrag. Wähl die Zeile mit dem Betrag." :
            art === "datum" ? "In der Auswahl steht kein Datum. Wähl die Zeile mit dem Datum." : "In der Auswahl steht kein Text.");
      return;
    }
    // Die Anschrift wächst mit jeder weiteren Zeile; beim ersten Mal ersetzt sie, was vorher dastand
    if (art === "anschrift" && ergaenzt[aktiv] && formFeld(aktiv).value.trim()) {
      wert = formFeld(aktiv).value.trim() + ", " + wert;
      marken[aktiv] = (marken[aktiv] || []).concat(auswahl);
    } else {
      marken[aktiv] = auswahl.slice();
    }
    ergaenzt[aktiv] = true;
    setze(aktiv, wert);
    zeichneMarken();
    melde("„" + wert + "“ steht jetzt im Feld " + r.dataset.ocrName + ".");
    if (art !== "anschrift") {
      const weiter = naechstesLeeres(aktiv);
      if (weiter) waehle(weiter);
    }
  }

  // ------------------------------------------------ Zeichnen
  function prozent(w) { return (w * 100).toFixed(3) + "%"; }

  function zeichne() {
    ebene.textContent = "";
    liste.textContent = "";
    zeilen.forEach(function (z, zi) {
      const rahmen = document.createElement("div");
      rahmen.className = "ocr-zeile";
      rahmen.style.left = prozent(z.b[0]); rahmen.style.top = prozent(z.b[1]);
      rahmen.style.width = prozent(z.b[2] - z.b[0]); rahmen.style.height = prozent(z.b[3] - z.b[1]);
      ebene.appendChild(rahmen);
      z.woerter.forEach(function (w, wi) {
        const k = document.createElement("div");
        k.className = "ocr-wort";
        k.dataset.z = zi; k.dataset.w = wi;
        k.style.left = prozent(w.b[0]); k.style.top = prozent(w.b[1]);
        k.style.width = prozent(w.b[2] - w.b[0]); k.style.height = prozent(w.b[3] - w.b[1]);
        ebene.appendChild(k);
      });
      const li = document.createElement("li");
      const knopf = document.createElement("button");
      knopf.type = "button";
      knopf.className = "ocr-listenzeile";
      knopf.textContent = z.text;
      knopf.addEventListener("click", function () { uebernehmen(z.woerter.map(function (_, wi) { return [zi, wi]; })); });
      li.appendChild(knopf);
      liste.appendChild(li);
    });
    zeichneMarken();
  }

  function zeichneMarken() {
    const feldVon = {};
    Object.keys(marken).forEach(function (name) {
      (marken[name] || []).forEach(function (p) { feldVon[p[0] + ":" + p[1]] = name; });
    });
    ebene.querySelectorAll(".ocr-wort").forEach(function (k) {
      const name = feldVon[k.dataset.z + ":" + k.dataset.w];
      if (name) k.dataset.feld = name; else delete k.dataset.feld;
    });
  }

  // ------------------------------------------------ Antippen und Rahmen ziehen
  function lage(ev) {
    const r = ebene.getBoundingClientRect();
    return [(ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height];
  }

  function zeileBei(p) {
    let beste = -1, flaeche = Infinity;
    const rand = 0.006;
    zeilen.forEach(function (z, zi) {
      if (p[0] >= z.b[0] - rand && p[0] <= z.b[2] + rand && p[1] >= z.b[1] - rand && p[1] <= z.b[3] + rand) {
        const f = (z.b[2] - z.b[0]) * (z.b[3] - z.b[1]);
        if (f < flaeche) { flaeche = f; beste = zi; }
      }
    });
    return beste;
  }

  let start = null, zug = null, gezogen = false;
  ebene.addEventListener("pointerdown", function (ev) {
    gezogen = false;
    if (ev.pointerType === "touch" || ev.button !== 0 || !zeilen.length) return;  // am Handy: nur antippen (Scrollen bleibt)
    start = lage(ev);
    ebene.setPointerCapture(ev.pointerId);
  });
  ebene.addEventListener("pointermove", function (ev) {
    if (!start) return;
    const p = lage(ev);
    if (!gezogen && Math.abs(p[0] - start[0]) + Math.abs(p[1] - start[1]) < 0.01) return;
    gezogen = true;
    if (!zug) { zug = document.createElement("div"); zug.className = "ocr-zug"; ebene.appendChild(zug); }
    zug.style.left = prozent(Math.min(p[0], start[0])); zug.style.top = prozent(Math.min(p[1], start[1]));
    zug.style.width = prozent(Math.abs(p[0] - start[0])); zug.style.height = prozent(Math.abs(p[1] - start[1]));
  });
  function zugEnde(ev) {
    if (!start) return;
    const p = lage(ev), s = start;
    start = null;
    if (zug) { zug.remove(); zug = null; }
    if (!gezogen) return;  // einfacher Klick → „click“ unten
    const x0 = Math.min(p[0], s[0]), x1 = Math.max(p[0], s[0]), y0 = Math.min(p[1], s[1]), y1 = Math.max(p[1], s[1]);
    const auswahl = [];
    zeilen.forEach(function (z, zi) {
      z.woerter.forEach(function (w, wi) {
        const mx = (w.b[0] + w.b[2]) / 2, my = (w.b[1] + w.b[3]) / 2;
        if (mx >= x0 && mx <= x1 && my >= y0 && my <= y1) auswahl.push([zi, wi]);
      });
    });
    uebernehmen(auswahl);
  }
  ebene.addEventListener("pointerup", zugEnde);
  ebene.addEventListener("pointercancel", function () { start = null; if (zug) { zug.remove(); zug = null; } });
  ebene.addEventListener("click", function (ev) {
    if (gezogen) { gezogen = false; return; }
    const zi = zeileBei(lage(ev));
    if (zi >= 0) uebernehmen(zeilen[zi].woerter.map(function (_, wi) { return [zi, wi]; }));
  });

  // ------------------------------------------------ Texterkennung
  function skript(src) {
    return new Promise(function (fertig, fehler) {
      if (window.Tesseract) { fertig(); return; }
      const s = document.createElement("script");
      s.src = src;
      s.onload = fertig;
      s.onerror = function () { fehler(new Error("Die Texterkennung ließ sich nicht laden.")); };
      document.head.appendChild(s);
    });
  }

  // Eigenes Bild je Lauf: Öffnet jemand inzwischen ein anderes Foto, erkennt dieser Lauf trotzdem sein eigenes
  function bildLaden(adresse) {
    return new Promise(function (fertig, fehler) {
      const b = new Image();
      b.onload = function () { fertig(b); };
      b.onerror = function () { fehler(new Error("Das Foto ließ sich nicht laden.")); };
      b.src = adresse;
    });
  }

  const SCHRITTE = {
    "loading tesseract core": "Lade die Texterkennung",
    "initializing tesseract": "Starte die Texterkennung",
    "loading language traineddata": "Lade die Sprachdaten",
    "initializing api": "Starte die Texterkennung",
    "recognizing text": "Erkenne den Text"
  };

  // Ohne Fortschritt aufgeben (z. B. zu wenig Speicher auf einem alten Handy). Beim Laden meldet Tesseract.js erst nach
  // jeder vollständigen Datei (bis 4 MB) – bei langsamer Verbindung dauert das; beim Erkennen kommen laufend Meldungen.
  const STILLSTAND_LADEN = 300000, STILLSTAND_ERKENNEN = 90000;

  function vier(w) { return Math.round(w * 10000) / 10000; }

  function erkennen(lauf, ziel) {
    melde("Lade die Texterkennung … (beim ersten Mal einige MB)", 0);
    let worker = null, foto = null, zuletzt = Date.now(), grenze = STILLSTAND_LADEN, wache = null;
    let aufgegeben = false, beendet = false;
    function beenden() {
      if (worker && !beendet) {
        beendet = true;
        Promise.resolve().then(function () { return worker.terminate(); }).catch(function () { /* schon beendet */ });
      }
    }
    function abgebrochen() { return new Error("Die Texterkennung wurde abgebrochen."); }
    const stillstand = new Promise(function (_, fehler) {
      wache = setInterval(function () {
        if (Date.now() - zuletzt > grenze) {
          aufgegeben = true;
          fehler(new Error("Die Texterkennung antwortet nicht. Lade die Seite neu und versuch es noch einmal."));
        }
      }, 2000);
    });
    const ablauf = skript(basis + "tesseract.min.js?v=" + encodeURIComponent(fenster.dataset.version || ""))
      .then(function () { return bildLaden(ziel.bild); })
      .then(function (b) {
        foto = b;
        zuletzt = Date.now();
        return window.Tesseract.createWorker(["deu", "eng"], 1, {
          workerPath: basis + "worker.min.js", corePath: basis + "kern", langPath: basis + "sprachen",
          workerBlobURL: false, cachePath: "pauschpilot-ocr-" + (fenster.dataset.daten || "1"),
          errorHandler: function () { /* Fehler kommen über die Promise an (sonst „Uncaught Error“ in der Konsole) */ },
          logger: function (m) {
            zuletzt = Date.now();
            if (m && m.status === "recognizing text") grenze = STILLSTAND_ERKENNEN;
            if (lauf !== laeuft || !m || !SCHRITTE[m.status]) return;
            melde(SCHRITTE[m.status] + " … " + Math.round((m.progress || 0) * 100) + " %", m.progress || 0);
          }
        });
      })
      .then(function (w) {
        worker = w;
        if (aufgegeben) { beenden(); throw abgebrochen(); }  // erst nach dem Aufgeben fertig: nicht mehr rechnen
        return worker.setParameters({ tessedit_pageseg_mode: "6" });
      })
      .then(function () {
        if (aufgegeben) { beenden(); throw abgebrochen(); }
        return worker.recognize(ziel.daten || ziel.bild, {}, { blocks: true, text: false });
      })
      .then(function (ergebnis) {
        const breite = foto.naturalWidth, hoehe = foto.naturalHeight, roh = [];
        ((ergebnis.data && ergebnis.data.blocks) || []).forEach(function (b) {
          (b.paragraphs || []).forEach(function (p) {
            (p.lines || []).forEach(function (l) {
              const woerter = (l.words || []).filter(function (w) {
                return w.text && /[\p{L}\p{N}]/u.test(w.text);  // Striche, Punkte, Sternchen sind meist Rauschen
              }).slice(0, 60).map(function (w) {
                return { t: w.text.trim(), c: Math.round(w.confidence || 0),
                  b: [vier(w.bbox.x0 / breite), vier(w.bbox.y0 / hoehe), vier(w.bbox.x1 / breite), vier(w.bbox.y1 / hoehe)] };
              });
              if (woerter.length) roh.push({ woerter: woerter });
            });
          });
        });
        return roh.slice(0, 300);
      });
    return Promise.race([ablauf, stillstand]).finally(function () {
      clearInterval(wache);
      aufgegeben = true;
      // Den Worker in jedem Fall beenden – auch wenn er erst nach dem Aufgeben fertig wird
      beenden();
      ablauf.then(beenden, beenden);
    });
  }

  function speichern(ziel, roh) {
    if (ziel.vorab) {  // noch nicht gespeichertes Foto: Text merken, er geht mit „Beleg speichern“ an den Server
      const z = alsZeilen(roh);
      vorabTexte.set(ziel.vorab, { stand: ziel.stand, pruefsumme: ziel.pruefsumme, zeilen: z });
      vorabSchreiben();
      return Promise.resolve(z);
    }
    return fetch(ziel.text, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ stand: ziel.stand, zeilen: roh })
    }).then(function (antwort) {
      return antwort.json().catch(function () { return {}; }).then(function (d) {
        if (!antwort.ok || !d.ok) throw new Error((d.fehler && d.fehler[0]) || "Der erkannte Text ließ sich nicht speichern.");
        return d.zeilen;
      });
    });
  }

  // Lokale Fassung, falls das Speichern scheitert: gleiches Format wie vom Server
  function alsZeilen(roh) {
    return roh.map(function (z) {
      const b = [Math.min.apply(null, z.woerter.map(function (w) { return w.b[0]; })),
        Math.min.apply(null, z.woerter.map(function (w) { return w.b[1]; })),
        Math.max.apply(null, z.woerter.map(function (w) { return w.b[2]; })),
        Math.max.apply(null, z.woerter.map(function (w) { return w.b[3]; }))];
      return { text: z.woerter.map(function (w) { return w.t; }).join(" "), b: b, woerter: z.woerter };
    });
  }

  function fertigMeldung() {
    if (bildFehlt) {
      melde("Das Foto ließ sich nicht laden. " + (zeilen.length ? "Die erkannten Zeilen stehen unter „Erkannte Zeilen als Liste“." :
            "Trag die Angaben bitte von Hand ein."));
    } else if (!zeilen.length) {
      melde("Auf dem Foto wurde kein Text erkannt. Prüf mit „Ränder korrigieren“, ob der Beleg richtig ausgeschnitten und " +
            "gerade ist – oder trag die Angaben von Hand ein.");
    } else if (anlage && anlage.unsicher) {
      melde(zeilen.length + (zeilen.length === 1 ? " Zeile" : " Zeilen") + " erkannt. Die Ränder wurden nicht sicher " +
            "erkannt – passt etwas nicht, hilft „Ränder korrigieren“.");
    } else if (zeilen.length < 4) {
      melde("Nur " + zeilen.length + (zeilen.length === 1 ? " Zeile" : " Zeilen") + " erkannt. Ist der Beleg schief " +
            "oder abgeschnitten? Dann hilft „Ränder korrigieren“.");
    } else {
      melde(zeilen.length + " Zeilen erkannt. Wähl ein Feld und tipp auf die passende Zeile.");
    }
  }

  function neuErkennen() {
    const lauf = ++laeuft, ziel = anlage;
    zeilen = []; marken = {}; zeichne();
    knoepfeFrei(false);
    warte(true);
    erkennen(lauf, ziel).then(function (roh) {
      // Auch wenn das Fenster inzwischen zu ist: speichern, dann ist der Text beim nächsten Öffnen sofort da
      if (lauf === laeuft) melde("Speichere den erkannten Text …");
      return speichern(ziel, roh).then(function (z) {
        if (lauf === laeuft) zeilen = z || [];
      }, function (err) {
        if (lauf === laeuft) zeilen = alsZeilen(roh);
        return Promise.reject(err);
      });
    }).then(function () {
      if (lauf !== laeuft) return;
      zeichne(); fertigMeldung();
    }, function (err) {
      if (lauf !== laeuft) return;
      zeichne();
      melde((zeilen.length ? "" : "Die Texterkennung hat nicht geklappt. ") + (err && err.message ? err.message + " " : "") +
            (zeilen.length ? "Die Zeilen lassen sich trotzdem übernehmen." : "Trag die Angaben bitte von Hand ein."));
    }).finally(function () { if (lauf === laeuft) { knoepfeFrei(true); warte(false); } });
  }

  function laden() {
    const lauf = ++laeuft;
    melde("Lade den erkannten Text …");
    fetch(anlage.text, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (a) { return a.ok ? a.json() : {}; })
      .catch(function () { return {}; })
      .then(function (d) {
        if (lauf !== laeuft) return;
        if (d && Array.isArray(d.zeilen) && d.stand === anlage.stand) {
          zeilen = d.zeilen; zeichne(); fertigMeldung();
          knoepfeFrei(true); warte(false);
        } else {
          neuErkennen();
        }
      });
  }

  // ------------------------------------------------ Noch nicht gespeicherte Fotos
  const vorabTexte = new WeakMap();   // Datei → {stand, pruefsumme, zeilen}
  const korrekturen = new WeakMap();  // Datei → {ecken, drehung, stand, pruefsumme}: Ränder von Hand korrigiert
  const VORAB_MAX = 400000;           // Bytes im Feld „ocr_vorab“ (Server: höchstens 500 KB je Feld)
  const vorschauen = new Map();       // Datei → Promise({blob, url, stand, pruefsumme, ecken, drehung, erkannt, korrigiert})
  const automatisch = new Map();      // Datei → automatisch erkannte Ecken („Ränder neu erkennen“)
  const originale = new Map();        // Datei → Adresse des Originals (zum Ränder-Korrigieren)

  function dateiFelder() {
    return formular ? Array.prototype.slice.call(formular.querySelectorAll('input[type="file"][name="dateien"]')) : [];
  }
  function gewaehlteDateien() {
    const liste = [];
    dateiFelder().forEach(function (f) { Array.prototype.forEach.call(f.files || [], function (d) { liste.push(d); }); });
    return liste;
  }
  function istFoto(d) { return /^image\/(jpeg|png)$/.test(d.type) || /\.(jpe?g|png)$/i.test(d.name); }

  // Erkannte Texte der gewählten Fotos ins versteckte Feld – nur für Dateien, die noch gewählt sind
  function vorabSchreiben() {
    if (!vorabFeld) return;
    const eintraege = [];
    gewaehlteDateien().forEach(function (d) {
      const t = vorabTexte.get(d), k = korrekturen.get(d);
      if (!t && !k) return;
      eintraege.push({ pruefsumme: (t || k).pruefsumme, stand: t ? t.stand : k.stand,
        zeilen: t ? t.zeilen.map(function (z) { return { woerter: z.woerter }; }) : null,
        ecken: k ? k.ecken : null, drehung: k ? k.drehung : 0 });
    });
    // Ein Formularfeld darf beim Server höchstens 500 KB groß sein – sonst scheitert das ganze Speichern. Lieber den
    // größten Text weglassen (er lässt sich nach dem Speichern neu erkennen).
    function bytes(x) { return new Blob([x]).size; }
    let text = JSON.stringify(eintraege);
    while (eintraege.length && bytes(text) > VORAB_MAX) {
      let groesster = 0;
      eintraege.forEach(function (e, i) { if (JSON.stringify(e).length > JSON.stringify(eintraege[groesster]).length) groesster = i; });
      eintraege.splice(groesster, 1);
      text = JSON.stringify(eintraege);
    }
    vorabFeld.value = eintraege.length ? text : "";
  }

  // Liste der gewählten Dateien unter dem Dateifeld, bei Fotos mit „Angaben übernehmen“
  function auswahlZeigen() {
    if (!auswahl) return;
    auswahl.textContent = "";
    const dateien = gewaehlteDateien();
    // Aufbereitete Fassungen nicht mehr gewählter Dateien freigeben
    vorschauen.forEach(function (p, d) {
      if (dateien.indexOf(d) === -1) {
        vorschauen.delete(d);
        p.then(function (v) { URL.revokeObjectURL(v.url); }, function () {});
      }
    });
    originale.forEach(function (url, d) {
      if (dateien.indexOf(d) === -1) { originale.delete(d); automatisch.delete(d); URL.revokeObjectURL(url); }
    });
    dateien.forEach(function (d) {
      const li = document.createElement("li");
      const name = document.createElement("span");
      name.className = "ocr-auswahl-name";
      name.textContent = d.name;
      li.appendChild(name);
      if (istFoto(d)) {
        const k = document.createElement("button");
        k.type = "button";
        k.className = "knopf knopf-klein";
        k.textContent = "Angaben übernehmen";
        k.addEventListener("click", function () { oeffnenVorab(d); });
        li.appendChild(k);
      } else {
        const h = document.createElement("small");
        h.className = "leise";
        h.textContent = "PDF – Angaben bitte von Hand eintragen";
        li.appendChild(h);
      }
      auswahl.appendChild(li);
    });
    auswahl.hidden = !dateien.length;
    vorabSchreiben();
  }

  function vorschau(datei) {
    if (!vorschauen.has(datei)) {
      const p = vorschauHolen(datei, null);
      p.catch(function () { vorschauen.delete(datei); });  // beim nächsten Versuch neu
      vorschauen.set(datei, p);
    }
    return vorschauen.get(datei);
  }

  // Aufbereitete Fassung vom Server; `korrektur`: {ecken, drehung} von Hand, sonst erkennt er die Ränder selbst
  function vorschauHolen(datei, korrektur) {
    const daten = new FormData();
    daten.append("datei", datei, datei.name);
    if (korrektur) {
      daten.append("ecken", JSON.stringify(korrektur.ecken));
      daten.append("drehung", String(korrektur.drehung));
    }
    return fetch(fenster.dataset.vorschau, { method: "POST", credentials: "same-origin", body: daten,
      headers: { "X-CSRF-Token": csrf } }).catch(function () {
      throw new Error("PauschPilot ist gerade nicht erreichbar.");
    }).then(function (antwort) {
      if (!antwort.ok) {
        return antwort.json().catch(function () { return {}; }).then(function (d) {
          throw new Error((d.fehler && d.fehler[0]) || "Das Foto ließ sich nicht aufbereiten.");
        });
      }
      const stand = antwort.headers.get("X-PauschPilot-Stand") || "";
      const pruefsumme = antwort.headers.get("X-PauschPilot-Pruefsumme") || "";
      if ((antwort.headers.get("Content-Type") || "").indexOf("image/") !== 0 || !stand || !pruefsumme) {
        // z. B. abgelaufene Anmeldung: Der Server hat auf die Anmeldeseite umgeleitet
        throw new Error("Lade die Seite neu und melde dich gegebenenfalls wieder an.");
      }
      let ecken = null;
      try { ecken = JSON.parse(antwort.headers.get("X-PauschPilot-Ecken") || "null"); } catch (e) { ecken = null; }
      const drehung = parseInt(antwort.headers.get("X-PauschPilot-Drehung") || "0", 10) || 0;
      const erkannt = antwort.headers.get("X-PauschPilot-Erkannt") === "1";
      return antwort.blob().then(function (blob) {
        return { blob: blob, url: URL.createObjectURL(blob), stand: stand, pruefsumme: pruefsumme, ecken: ecken,
          drehung: drehung, erkannt: erkannt, korrigiert: !!korrektur };
      });
    });
  }

  // ------------------------------------------------ Ränder korrigieren (wie die Seite „Ecken prüfen“)
  // Originalfoto mit vier Ecken zum Ziehen. „Übernehmen“: gespeicherte Anlage → Server speichert die Ecken
  // (/anlage/<id>/ecken); noch nicht gespeichertes Foto → neue Vorschau mit den Ecken, die Korrektur geht mit
  // „Beleg speichern“ (ocr_vorab) an den Server. Danach wird der Text neu erkannt.
  const GANZ = [[0, 0], [1, 0], [1, 1], [0, 1]];
  const eckenFlaeche = fenster.querySelector("[data-ocr-ecken]");
  const eckenBereich = fenster.querySelector("[data-ocr-ecken-bereich]");
  const original = fenster.querySelector("[data-ocr-original]");
  const eckenSvg = fenster.querySelector("[data-ocr-ecken-svg]");
  const eckenLinie = fenster.querySelector("[data-ocr-ecken-linie]");
  const punkte = Array.prototype.slice.call(eckenSvg.querySelectorAll("circle.ecke"));
  const drehungText = fenster.querySelector("[data-ocr-drehung-text]");
  const eckenKnoepfe = Array.prototype.slice.call(eckenBereich.querySelectorAll("button"));
  let ecken = null, drehung = 0, eckenAktiv = -1;

  function rund(w) { return Math.round(Math.min(1, Math.max(0, w)) * 10000) / 10000; }
  function eckenZeichnen() {
    const b = eckenSvg.viewBox.baseVal.width, h = eckenSvg.viewBox.baseVal.height;
    eckenLinie.setAttribute("points", ecken.map(function (q) { return (q[0] * b) + "," + (q[1] * h); }).join(" "));
    punkte.forEach(function (c, i) { c.setAttribute("cx", ecken[i][0] * b); c.setAttribute("cy", ecken[i][1] * h); });
  }
  function drehungZeigen() {
    drehungText.textContent = { 90: "Das Ergebnis wird um 90° im Uhrzeigersinn gedreht.",
      180: "Das Ergebnis wird auf den Kopf gedreht (180°).",
      270: "Das Ergebnis wird um 90° gegen den Uhrzeigersinn gedreht." }[drehung] || "";
  }
  // Das ganze Foto soll in den sichtbaren Bereich passen, damit alle vier Ecken erreichbar sind
  function eckenGroesse() {
    if (eckenFlaeche.hidden || !original.naturalWidth) return;
    const st = getComputedStyle(flaeche);
    const breite = flaeche.clientWidth - parseFloat(st.paddingLeft) - parseFloat(st.paddingRight);
    const hoehe = flaeche.clientHeight - parseFloat(st.paddingTop) - parseFloat(st.paddingBottom);
    const f = Math.min(breite / original.naturalWidth, hoehe / original.naturalHeight);
    original.style.width = Math.max(1, Math.floor(original.naturalWidth * f)) + "px";
    original.style.height = Math.max(1, Math.floor(original.naturalHeight * f)) + "px";
  }
  function eckenBereit() {
    const b = original.naturalWidth, h = original.naturalHeight;
    eckenSvg.setAttribute("viewBox", "0 0 " + b + " " + h);
    punkte.forEach(function (c) { c.setAttribute("r", Math.max(b, h) * 0.035); });
    eckenGroesse();
    eckenZeichnen();
    eckenSvg.classList.add("bereit");
  }

  function eckenOeffnen() {
    if (!anlage || !anlage.ecken || !anlage.original) return;
    laeuft++;
    ecken = anlage.ecken.map(function (q) { return [q[0], q[1]]; });
    drehung = anlage.drehung || 0;
    fenster.classList.add("ecken-modus");
    eckenFlaeche.hidden = false;
    eckenBereich.hidden = false;
    eckenSvg.classList.remove("bereit");
    drehungZeigen();
    melde("Ränder korrigieren");
    if (original.getAttribute("src") === anlage.original && original.complete && original.naturalWidth) {
      eckenBereit();
    } else {
      original.onload = eckenBereit;
      original.onerror = function () { melde("Das Originalfoto ließ sich nicht laden."); };
      original.src = anlage.original;
    }
  }
  function eckenSchliessen() {
    fenster.classList.remove("ecken-modus");
    eckenFlaeche.hidden = true;
    eckenBereich.hidden = true;
    eckenAktiv = -1;
  }
  function eckenSperren(gesperrt) { eckenKnoepfe.forEach(function (k) { k.disabled = gesperrt; }); }

  function eckenLage(ev) {
    const r = eckenSvg.getBoundingClientRect();
    return [rund((ev.clientX - r.left) / r.width), rund((ev.clientY - r.top) / r.height)];
  }
  punkte.forEach(function (c, i) {
    c.addEventListener("pointerdown", function (ev) {
      eckenAktiv = i;
      c.setPointerCapture(ev.pointerId);
      c.classList.add("zieht");
      ev.preventDefault();
    });
    c.addEventListener("pointermove", function (ev) {
      if (eckenAktiv !== i) return;
      ecken[i] = eckenLage(ev);
      eckenZeichnen();
    });
    function los() { eckenAktiv = -1; c.classList.remove("zieht"); }
    c.addEventListener("pointerup", los);
    c.addEventListener("pointercancel", los);
    c.addEventListener("keydown", function (ev) {  // Pfeiltasten: 0,5 %, mit Umschalt 2 %
      const schritt = ev.shiftKey ? 0.02 : 0.005;
      const d = { ArrowLeft: [-schritt, 0], ArrowRight: [schritt, 0], ArrowUp: [0, -schritt], ArrowDown: [0, schritt] }[ev.key];
      if (!d) return;
      ecken[i] = [rund(ecken[i][0] + d[0]), rund(ecken[i][1] + d[1])];
      eckenZeichnen();
      ev.preventDefault();
    });
  });

  function eckenAnServer(ziel, daten) {
    return fetch(ziel.eckenUrl, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(daten) })
      .catch(function () { throw new Error("PauschPilot ist gerade nicht erreichbar."); })
      .then(function (a) {
        return a.json().catch(function () { return {}; }).then(function (d) {
          if (!a.ok || !d.ok) throw new Error((d.fehler && d.fehler[0]) || "Die Ränder ließen sich nicht ändern.");
          return d;
        });
      });
  }

  fenster.querySelector("[data-ocr-ecken-auto]").addEventListener("click", function () {
    const ziel = anlage;
    if (ziel.vorab) {
      ecken = (ziel.autoEcken || GANZ).map(function (q) { return [q[0], q[1]]; });
      eckenZeichnen();
      melde("Automatisch erkannte Ränder.");
      return;
    }
    eckenSperren(true);
    eckenSvg.classList.remove("bereit");  // währenddessen nicht ziehen – die Antwort würde es überschreiben
    melde("Erkenne die Ränder …");
    eckenAnServer(ziel, { nur_erkennen: true }).then(function (d) {
      if (ziel !== anlage) return;
      ecken = d.ecken;
      eckenZeichnen();
      melde(d.erkannt ? "Ränder neu erkannt." : "Die Ränder ließen sich nicht sicher erkennen – zieh die Ecken bitte von Hand.");
    }, function (err) { melde(err.message); }).finally(function () {
      eckenSperren(false);
      if (!eckenFlaeche.hidden) eckenSvg.classList.add("bereit");
    });
  });
  fenster.querySelector("[data-ocr-ecken-ganz]").addEventListener("click", function () {
    ecken = GANZ.map(function (q) { return [q[0], q[1]]; });
    eckenZeichnen();
  });
  fenster.querySelectorAll("[data-ocr-ecken-drehen]").forEach(function (k) {
    k.addEventListener("click", function () {
      drehung = (drehung + parseInt(k.dataset.ocrEckenDrehen, 10) + 360) % 360;
      drehungZeigen();
    });
  });
  fenster.querySelector("[data-ocr-ecken-abbrechen]").addEventListener("click", function () {
    eckenSchliessen();
    if (zeilen.length || bild.getAttribute("src")) fertigMeldung();
  });
  fenster.querySelector("[data-ocr-ecken-ok]").addEventListener("click", function () {
    const ziel = anlage, korrektur = { ecken: ecken.map(function (q) { return [q[0], q[1]]; }), drehung: drehung };
    const lauf = ++laeuft;
    eckenSperren(true);
    melde("Ziehe den Beleg gerade …");
    let fertig;
    if (ziel.vorab) {
      fertig = vorschauHolen(ziel.vorab, korrektur).then(function (v) {
        const alt = vorschauen.get(ziel.vorab);
        vorschauen.set(ziel.vorab, Promise.resolve(v));
        if (alt) alt.then(function (w) { if (w.url !== v.url) URL.revokeObjectURL(w.url); }, function () {});
        vorabTexte.delete(ziel.vorab);
        korrekturen.set(ziel.vorab, { ecken: v.ecken, drehung: v.drehung, stand: v.stand, pruefsumme: v.pruefsumme });
        vorabUebernehmen(ziel, v);
        vorabSchreiben();
      });
    } else {
      fertig = eckenAnServer(ziel, korrektur).then(function (d) {
        ziel.stand = d.stand; ziel.bild = d.bild; ziel.ecken = d.ecken; ziel.drehung = d.drehung; ziel.unsicher = false;
        // Knopf und Vorschaubild der Anlage auf den neuen Stand bringen
        const k = ziel.knopf;
        k.dataset.ocrStand = d.stand; k.dataset.ocrBild = d.bild;
        k.dataset.ocrEcken = JSON.stringify(d.ecken); k.dataset.ocrDrehung = String(d.drehung);
        k.removeAttribute("data-ocr-unsicher");
        const karte = k.closest(".anlage-karte");
        if (karte) {
          const vorschaubild = karte.querySelector("img");
          if (vorschaubild) vorschaubild.src = d.bild;
          const warnung = karte.querySelector(".warn-text");
          if (warnung) warnung.remove();
        }
      });
    }
    fertig.then(function () {
      if (lauf !== laeuft || ziel !== anlage) return;
      eckenSchliessen();
      ebene.textContent = ""; liste.textContent = "";
      bild.src = ziel.bild;
      neuErkennen();
    }, function (err) {
      if (lauf === laeuft) melde(err.message);
    }).finally(function () { eckenSperren(false); });
  });
  eckenStart.addEventListener("click", eckenOeffnen);
  window.addEventListener("resize", eckenGroesse);

  // ------------------------------------------------ Öffnen, Schließen, Verwerfen
  function vorbereiten(form) {
    eckenSchliessen();
    formular = form;
    zeilen = []; marken = {}; ergaenzt = {}; vorher = {};
    reihen.forEach(function (r) {
      const name = r.dataset.ocrFeld, feld = formFeld(name);
      vorher[name] = feld ? feld.value : "";
      const spiegel = r.querySelector("input");
      spiegel.value = vorher[name];
      if (feld && feld.maxLength > 0) spiegel.maxLength = feld.maxLength;
    });
    ebene.textContent = ""; liste.textContent = "";
    bild.removeAttribute("src");
    bildFehlt = false;
    rahmen.classList.add("ohne-bild");
    melde("Lade das Foto …");
    warte(true);
    knoepfeFrei(false);
    const leer = reihen.find(function (r) { const f = formFeld(r.dataset.ocrFeld); return f && !f.value.trim(); });
    waehle((leer || reihen[0]).dataset.ocrFeld);
    fenster.showModal();
    flaeche.scrollTop = 0;
  }

  // Gespeicherte Anlage: aufbereitete Fassung und gespeicherter Text vom Server
  function oeffnen(knopf) {
    vorbereiten(knopf.form || knopf.closest("form"));
    let ecken = null;
    try { ecken = JSON.parse(knopf.dataset.ocrEcken || "null"); } catch (e) { ecken = null; }
    anlage = { text: knopf.dataset.ocrText, stand: knopf.dataset.ocrStand, bild: knopf.dataset.ocrBild, knopf: knopf,
      original: knopf.dataset.ocrAnsicht, eckenUrl: knopf.dataset.ocrEckenUrl, ecken: ecken,
      drehung: parseInt(knopf.dataset.ocrDrehung || "0", 10) || 0, unsicher: knopf.hasAttribute("data-ocr-unsicher") };
    bild.src = anlage.bild;
    laden();
  }

  function vorabUebernehmen(ziel, v) {
    ziel.stand = v.stand; ziel.pruefsumme = v.pruefsumme; ziel.bild = v.url; ziel.daten = v.blob;
    ziel.ecken = v.ecken; ziel.drehung = v.drehung; ziel.korrigiert = v.korrigiert;
    ziel.unsicher = !v.erkannt && !v.korrigiert;
    if (!automatisch.has(ziel.vorab) && !v.korrigiert) automatisch.set(ziel.vorab, v.ecken);
    ziel.autoEcken = automatisch.get(ziel.vorab) || v.ecken;
    if (!originale.has(ziel.vorab)) originale.set(ziel.vorab, URL.createObjectURL(ziel.vorab));
    ziel.original = originale.get(ziel.vorab);
  }

  // Gewähltes, noch nicht gespeichertes Foto
  function oeffnenVorab(datei) {
    vorbereiten(auswahl.closest("form"));
    anlage = { vorab: datei, stand: "", bild: "", daten: null };
    const lauf = ++laeuft, ziel = anlage;
    melde("Bereite das Foto auf …");
    vorschau(datei).then(function (v) {
      if (lauf !== laeuft) return;
      vorabUebernehmen(ziel, v);
      bild.src = v.url;
      const t = vorabTexte.get(datei);
      if (t && t.stand === v.stand) {
        zeilen = t.zeilen; zeichne(); fertigMeldung();
        knoepfeFrei(true); warte(false);
      } else {
        neuErkennen();
      }
    }, function (err) {
      if (lauf !== laeuft) return;
      melde(err.message + " Trag die Angaben bitte von Hand ein.");
      warte(false);
    });
  }

  // Weicht ein Feld vom Stand der geladenen Seite ab? Dann steht noch „Beleg speichern“ aus.
  function geaendert() {
    return reihen.some(function (r) { const f = formFeld(r.dataset.ocrFeld); return f && f.value !== f.defaultValue; });
  }

  knoepfe.forEach(function (k) { k.addEventListener("click", function () { oeffnen(k); }); });
  if (auswahl) {
    formular = auswahl.closest("form");
    dateiFelder().forEach(function (f) { f.addEventListener("change", auswahlZeigen); });
    auswahlZeigen();  // nach „Zurück“ im Browser kann noch eine Auswahl stehen
  }
  wahlen.forEach(function (k) { k.addEventListener("click", function () { waehle(k.dataset.ocrWahl); }); });
  reihen.forEach(function (r) {
    const name = r.dataset.ocrFeld, spiegel = r.querySelector("input");
    spiegel.addEventListener("focus", function () { waehle(name); });
    spiegel.addEventListener("input", function () {  // von Hand im Fenster korrigiert → gleich ins Formular
      const feld = formFeld(name);
      if (feld) { feld.value = spiegel.value; feld.dispatchEvent(new Event("input", { bubbles: true })); }
    });
    const leeren = r.querySelector("[data-ocr-leeren]");
    if (leeren) leeren.addEventListener("click", function () { setze(name, ""); delete marken[name]; ergaenzt[name] = false; zeichneMarken(); waehle(name); });
  });
  neuKnopf.addEventListener("click", neuErkennen);
  fenster.querySelector("[data-ocr-verwerfen]").addEventListener("click", function () {
    reihen.forEach(function (r) { setze(r.dataset.ocrFeld, vorher[r.dataset.ocrFeld]); });
    marken = {}; ergaenzt = {};
    zeichneMarken();
    melde("Die Felder stehen wieder wie vorher.");
  });
  fenster.querySelectorAll("[data-ocr-schliessen]").forEach(function (k) {
    k.addEventListener("click", function () { fenster.close(); });
  });
  fenster.addEventListener("close", function () {
    laeuft++;  // eine noch laufende Erkennung zeigt nichts mehr an
    eckenSchliessen();
    const hinweis = document.querySelector("[data-ocr-hinweis]");
    if (hinweis) hinweis.hidden = !geaendert();
  });
})();
