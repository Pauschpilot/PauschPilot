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
// Auswahlfelder mit data-auto-absenden schicken ihr Formular sofort ab (z. B. Jahr oder Person wählen)
document.addEventListener("change", function (e) {
  const feld = e.target;
  if (feld && feld.hasAttribute && feld.hasAttribute("data-auto-absenden") && feld.form) feld.form.submit();
});
// Prüfzeichen gegen fremde Anfragen für Skripte, die selbst etwas an den Server schicken (Header X-CSRF-Token)
window.PP = window.PP || {};
window.PP.csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
