// Capa decorativa de temporada (Navidad, San Valentín…). Solo adorno: no toca colores ni datos.
// Automática por fechas. Se apaga en este dispositivo con el botón de la barra (equipo) o con ?temporada=off;
// ?temporada=on la vuelve a encender y ?temporada=navidad|valentin la fuerza (para probar).
(function () {
  "use strict";
  var CLAVE = "olivia-temporada";
  // [nombre, mes inicio, día inicio, mes fin, día fin]; admite tramos que cruzan el año.
  var TEMPORADAS = [
    ["navidad", 12, 1, 1, 6],
    ["valentin", 2, 7, 2, 14]
  ];

  function ahora() { return new Date(); }
  function dentro(t, d) {
    var a = t[1] * 100 + t[2], b = t[3] * 100 + t[4], x = (d.getMonth() + 1) * 100 + d.getDate();
    return a <= b ? (x >= a && x <= b) : (x >= a || x <= b);
  }
  function guardado() { try { return localStorage.getItem(CLAVE) || ""; } catch (e) { return ""; } }
  function guardar(v) { try { if (v) localStorage.setItem(CLAVE, v); else localStorage.removeItem(CLAVE); } catch (e) {} }

  var param = new URLSearchParams(location.search).get("temporada");
  if (param === "off") guardar("off");
  else if (param === "on") guardar("");
  else if (param === "navidad" || param === "valentin") guardar("forzar:" + param);

  var forzada = (guardado().indexOf("forzar:") === 0) ? guardado().slice(7) : "";
  var activa = forzada;
  if (!activa) {
    var d = ahora();
    for (var i = 0; i < TEMPORADAS.length; i++) if (dentro(TEMPORADAS[i], d)) { activa = TEMPORADAS[i][0]; break; }
  }
  if (!activa) return; // fuera de temporada: no se carga nada
  var apagada = guardado() === "off";

  var HAT = "url(\"data:image/svg+xml;utf8," + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 32"><path d="M6 27C8 12 17 4 30 3c-5 4-6 9-5 14l8 10z" fill="#d8232a"/><rect x="3" y="24" width="32" height="8" rx="4" fill="#fff"/><circle cx="31" cy="4" r="4" fill="#fff"/></svg>') + "\")";
  var LAZO = "url(\"data:image/svg+xml;utf8," + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><path d="M16 28C4 18 2 10 8 6c4-2 7 0 8 4 1-4 4-6 8-4 6 4 4 12-8 22z" fill="#d6336c"/></svg>') + "\")";

  var css = "" +
    ".tp-capa{position:fixed;inset:0;pointer-events:none;z-index:2147483000;overflow:hidden}" +
    ".tp-copo{position:absolute;top:-12px;color:#fff;text-shadow:0 0 3px rgba(80,110,150,.55);animation:tp-cae linear infinite;will-change:transform}" +
    "@keyframes tp-cae{to{transform:translate3d(var(--dx),105vh,0) rotate(360deg)}}" +
    ".tp-luces{position:fixed;top:0;left:0;right:0;height:26px;pointer-events:none;z-index:2147483001;display:flex;justify-content:space-around;overflow:hidden}" +
    ".tp-luces:before{content:'';position:absolute;left:0;right:0;top:3px;height:2px;background:#4a5a4a;opacity:.55}" +
    ".tp-luz{width:9px;height:13px;margin-top:3px;border-radius:50% 50% 55% 55%;position:relative;animation:tp-brilla 1.8s ease-in-out infinite}" +
    "@keyframes tp-brilla{50%{opacity:.45;filter:saturate(.6)}}" +
    ".tp-gorro{position:relative;display:inline-block}" +
    ".tp-gorro>img{display:block}" +
    ".tp-gorro:after{content:'';position:absolute;left:-6%;top:-45%;width:34%;min-width:22px;aspect-ratio:40/32;max-width:48px;background:var(--tp-adorno) center/contain no-repeat;transform:rotate(-14deg)}" +
    ".tp-boton{background:none;border:1px solid rgba(255,255,255,.35);color:inherit;border-radius:999px;padding:.15rem .55rem;font:inherit;font-size:.8rem;cursor:pointer;margin-right:.5rem}" +
    ".tp-boton[aria-pressed=false]{opacity:.65}" +
    "body.tp-off .tp-capa,body.tp-off .tp-luces{display:none}" +
    "body.tp-off .tp-gorro:after{display:none}" +
    "@media (prefers-reduced-motion:reduce){.tp-copo,.tp-luz{animation:none}.tp-capa{display:none}}";

  function montar() {
    var st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
    document.documentElement.style.setProperty("--tp-adorno", activa === "valentin" ? LAZO : HAT);
    document.body.classList.toggle("tp-off", apagada);

    var capa = document.createElement("div"); capa.className = "tp-capa"; capa.setAttribute("aria-hidden", "true");
    var n = 28, simbolo = activa === "valentin" ? "♥" : "❄";
    for (var i = 0; i < n; i++) {
      var c = document.createElement("span"); c.className = "tp-copo"; c.textContent = simbolo;
      c.style.left = (Math.random() * 100).toFixed(1) + "%";
      c.style.fontSize = (8 + Math.random() * 12).toFixed(0) + "px";
      c.style.animationDuration = (9 + Math.random() * 9).toFixed(1) + "s";
      c.style.animationDelay = (-Math.random() * 18).toFixed(1) + "s";
      c.style.opacity = (0.55 + Math.random() * 0.4).toFixed(2);
      c.style.setProperty("--dx", ((Math.random() - 0.5) * 120).toFixed(0) + "px");
      if (activa === "valentin") c.style.color = "#f4a0bd";
      capa.appendChild(c);
    }
    document.body.appendChild(capa);

    var luces = document.createElement("div"); luces.className = "tp-luces"; luces.setAttribute("aria-hidden", "true");
    var colores = activa === "valentin" ? ["#e75480", "#f7a8c4", "#fff"] : ["#e5393b", "#f5b82e", "#2fa84f", "#2f7fe0"];
    var cuantas = Math.max(14, Math.round(window.innerWidth / 38));
    for (var j = 0; j < cuantas; j++) {
      var l = document.createElement("span"); l.className = "tp-luz";
      var col = colores[j % colores.length];
      l.style.background = col; l.style.boxShadow = "0 0 7px " + col;
      l.style.animationDelay = (-(j % 4) * 0.45).toFixed(2) + "s";
      luces.appendChild(l);
    }
    document.body.appendChild(luces);

    // Gorro / lazo sobre el logo
    var objetivos = document.querySelectorAll(".marca, img.logo, .nav .logo img, .cabecera .logo");
    Array.prototype.forEach.call(objetivos, function (el) {
      if (el.classList.contains("tp-gorro") || (el.parentNode && el.parentNode.classList && el.parentNode.classList.contains("tp-gorro"))) return;
      if (el.tagName === "IMG") {
        var w = document.createElement("span"); w.className = "tp-gorro";
        el.parentNode.insertBefore(w, el); w.appendChild(el);
      } else el.classList.add("tp-gorro");
    });

    // Interruptor (solo en la app del equipo)
    var salir = document.getElementById("salir");
    if (salir && salir.parentNode) {
      var b = document.createElement("button"); b.type = "button"; b.className = "tp-boton"; b.id = "tp-boton";
      var pinta = function () {
        b.setAttribute("aria-pressed", apagada ? "false" : "true");
        b.textContent = (activa === "valentin" ? "♥ " : "❄ ") + (apagada ? "Adorno apagado" : "Adorno");
        b.title = (apagada ? "Encender" : "Apagar") + " el adorno de temporada en este dispositivo";
      };
      b.addEventListener("click", function () {
        apagada = !apagada; guardar(apagada ? "off" : ""); document.body.classList.toggle("tp-off", apagada); pinta();
      });
      pinta(); salir.parentNode.insertBefore(b, salir);
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", montar); else montar();
})();
