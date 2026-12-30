// Gemeinsame Skripte für alle Seiten von PauschPilot. Die Vorlagen enthalten selbst keine Skripte und keine
// onclick-Attribute – nur so greift die Content-Security-Policy (siehe rk/schutz.py).
// Rückfrage vor dem Absenden: der Text steht im Attribut data-frage (so kann kein Name Skript einschleusen)
// Steht data-frage am Knopf, gilt dieser Text (z. B. „Speichern und festschreiben?“), sonst der des Formulars.
document.addEventListener("submit", function (e) {
  const knopfFrage = e.submitter && e.submitter.dataset ? e.submitter.dataset.frage : "";
  const frage = knopfFrage || (e.target.dataset ? e.target.dataset.frage : "");
  const ohne = e.submitter && e.submitter.hasAttribute("data-ohne-frage");
  if (frage && !ohne && !window.confirm(frage)) { e.preventDefault(); return; }
  // Angezeigte Passwörter vor dem Absenden wieder verdecken (der Browser merkt sie sich sonst als normalen Text)
  e.target.querySelectorAll("input[data-passwort]").forEach(function (feld) { feld.type = "password"; });
});
// Ungespeicherte Eingaben: Wer die Seite verlässt (Menü, Link, Abmelden, anderes Formular), obwohl in einem Formular
// etwas geändert und noch nicht gespeichert ist, wird gefragt. Bei „Zurück“, Neu laden und Tab schließen fragt der
// Browser selbst (mit seinem eigenen Text). Gilt für alle Formulare mit method="post" außer data-ohne-warnung
// (Anmeldung). Verglichen wird der Inhalt: Was man eingibt und wieder löscht, zählt nicht. Ausgangsstand ist der
// Inhalt kurz bevor man das Formular zum ersten Mal bedient (Taste, Klick, Hineinziehen) – was Skripte oder der
// Passwortmanager vorher von selbst eintragen, zählt so nicht mit. Kommt die Seite nach dem Absenden mit Fehlern
// zurück (body data-eingaben-offen),
// gilt das Formular, das an diese Seite schickt, von Anfang an als geändert: gespeichert ist ja noch nichts.
(function () {
  const FRAGE = "Deine Eingaben sind noch nicht gespeichert und gehen verloren, wenn du die Seite jetzt verlässt.\n\n" +
    "Seite trotzdem verlassen?";
  const OFFEN = "\u0000offen";
  const ausgang = new WeakMap();   // Formular → Inhalt vor dem ersten Bedienen (oder OFFEN)
  let erlaubtBis = 0;              // nach „trotzdem verlassen“ kurz keine zweite Frage des Browsers

  function beobachtet(form) {
    return !!form && form.tagName === "FORM" && (form.getAttribute("method") || "").toLowerCase() === "post" &&
      !form.hasAttribute("data-ohne-warnung");
  }
  function inhalt(form) {
    const teile = [];
    Array.prototype.forEach.call(form.elements, function (f) {
      if (!f.name || f.disabled || f.name === "csrf" || ["INPUT", "SELECT", "TEXTAREA"].indexOf(f.tagName) === -1) return;
      const typ = (f.type || "").toLowerCase();
      if (["submit", "button", "reset", "image"].indexOf(typ) !== -1) return;
      if (typ === "checkbox" || typ === "radio") teile.push([f.name, f.value, f.checked]);
      else if (typ === "file") teile.push([f.name, Array.prototype.map.call(f.files || [], function (d) { return d.name + ":" + d.size; })]);
      else if (f.tagName === "SELECT") teile.push([f.name, Array.prototype.map.call(f.options, function (o) { return o.selected; })]);
      else teile.push([f.name, f.value]);
    });
    return JSON.stringify(teile);
  }
  function formularVon(ziel) {
    if (!ziel || ziel.nodeType !== 1) return null;
    const form = ziel.form || (ziel.closest ? ziel.closest("form") : null);
    return beobachtet(form) ? form : null;
  }
  function geaendert(form) {
    if (!beobachtet(form) || form.dataset.gesendet || !ausgang.has(form)) return false;
    const vorher = ausgang.get(form);
    return vorher === OFFEN || vorher !== inhalt(form);
  }
  function offen(ausser) {
    return Array.prototype.some.call(document.forms, function (f) { return f !== ausser && geaendert(f); });
  }
  // true = weiter (nichts offen oder bestätigt); false = auf der Seite bleiben
  function verlassenOk(ausser) {
    if (!offen(ausser)) return true;
    if (!window.confirm(FRAGE)) return false;
    erlaubtBis = Date.now() + 5000;
    return true;
  }
  window.PP = window.PP || {};
  window.PP.verlassenOk = verlassenOk;

  // Ausgangsstand: vor dem ersten Tastendruck, Klick oder Hineinziehen (Capture: noch vor der Änderung)
  ["pointerdown", "keydown", "dragenter"].forEach(function (art) {
    document.addEventListener(art, function (e) {
      const form = e.isTrusted ? formularVon(e.target) : null;
      if (form && !ausgang.has(form)) ausgang.set(form, inhalt(form));
    }, true);
  });
  // Kommt ein Wert ohne Taste oder Klick ins Formular (Passwortmanager, automatisches Ausfüllen), ist das der
  // Ausgangsstand – keine Eingabe von dir
  ["input", "change"].forEach(function (art) {
    document.addEventListener(art, function (e) {
      const form = e.isTrusted ? formularVon(e.target) : null;
      if (form && !ausgang.has(form)) ausgang.set(form, inhalt(form));
    }, true);
  });
  function laden() {
    if (!document.body || !document.body.hasAttribute("data-eingaben-offen")) return;
    const hier = location.href.split("#")[0];
    Array.prototype.forEach.call(document.forms, function (f) {
      if (beobachtet(f) && f.action.split("#")[0] === hier) ausgang.set(f, OFFEN);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", laden); else laden();

  // Absenden: dieses Formular wird gespeichert – andere geänderte gingen dabei verloren. Öffnet der Knopf ein neues
  // Fenster (z. B. „PDF-Vorschau ansehen“), bleibt alles, wie es ist. Holt er nur eine Seite (GET), ist das wie ein Link.
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented) return;
    const form = e.target, knopf = e.submitter;
    const ziel = (knopf && knopf.getAttribute("formtarget")) || form.getAttribute("target") || "";
    if (ziel && ziel.toLowerCase() !== "_self") return;
    const methode = ((knopf && knopf.getAttribute("formmethod")) || form.getAttribute("method") || "get").toLowerCase();
    if (methode !== "post") { if (!verlassenOk(null)) e.preventDefault(); return; }
    if (!verlassenOk(form)) { e.preventDefault(); return; }
    if (beobachtet(form)) ausgang.set(form, inhalt(form));
  });
  // Links auf derselben Registerkarte (spätere Skripte haben dann schon entschieden: Klick auf window)
  window.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
    if (!a || a.hasAttribute("download") || (a.target && a.target !== "_self")) return;
    let ziel;
    try { ziel = new URL(a.href, location.href); } catch (err) { return; }
    if (ziel.protocol !== "http:" && ziel.protocol !== "https:") return;  // mailto: und Ähnliches
    if (ziel.hash && ziel.origin === location.origin && ziel.pathname === location.pathname &&
        ziel.search === location.search) return;  // Sprung innerhalb der Seite
    if (!verlassenOk(null)) e.preventDefault();
  });
  window.addEventListener("beforeunload", function (e) {
    if (Date.now() < erlaubtBis || !offen(null)) return;
    e.preventDefault();
    e.returnValue = "";  // ältere Browser brauchen das für ihre Rückfrage
  });
  window.addEventListener("pageshow", function () { erlaubtBis = 0; });
})();

// App auf dem Home-Bildschirm von iPhone und iPad: Dateien, die sonst in einem neuen Fenster aufgehen (PDF, Foto,
// Vorschau) oder heruntergeladen werden, öffnet iOS dort im App-Fenster ohne „Zurück“ – man kommt nicht mehr zurück.
// Darum gehen solche Links und Formulare dort über die Seite „Ansicht“ (ansicht.js) mit „Zurück“ und „Teilen /
// Sichern“. navigator.standalone gibt es nur dort; im Browser, auf Android, in einer am PC installierten App und in der
// Windows-App bleibt alles wie bisher.
(function () {
  const app = window.navigator.standalone === true;
  const ansicht = document.body && document.body.getAttribute("data-ansicht-url");
  if (!app || !ansicht || location.pathname === ansicht) return;

  function eigene(adresse) {
    let ziel;
    try { ziel = new URL(adresse, location.href); } catch (err) { return null; }
    if ((ziel.protocol !== "http:" && ziel.protocol !== "https:") || ziel.origin !== location.origin) return null;
    return ziel;
  }
  function zeigen(ziel) {
    if (window.PP.verlassenOk && !window.PP.verlassenOk(null)) return;  // offene Eingaben: lieber bleiben
    location.href = ansicht + "?quelle=" + encodeURIComponent(ziel.pathname + ziel.search) +
      "&zurueck=" + encodeURIComponent(location.pathname + location.search);
  }
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
    if (!a) return;
    const neuesFenster = a.target && a.target.toLowerCase() !== "_self";
    if (!neuesFenster && !a.hasAttribute("download")) return;
    const ziel = eigene(a.href);  // fremde Seiten (z. B. die Website) öffnet das iPhone selbst mit „Fertig“
    if (!ziel) return;
    e.preventDefault();
    zeigen(ziel);
  });
  // Formulare mit neuem Fenster, z. B. „PDF-Vorschau ansehen“ (GET): Adresse wie der Browser zusammensetzen
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented) return;
    const form = e.target, knopf = e.submitter;
    const fenster = (knopf && knopf.getAttribute("formtarget")) || form.getAttribute("target") || "";
    if (!fenster || fenster.toLowerCase() === "_self") return;
    const methode = ((knopf && knopf.getAttribute("formmethod")) || form.getAttribute("method") || "get").toLowerCase();
    if (methode !== "get") return;
    const ziel = eigene((knopf && knopf.getAttribute("formaction")) || form.getAttribute("action") || location.href);
    if (!ziel) return;
    let daten;
    try { daten = new FormData(form, knopf || undefined); } catch (err) {
      daten = new FormData(form);
      if (knopf && knopf.name) daten.append(knopf.name, knopf.value);
    }
    const teile = new URLSearchParams();
    // ohne Prüfzeichen: Abrufen (GET) braucht es nicht, und in der Adresse hat es nichts verloren
    const pruefzeichen = (document.querySelector('meta[name="csrf-token"]') || {}).content;
    daten.forEach(function (wert, name) {
      if (typeof wert === "string" && !(pruefzeichen && wert === pruefzeichen)) teile.append(name, wert);
    });
    ziel.search = teile.toString();
    e.preventDefault();
    zeigen(ziel);
  });
})();
// Augensymbol in jedem Passwortfeld: Passwort im Klartext anzeigen und wieder verdecken
(function () {
  const AUGE = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><circle cx="12" cy="12" r="3.2" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>';
  const ZU = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><circle cx="12" cy="12" r="3.2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M4 4l16 16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
  document.querySelectorAll('input[type="password"]').forEach(function (feld) {
    const huelle = document.createElement("span");
    huelle.className = "pw-feld";
    feld.parentNode.insertBefore(huelle, feld);
    huelle.appendChild(feld);
    feld.setAttribute("data-passwort", "");
    const knopf = document.createElement("button");
    knopf.type = "button";
    knopf.className = "pw-auge";
    function zeige(sichtbar) {
      feld.type = sichtbar ? "text" : "password";
      knopf.innerHTML = sichtbar ? ZU : AUGE;
      knopf.setAttribute("aria-pressed", sichtbar ? "true" : "false");
      knopf.setAttribute("aria-label", sichtbar ? "Passwort verbergen" : "Passwort anzeigen");
      knopf.title = sichtbar ? "Passwort verbergen" : "Passwort anzeigen";
    }
    zeige(false);
    knopf.addEventListener("click", function (e) {
      e.preventDefault();
      const pos = feld.selectionStart;
      zeige(feld.type === "password");
      feld.focus();
      try { feld.setSelectionRange(pos, pos); } catch (_) { /* nicht jedes Feld kennt eine Cursorposition */ }
    });
    huelle.appendChild(knopf);
  });
})();
(function () {
  const knopf = document.querySelector(".konto-knopf");
  const menue = document.getElementById("konto-menue");
  if (!knopf || !menue) return;
  function setze(offen) { menue.hidden = !offen; knopf.setAttribute("aria-expanded", offen ? "true" : "false"); }
  knopf.addEventListener("click", function (e) { e.stopPropagation(); setze(menue.hidden); });
  document.addEventListener("click", function (e) { if (!menue.hidden && !menue.contains(e.target)) setze(false); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !menue.hidden) { setze(false); knopf.focus(); } });
})();
// Auswahlfelder mit data-auto-absenden schicken ihr Formular sofort ab (z. B. Jahr oder Person wählen). Sind auf der
// Seite noch Eingaben offen und will man bleiben, springt die Auswahl auf den bisherigen Wert zurück.
document.addEventListener("change", function (e) {
  const feld = e.target;
  if (!feld || !feld.hasAttribute || !feld.hasAttribute("data-auto-absenden") || !feld.form) return;
  if (window.PP.verlassenOk && !window.PP.verlassenOk(feld.form)) {
    if (feld.tagName === "SELECT") Array.prototype.forEach.call(feld.options, function (o) { o.selected = o.defaultSelected; });
    else feld.value = feld.defaultValue;
    return;
  }
  feld.form.submit();
});
// Prüfzeichen gegen fremde Anfragen für Skripte, die selbst etwas an den Server schicken (Header X-CSRF-Token)
window.PP = window.PP || {};
window.PP.csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
// App auf dem Handy: Helfer im Browser anmelden (rk/static/sw.js). Er zeigt die Seite „Keine Verbindung“, wenn der
// Server nicht antwortet. Browser erlauben das nur über https:// – über http:// bleibt einfach alles wie bisher.
// Auf einem einzelnen PC (Windows-App) fehlt data-sw, dort gibt es keinen Helfer.
(function () {
  const adresse = document.body ? document.body.dataset.sw : "";
  if (!adresse || !("serviceWorker" in navigator) || !window.isSecureContext) return;
  navigator.serviceWorker.register(adresse).catch(function () { /* ohne Helfer geht es auch */ });
})();
// Knopf „Rechnung fotografieren“ (Bewirtung, nur am Handy): kurz bestätigen, dass ein Foto bereitliegt
document.addEventListener("change", function (e) {
  const feld = e.target;
  if (!feld || !feld.hasAttribute || !feld.hasAttribute("data-kamera")) return;
  const hinweis = feld.closest(".kamera") ? feld.closest(".kamera").querySelector("[data-kamera-hinweis]") : null;
  if (hinweis) hinweis.hidden = !(feld.files && feld.files.length);
});
// Dateien per Ziehen und Fallenlassen: Jedes Dateifeld nimmt Dateien an. Ablage ist das umgebende Element mit
// data-ablage (z. B. der ganze Abschnitt „Rechnung“), sonst das Feld selbst. Erlaubt ist, was das Feld auch im
// Auswahlfenster erlaubt (accept, multiple). Fällt eine Datei daneben, öffnet der Browser sie nicht – sonst wäre
// die Seite mit allen Eingaben weg (in der Windows-App erst recht).
(function () {
  function mitDateien(e) {
    return !!(e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") !== -1);
  }
  document.addEventListener("dragover", function (e) {
    if (mitDateien(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "none"; }
  });
  document.addEventListener("drop", function (e) { if (mitDateien(e)) e.preventDefault(); });
  if (typeof DataTransfer !== "function") return;

  function passt(feld, datei) {
    const regeln = (feld.accept || "").split(",").map(function (r) { return r.trim().toLowerCase(); }).filter(Boolean);
    if (!regeln.length) return true;
    const name = datei.name.toLowerCase(), typ = (datei.type || "").toLowerCase();
    return regeln.some(function (r) {
      if (r.charAt(0) === ".") return name.slice(-r.length) === r;
      if (r.slice(-2) === "/*") return typ.indexOf(r.slice(0, -1)) === 0;
      return typ === r;
    });
  }

  function meldung(ablage, text) {
    // In einem <label> würde ein Klick auf die Meldung die Dateiauswahl öffnen – dann gleich dahinter
    const imLabel = ablage.tagName === "LABEL";
    let m = imLabel ? ablage.nextElementSibling : ablage.querySelector(":scope > .ablage-meldung");
    if (!m || !m.classList.contains("ablage-meldung")) {
      m = document.createElement("span");
      m.className = "ablage-meldung warn-text";
      m.setAttribute("role", "status");
      if (imLabel) ablage.insertAdjacentElement("afterend", m); else ablage.appendChild(m);
    }
    m.textContent = text;
    m.hidden = !text;
  }

  function uebernehmen(feld, ablage, dateien) {
    const neu = Array.prototype.slice.call(dateien);
    const gut = neu.filter(function (d) { return passt(feld, d); });
    const schlecht = neu.filter(function (d) { return !passt(feld, d); });
    const texte = [];
    if (schlecht.length) {
      texte.push(schlecht.map(function (d) { return "„" + d.name + "“"; }).join(", ") +
        (schlecht.length === 1 ? " passt" : " passen") + " hier nicht.");
    }
    if (!feld.multiple && gut.length > 1) texte.push("Hier passt nur eine Datei – genommen: „" + gut[0].name + "“.");
    meldung(ablage, texte.join(" "));
    if (!gut.length) return;
    const dt = new DataTransfer();
    let liste = gut;
    if (feld.multiple) {  // zu schon gewählten Dateien dazu, doppelte nur einmal
      liste = Array.prototype.slice.call(feld.files || []).concat(gut.filter(function (d) {
        return !Array.prototype.some.call(feld.files || [], function (a) {
          return a.name === d.name && a.size === d.size && a.lastModified === d.lastModified;
        });
      }));
    } else {
      liste = gut.slice(0, 1);
    }
    liste.forEach(function (d) { dt.items.add(d); });
    feld.files = dt.files;
    feld.dispatchEvent(new Event("change", { bubbles: true }));
  }

  document.querySelectorAll('input[type="file"]:not([data-kamera])').forEach(function (feld) {
    const ablage = feld.closest("[data-ablage]") || feld.closest("label") || feld;
    let tiefe = 0;
    ablage.classList.add("ablage");
    ablage.addEventListener("dragenter", function (e) {
      if (!mitDateien(e) || feld.disabled) return;
      tiefe++;
      ablage.classList.add("ablage-aktiv");
    });
    ablage.addEventListener("dragleave", function () {
      tiefe = Math.max(0, tiefe - 1);
      if (!tiefe) ablage.classList.remove("ablage-aktiv");
    });
    ablage.addEventListener("dragover", function (e) {
      if (!mitDateien(e) || feld.disabled) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = "copy";
    });
    ablage.addEventListener("drop", function (e) {
      if (!mitDateien(e) || feld.disabled) return;
      e.preventDefault();
      e.stopPropagation();
      tiefe = 0;
      ablage.classList.remove("ablage-aktiv");
      uebernehmen(feld, ablage, e.dataTransfer.files);
    });
  });
})();
// Formulare mit data-dateien-behalten (Bewirtungsbeleg): Sind Dateien gewählt, fragt das Skript den Server erst, ob
// sich alles speichern lässt (Feld nur_pruefen, ohne Dateien, speichert nichts). Fehlt noch etwas, stehen seine
// Meldungen oben, und die gewählten Dateien bleiben – beim normalen Absenden müsste man sie neu auswählen.
(function () {
  let zuletzt = null;  // ältere Browser kennen e.submitter nicht: zuletzt geklickten Absendeknopf merken
  document.addEventListener("click", function (e) {
    const k = e.target && e.target.closest ? e.target.closest('button[type="submit"], input[type="submit"]') : null;
    if (k && k.form && k.form.hasAttribute("data-dateien-behalten")) zuletzt = k;
  }, true);

  function meldungen(form, texte) {
    let kasten = document.querySelector("[data-pruef-meldungen]");
    if (!kasten) {
      kasten = document.createElement("div");
      kasten.className = "meldungen";
      kasten.setAttribute("role", "alert");
      kasten.setAttribute("data-pruef-meldungen", "");
      const davor = document.querySelector("main .meldungen") || form.closest("main") && form.closest("main").firstChild;
      (davor && davor.parentNode ? davor.parentNode : form.parentNode).insertBefore(kasten, davor || form);
    }
    kasten.textContent = "";
    texte.forEach(function (t) {
      const p = document.createElement("p");
      p.className = "meldung meldung-fehler";
      p.textContent = t;
      kasten.appendChild(p);
    });
    const p = document.createElement("p");
    p.className = "meldung meldung-info";
    p.textContent = "Die gewählten Dateien sind noch da – nach dem Korrigieren einfach noch einmal speichern.";
    kasten.appendChild(p);
    kasten.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function absenden(form, knopf) {
    form.dataset.geprueft = "1";
    if (typeof form.requestSubmit === "function") {
      try { form.requestSubmit(knopf || undefined); return; } catch (err) { /* Knopf gehört nicht zum Formular */ }
    }
    const frage = knopf && knopf.dataset ? knopf.dataset.frage : "";
    if (frage && !window.confirm(frage)) { delete form.dataset.geprueft; return; }
    if (knopf && knopf.name) {
      const feld = document.createElement("input");
      feld.type = "hidden"; feld.name = knopf.name; feld.value = knopf.value;
      form.appendChild(feld);
    }
    gesendet(form);  // form.submit() löst kein submit-Ereignis aus
    form.submit();
  }

  document.addEventListener("submit", function (e) {
    const form = e.target;
    if (!form || !form.hasAttribute || !form.hasAttribute("data-dateien-behalten")) return;
    if (form.dataset.gesendet) { e.preventDefault(); e.stopPropagation(); return; }  // schon unterwegs: nicht doppelt
    if (form.dataset.geprueft) { delete form.dataset.geprueft; return; }  // schon geprüft: normal absenden
    const knopf = e.submitter || (zuletzt && zuletzt.form === form ? zuletzt : null);
    zuletzt = null;
    if (knopf && (knopf.hasAttribute("formaction") || knopf.formNoValidate)) return;
    const gewaehlt = Array.prototype.some.call(form.querySelectorAll('input[type="file"]'), function (f) {
      return f.files && f.files.length;
    });
    if (!gewaehlt) return;
    e.preventDefault();
    e.stopPropagation();  // die Rückfrage („Speichern und festschreiben?“) kommt erst, wenn alles passt
    if (form.dataset.pruefung) return;  // Doppelklick: die erste Prüfung läuft noch – sonst entstünden zwei Belege
    form.dataset.pruefung = "1";
    const daten = new FormData(form);
    daten.delete("dateien");
    daten.delete("ocr_vorab");
    daten.set("nur_pruefen", "1");
    fetch(form.action, { method: "POST", body: daten, credentials: "same-origin",
      headers: { "Accept": "application/json", "X-CSRF-Token": (window.PP && window.PP.csrf) || "" } })
      .then(function (a) {
        const typ = a.headers.get("Content-Type") || "";
        return a.ok && typ.indexOf("application/json") === 0 ? a.json() : null;
      })
      .catch(function () { return null; })
      .then(function (d) {
        delete form.dataset.pruefung;
        if (d && d.ok === false && Array.isArray(d.fehler) && d.fehler.length) {
          meldungen(form, d.fehler);
        } else {
          absenden(form, knopf);  // passt – oder Prüfung nicht möglich: normal absenden, der Server prüft ohnehin
        }
      });
  }, true);
  // Wirklich abgeschickt (keine Rückfrage abgelehnt): weitere Klicks bis zur neuen Seite nicht noch einmal senden.
  // Nach einer Minute wieder frei – falls jemand das Laden im Browser abgebrochen hat.
  function gesendet(form) {
    form.dataset.gesendet = "1";
    setTimeout(function () { delete form.dataset.gesendet; }, 60000);
  }
  document.addEventListener("submit", function (e) {
    const form = e.target;
    if (form && form.hasAttribute && form.hasAttribute("data-dateien-behalten") && !e.defaultPrevented) gesendet(form);
  });
  window.addEventListener("pageshow", function () {  // „Zurück“ im Browser: Seite wieder bedienbar
    document.querySelectorAll("form[data-dateien-behalten]").forEach(function (f) {
      delete f.dataset.gesendet; delete f.dataset.pruefung; delete f.dataset.geprueft;
    });
  });
})();
