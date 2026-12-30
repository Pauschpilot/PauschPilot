// Ansicht für PDFs, Fotos und Downloads in der App auf dem Home-Bildschirm (Seite /ansicht, rk/views.py).
// Das iPhone öffnet solche Dateien dort sonst im App-Fenster ohne „Zurück“, und eingebettet zeigt es von PDFs nur die
// erste Seite. Darum holt diese Seite die Datei selbst (mit denselben Rechten wie der Link) und zeigt PDFs mit pdf.js
// (rk/static/pdfjs, werkzeuge/pdfjs_holen.py) Seite für Seite als Bild – mit zwei Fingern vergrößern geht wie gewohnt.
// „Teilen / Sichern“ gibt die Datei ans Teilen-Menü (In Dateien sichern, Drucken, Mail …); wo es das nicht gibt,
// wird sie heruntergeladen. app.js leitet nur in der App auf dem Home-Bildschirm hierher.
const flaeche = document.querySelector("[data-ansicht]");
const statusZeile = flaeche.querySelector("[data-ansicht-status]");
const seiten = flaeche.querySelector("[data-ansicht-seiten]");
const titel = flaeche.querySelector("[data-ansicht-titel]");
const teilen = flaeche.querySelector("[data-ansicht-teilen]");
const zurueck = flaeche.querySelector("[data-ansicht-zurueck]");
let datei = null;  // die geladene Datei, für „Teilen / Sichern“

function melde(text, laedt) {
  statusZeile.querySelector("[data-ansicht-text]").textContent = text;
  statusZeile.classList.toggle("laedt", !!laedt);
}

// Zurück wie mit der Zurück-Taste, wenn man aus der App kam – sonst zur Seite, von der der Link kam
zurueck.addEventListener("click", function (e) {
  let ausDerApp = false;
  try { ausDerApp = !!document.referrer && new URL(document.referrer).origin === location.origin; } catch (err) { /* leer */ }
  if (ausDerApp && history.length > 1) { e.preventDefault(); history.back(); }
});

teilen.addEventListener("click", function () {
  if (!datei) return;
  if (navigator.canShare && navigator.share && navigator.canShare({ files: [datei] })) {
    navigator.share({ files: [datei], title: datei.name }).catch(function () { /* abgebrochen */ });
    return;
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(datei);
  a.download = datei.name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(function () { URL.revokeObjectURL(a.href); }, 60000);
});

function dateiname(antwort, typ) {
  const angabe = antwort.headers.get("Content-Disposition") || "";
  let m = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(angabe);
  if (m) { try { return decodeURIComponent(m[1].trim().replace(/^"|"$/g, "")); } catch (err) { /* weiter */ } }
  m = /filename\s*=\s*"?([^";]+)"?/i.exec(angabe);
  if (m && m[1].trim()) return m[1].trim();
  let letzter = "Datei";
  try { letzter = decodeURIComponent(new URL(antwort.url).pathname.split("/").filter(Boolean).pop() || letzter); }
  catch (err) { /* bleibt „Datei“ */ }
  if (/\.[a-z0-9]{2,4}$/i.test(letzter)) return letzter;
  if (typ === "application/pdf") return letzter + ".pdf";
  if (typ.indexOf("image/") === 0) return letzter + "." + typ.slice(6).replace("jpeg", "jpg").replace(/\+.*/, "");
  return letzter;
}

function bildZeigen(blob, name) {
  const img = new Image();
  img.alt = name;
  img.src = URL.createObjectURL(blob);
  img.className = "ansicht-bild";
  const rahmen = document.createElement("div");
  rahmen.className = "ansicht-seite";
  rahmen.appendChild(img);
  seiten.appendChild(rahmen);
  melde("Mit zwei Fingern vergrößern.");
}

async function pdfZeigen(blob) {
  melde("Bereite die Anzeige vor …", true);
  const pdfjs = await import(flaeche.dataset.pdfjs);
  pdfjs.GlobalWorkerOptions.workerSrc = flaeche.dataset.pdfjsWorker;
  const ordner = flaeche.dataset.pdfjsOrdner;
  const dokument = await pdfjs.getDocument({
    data: new Uint8Array(await blob.arrayBuffer()),
    standardFontDataUrl: ordner + "standard_fonts/", wasmUrl: ordner + "wasm/", iccUrl: ordner + "iccs/",
  }).promise;
  const anzahl = dokument.numPages;
  const rahmen = [];
  for (let nr = 1; nr <= anzahl; nr++) {
    const seite = await dokument.getPage(nr);
    const masse = seite.getViewport({ scale: 1 });
    const r = document.createElement("div");
    r.className = "ansicht-seite ansicht-leer";
    r.style.aspectRatio = masse.width + " / " + masse.height;
    r.setAttribute("aria-label", "Seite " + nr + " von " + anzahl);
    seiten.appendChild(r);
    rahmen.push({ r: r, seite: seite, masse: masse, nr: nr });
  }
  melde((anzahl === 1 ? "1 Seite" : anzahl + " Seiten") + " – mit zwei Fingern vergrößern.");

  // Seiten erst zeichnen, wenn sie in die Nähe kommen, und eine nach der anderen. Weit entfernte Seiten kommen aus dem
  // Dokument (das kleine JPEG bleibt gemerkt) – so bleibt der Speicher am Handy auch bei langen PDFs im Rahmen.
  let kette = Promise.resolve();
  const leinwand = document.createElement("canvas");
  function zeichnen(eintrag) {
    kette = kette.then(function () {
      const pixel = window.devicePixelRatio || 1;
      const breite = Math.min(Math.max(eintrag.r.clientWidth, 320) * pixel * 1.5, 1400);
      const ansicht = eintrag.seite.getViewport({ scale: breite / eintrag.masse.width });
      leinwand.width = Math.floor(ansicht.width);
      leinwand.height = Math.floor(ansicht.height);
      const ctx = leinwand.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, leinwand.width, leinwand.height);
      return eintrag.seite.render({ canvasContext: ctx, canvas: leinwand, viewport: ansicht }).promise.then(function () {
        return new Promise(function (fertig) { leinwand.toBlob(fertig, "image/jpeg", 0.9); });
      }).then(function (bild) {
        eintrag.url = URL.createObjectURL(bild);
        eintrag.seite.cleanup();
        if (eintrag.sichtbar) einhaengen(eintrag);
      }).catch(function () {
        eintrag.r.classList.remove("ansicht-leer");
        eintrag.r.textContent = "Seite " + eintrag.nr + " ließ sich nicht anzeigen.";
      });
    });
  }
  function einhaengen(eintrag) {
    if (eintrag.img || !eintrag.url) return;
    const img = new Image();
    img.alt = "Seite " + eintrag.nr + " von " + anzahl;
    img.src = eintrag.url;
    eintrag.img = img;
    eintrag.r.appendChild(img);
    eintrag.r.classList.remove("ansicht-leer");
  }
  function aushaengen(eintrag) {
    if (!eintrag.img) return;
    eintrag.img.remove();
    eintrag.img = null;
    eintrag.r.classList.add("ansicht-leer");
  }
  const nachRahmen = new Map(rahmen.map(function (e) { return [e.r, e]; }));
  if ("IntersectionObserver" in window) {
    const beobachter = new IntersectionObserver(function (eintraege) {
      eintraege.forEach(function (e) {
        const eintrag = nachRahmen.get(e.target);
        eintrag.sichtbar = e.isIntersecting;
        if (!e.isIntersecting) { aushaengen(eintrag); return; }
        if (eintrag.url) einhaengen(eintrag);
        else if (!eintrag.bestellt) { eintrag.bestellt = true; zeichnen(eintrag); }
      });
    }, { rootMargin: "200% 0px" });
    rahmen.forEach(function (e) { beobachter.observe(e.r); });
  } else {
    rahmen.forEach(function (e) { e.sichtbar = true; zeichnen(e); });
  }
}

async function laden() {
  melde("Lade die Datei …", true);
  let antwort;
  try {
    antwort = await fetch(flaeche.dataset.quelle, { credentials: "same-origin" });
  } catch (err) {
    melde("Keine Verbindung zum Server. Prüf das Netz und versuch es noch einmal.");
    return;
  }
  const typ = (antwort.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
  let ziel = "";
  try { ziel = new URL(antwort.url).pathname; } catch (err) { /* leer */ }
  if (antwort.redirected && /\/anmelden/.test(ziel)) {
    melde("Bitte melde dich neu an und öffne die Datei dann noch einmal.");
    return;
  }
  if (!antwort.ok || typ === "text/html") {
    melde("Die Datei ließ sich nicht laden. Geh zurück und versuch es noch einmal.");
    return;
  }
  const blob = await antwort.blob();
  const name = dateiname(antwort, typ);
  datei = new File([blob], name, { type: typ || "application/octet-stream" });
  titel.textContent = name;
  teilen.hidden = false;
  if (typ === "application/pdf") {
    try {
      await pdfZeigen(blob);
    } catch (err) {
      melde("Die PDF ließ sich hier nicht anzeigen. Über „Teilen / Sichern“ kannst du sie trotzdem öffnen oder sichern.");
    }
  } else if (typ.indexOf("image/") === 0) {
    bildZeigen(blob, name);
  } else {
    melde("Diese Datei kann PauschPilot hier nicht anzeigen. Über „Teilen / Sichern“ kannst du sie in Dateien " +
          "sichern oder weitergeben.");
  }
}

laden();
