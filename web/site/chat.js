// OlivIA flotante: asistente de la web. Es la mascota (mascota.js): pasea sola, se puede arrastrar y contesta con IA.
// No guarda nada en el dispositivo salvo la posición del avatar; los mensajes se envían a /api/web-chat de la app (en selfie-beauty.com, a su dirección de Railway).
(function () {
  "use strict";
  if (document.getElementById("oc")) return;
  var API = (/(^|\.)selfie-beauty\.com$/.test(location.hostname) ? "https://selfie-asistente-whatsapp-production.up.railway.app" : "") + "/api/web-chat", POS = "olivia-chat-pos", MAXC = 300;
  var msgs = [], ocupado = false, abierto = false;
  var reducir = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  function el(t, c, h) { var e = document.createElement(t); if (c) e.className = c; if (h) e.innerHTML = h; return e; }
  var raiz = el("div", "oc"); raiz.id = "oc";
  var boton = el("button", "oc-avatar");
  boton.type = "button"; boton.setAttribute("aria-label", "Abrir el chat con OlivIA, asistente de Selfie Beauty");
  var globo = el("div", "oc-globo", "¿Te ayudo con precios u horarios? 💬"); globo.hidden = true;
  var panel = el("section", "oc-panel"); panel.hidden = true; panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Chat con OlivIA");
  panel.innerHTML =
    '<header><div><b>OlivIA</b><small>Asistente con IA de Selfie Beauty</small></div><button type="button" class="oc-x" aria-label="Cerrar el chat">×</button></header>' +
    '<div class="oc-log" aria-live="polite"></div>' +
    '<p class="oc-aviso">Soy una inteligencia artificial y puedo equivocarme. No escribas datos personales ni de salud.</p>' +
    '<form class="oc-form"><input type="text" maxlength="' + MAXC + '" placeholder="Escribe tu pregunta…" aria-label="Tu pregunta" autocomplete="off"><button type="submit" aria-label="Enviar">➤</button></form>';
  raiz.appendChild(panel); raiz.appendChild(globo); raiz.appendChild(boton); document.body.appendChild(raiz);
  var log = panel.querySelector(".oc-log"), form = panel.querySelector("form"), campo = form.querySelector("input");

  function pintar(rol, texto, cls) {
    var b = el("div", "oc-m oc-" + rol + (cls ? " " + cls : "")); b.textContent = texto; log.appendChild(b); log.scrollTop = log.scrollHeight; return b;
  }
  function enlaces() {
    var d = el("div", "oc-acciones",
      '<a href="/reservar/">Reservar cita</a><a href="https://wa.me/34954424813?text=Hola%2C%20quer%C3%ADa%20informaci%C3%B3n">WhatsApp</a>');
    log.appendChild(d); log.scrollTop = log.scrollHeight;
  }
  function abrir() {
    // Si estaba paseando, el chat se abre donde está ella
    var m = window.OliviaMascota && OliviaMascota.actual;
    if (m && m.anclar) { var d = m.anclar(), r = raiz.getBoundingClientRect(); colocar(r.left + d[0], r.top + d[1]); }
    abierto = true; panel.hidden = false; globo.hidden = true; raiz.classList.add("abierto");
    if (!log.children.length) { pintar("olivia", "¡Hola! Soy OlivIA 👋 Te cuento precios, horarios y tratamientos. ¿Qué necesitas?"); enlaces(); }
    setTimeout(function () { campo.focus(); }, 50);
  }
  function cerrar() { abierto = false; panel.hidden = true; raiz.classList.remove("abierto"); boton.focus(); }
  panel.querySelector(".oc-x").onclick = cerrar;
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && abierto) cerrar(); });

  form.onsubmit = function (e) {
    e.preventDefault();
    var t = campo.value.trim(); if (!t || ocupado) return;
    campo.value = ""; msgs.push({ rol: "usuaria", texto: t.slice(0, MAXC) }); pintar("usuaria", t);
    ocupado = true; var espera = pintar("olivia", "Escribiendo…", "oc-espera");
    fetch(API, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mensajes: msgs.slice(-8), idioma: window.IDIOMA || "es" }) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        var txt = x.ok && x.j.respuesta ? x.j.respuesta : (x.j.detail || "Ahora mismo no puedo contestar. Llámanos al 954 42 48 13.");
        espera.classList.remove("oc-espera"); espera.textContent = typeof txt === "string" ? txt : "Llámanos al 954 42 48 13.";
        msgs.push({ rol: "olivia", texto: espera.textContent.slice(0, MAXC) });
        if (x.j.tope || !x.ok) enlaces();
      })
      .catch(function () { espera.classList.remove("oc-espera"); espera.textContent = "No hay conexión. Llámanos al 954 42 48 13."; })
      .then(function () { ocupado = false; log.scrollTop = log.scrollHeight; });
  };

  // Mascota: adorno de temporada, paseo por la pantalla y juegos tras 1 minuto sin actividad
  if (window.OliviaMascota) OliviaMascota.crear({ host: boton, modo: "web", ocupada: function () { return abierto || !!arr; } });

  // Arrastrar (ratón o dedo); un toque corto abre el chat
  var arr = null, movido = false;
  function colocar(x, y) {
    var w = raiz.offsetWidth || 64, h = raiz.offsetHeight || 64;
    x = Math.max(8, Math.min(innerWidth - w - 8, x)); y = Math.max(8, Math.min(innerHeight - h - 8, y));
    raiz.style.left = x + "px"; raiz.style.top = y + "px"; raiz.style.right = "auto"; raiz.style.bottom = "auto"; return [x, y];
  }
  try { var g = JSON.parse(localStorage.getItem(POS) || "null"); if (g) colocar(g[0], g[1]); } catch (_) {}
  boton.addEventListener("pointerdown", function (e) {
    var r = raiz.getBoundingClientRect(); arr = { dx: e.clientX - r.left, dy: e.clientY - r.top, x: e.clientX, y: e.clientY }; movido = false;
    boton.setPointerCapture(e.pointerId);
  });
  boton.addEventListener("pointermove", function (e) {
    if (!arr) return;
    if (!movido && Math.hypot(e.clientX - arr.x, e.clientY - arr.y) < 6) return;
    movido = true; raiz.classList.add("arrastrando"); colocar(e.clientX - arr.dx, e.clientY - arr.dy);
  });
  function soltar() {
    if (!arr) return; raiz.classList.remove("arrastrando"); arr = null;
    if (movido) { try { localStorage.setItem(POS, JSON.stringify([parseFloat(raiz.style.left), parseFloat(raiz.style.top)])); } catch (_) {} }
  }
  boton.addEventListener("pointerup", soltar); boton.addEventListener("pointercancel", soltar);
  boton.addEventListener("click", function () { if (movido) { movido = false; return; } abierto ? cerrar() : abrir(); });
  addEventListener("resize", function () { if (raiz.style.left) colocar(parseFloat(raiz.style.left), parseFloat(raiz.style.top)); });

  // Saludo suave a los pocos segundos (una vez por visita)
  try {
    if (!sessionStorage.getItem("olivia-chat-saludo")) setTimeout(function () {
      if (!abierto) { globo.hidden = false; sessionStorage.setItem("olivia-chat-saludo", "1"); setTimeout(function () { globo.hidden = true; }, 9000); }
    }, 7000);
  } catch (_) {}
})();
