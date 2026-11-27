// Benutzer anlegen: „Passwort vorschlagen“ erzeugt ein zufälliges Startpasswort im Browser.
(function () {
  const knopf = document.getElementById("vorschlag");
  knopf.addEventListener("click", function () {
    const zeichen = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    const zufall = new Uint32Array(12);
    crypto.getRandomValues(zufall);
    let pw = "";
    for (let i = 0; i < zufall.length; i++) {
      if (i === 4 || i === 8) pw += "-";
      pw += zeichen[zufall[i] % zeichen.length];
    }
    document.getElementById("startpasswort").value = pw;
    document.getElementById("startpasswort2").value = pw;
  });
})();
