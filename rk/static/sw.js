// PauschPilot als App auf dem Handy: kleiner Helfer im Browser (Service Worker).
// Er speichert nur die Seite „Keine Verbindung“ und was sie zum Anzeigen braucht – keine Reisen, keine Belege,
// keine Namen. Alles andere kommt wie bisher direkt vom Server. Ist der Server nicht erreichbar (kein Netz,
// kein VPN), zeigt er beim Öffnen einer Seite statt der Fehlerseite des Browsers die Seite „Keine Verbindung“.
// Ausgeliefert über /sw.js (rk/views.py). Dabei setzt der Server unten die Versionsnummer ein. So bekommt jede neue
// Version ihren eigenen Zwischenspeicher, und der alte verschwindet.
"use strict";
const SPEICHER = "pauschpilot-__VERSION__";
const OFFLINE = "/offline";
const AUSSEHEN = ["/static/style.css?v=__VERSION__", "/static/pp/logo-dunkel.svg", "/static/pp/pilot.webp"];

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(SPEICHER).then(function (c) { return c.addAll([OFFLINE].concat(AUSSEHEN)); })
    .then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (namen) {
    return Promise.all(namen.filter(function (n) { return n.indexOf("pauschpilot-") === 0 && n !== SPEICHER; })
      .map(function (n) { return caches.delete(n); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (e) {
  const anfrage = e.request;
  if (anfrage.method !== "GET") return;  // Formulare und Uploads gehen unverändert an den Server
  if (anfrage.mode === "navigate") {
    // Seiten immer frisch vom Server; nur wenn er nicht antwortet, die Seite „Keine Verbindung“
    e.respondWith(fetch(anfrage).catch(function () { return caches.match(OFFLINE); }));
    return;
  }
  const adresse = new URL(anfrage.url);
  if (adresse.origin === self.location.origin && AUSSEHEN.indexOf(adresse.pathname + adresse.search) !== -1) {
    // Aussehen der Seite „Keine Verbindung“: vom Server, ohne Verbindung aus dem Zwischenspeicher
    e.respondWith(fetch(anfrage).catch(function () { return caches.match(anfrage); }));
  }
  // Alles andere (Belege, PDFs, Berechnungen) geht unverändert direkt an den Server.
});
