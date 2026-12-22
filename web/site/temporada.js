// Calendario de fondos y adornos de temporada: Navidad, rebajas, San Valentín, Semana Santa, Feria, Rocío, verano, otoño…
// Solo decoración (nieve, luces, farolillos, tonos de fondo): no toca colores de la app ni datos.
// Las fechas móviles (Semana Santa, Feria, Rocío) se calculan solas. El equipo puede cambiar fechas o apagar una
// temporada en Marketing › Calendario de fondos (se guarda en el servidor: /api/v1/publico/temporadas).
// Apagar el adorno en este dispositivo: botón de la barra (equipo) o ?temporada=off; ?temporada=on lo enciende y
// ?temporada=<id> (navidad, feria, rocio…) fuerza una temporada para probar.
(function () {
  "use strict";
  var CLAVE = "olivia-temporada", CACHE = "olivia-temporada-cal";

  // ---------- Fechas ----------
  function f(a, m, d) { return new Date(a, m - 1, d); }
  function iso(d) { return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); }
  function mas(d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n); }
  function pascua(y) {
    var a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4, g = Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3);
    var h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7;
    var m = Math.floor((a + 11 * h + 22 * l) / 451), mes = Math.floor((h + l - 7 * m + 114) / 31), dia = ((h + l - 7 * m + 114) % 31) + 1;
    return f(y, mes, dia);
  }
  function blackFriday(y) { var d = f(y, 11, 1); d = mas(d, (5 - d.getDay() + 7) % 7); return mas(d, 21); } // 4.º viernes de noviembre

  // Por orden de prioridad (la primera que coincide gana). Cada una: id, nombre y las fechas de ese año.
  var DEFS = [
    ["rocio", "El Rocío", function (y) { var p = mas(pascua(y), 49); return [mas(p, -7), mas(p, 1)]; }],           // semana anterior a Pentecostés y el lunes de la romería
    ["feria", "Feria de Sevilla", function (y) { var p = pascua(y); return [mas(p, 8), mas(p, 21)]; }],             // la semana previa y la Feria (lunes del alumbrado a domingo)
    ["semana-santa", "Semana Santa", function (y) { var p = pascua(y); return [mas(p, -7), p]; }],                  // Domingo de Ramos a Domingo de Resurrección
    ["blackfriday", "Black Friday", function (y) { var b = blackFriday(y); return [mas(b, -4), mas(b, 3)]; }],      // hasta el Cyber Monday
    ["rebajas-verano", "Rebajas de verano", function (y) { return [f(y, 7, 1), f(y, 7, 31)]; }],
    ["rebajas-invierno", "Rebajas de invierno", function (y) { return [f(y, 1, 7), f(y, 2, 6)]; }],
    ["san-valentin", "San Valentín", function (y) { return [f(y, 2, 7), f(y, 2, 14)]; }],
    ["navidad", "Navidad", function (y) { return [f(y, 12, 1), f(y + 1, 1, 6)]; }],
    ["verano", "Verano", function (y) { return [f(y, 6, 1), f(y, 9, 21)]; }],
    ["otono", "Otoño", function (y) { return [f(y, 9, 22), f(y, 11, 30)]; }],
    ["primavera", "Primavera", function (y) { return [f(y, 3, 20), f(y, 5, 31)]; }]
  ];

  var ov = {}; // cambios del equipo: {id: {activa:false, "2027":["2027-04-20","2027-04-26"]}}

  function ventanas(y, cambios) {
    cambios = cambios || ov;
    return DEFS.map(function (d) {
      var r = d[2](y), c = cambios[d[0]] || {}, p = c[String(y)];
      return { id: d[0], nombre: d[1], anio: y, desde: p ? p[0] : iso(r[0]), hasta: p ? p[1] : iso(r[1]), activa: c.activa !== false,
               defecto: [iso(r[0]), iso(r[1])] };
    });
  }
  function vigente(hoy, cambios) {
    var h = iso(hoy), y = hoy.getFullYear();
    for (var i = 0; i < DEFS.length; i++) {
      for (var k = y - 1; k <= y; k++) {
        var v = ventanas(k, cambios)[i];
        if (v.activa && h >= v.desde && h <= v.hasta) return v.id;
      }
    }
    return "";
  }

  // ---------- Temas ----------
  function svg(s) { return "url(\"data:image/svg+xml;utf8," + encodeURIComponent(s) + "\")"; }
  var HAT = svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 32"><path d="M6 27C8 12 17 4 30 3c-5 4-6 9-5 14l8 10z" fill="#d8232a"/><rect x="3" y="24" width="32" height="8" rx="4" fill="#fff"/><circle cx="31" cy="4" r="4" fill="#fff"/></svg>');
  var LAZO = svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><path d="M16 28C4 18 2 10 8 6c4-2 7 0 8 4 1-4 4-6 8-4 6 4 4 12-8 22z" fill="#d6336c"/></svg>');
  var CLAVEL = svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><g fill="#d8232a"><circle cx="16" cy="9" r="6"/><circle cx="9" cy="14" r="6"/><circle cx="23" cy="14" r="6"/><circle cx="12" cy="21" r="6"/><circle cx="20" cy="21" r="6"/></g><circle cx="16" cy="15" r="4" fill="#a8141b"/></svg>');
  function fondo(a, b, c) { // luz suave en dos esquinas
    return "radial-gradient(ellipse 70% 50% at 0% 0%," + a + ",transparent 70%),radial-gradient(ellipse 70% 50% at 100% 100%," + b + ",transparent 70%)" + (c ? "," + c : "");
  }
  var TEMAS = {
    "navidad": { icono: "❄", sim: ["❄"], col: ["#fff"], luces: "bombillas", adorno: HAT, fondo: fondo("rgba(120,170,225,.20)", "rgba(214,60,70,.12)") },
    "san-valentin": { icono: "♥", sim: ["♥"], col: ["#f4a0bd", "#e75480"], luces: "bombillas", lc: ["#e75480", "#f7a8c4", "#fff"], adorno: LAZO, fondo: fondo("rgba(244,160,189,.24)", "rgba(231,84,128,.12)") },
    "semana-santa": { icono: "✿", sim: ["✿"], col: ["#fff", "#efe3f7"], lento: true, fondo: fondo("rgba(110,70,150,.20)", "rgba(190,150,60,.12)") },
    "feria": { icono: "●", sim: ["●"], col: ["#e5393b", "#fff", "#2fa84f", "#f5b82e"], luces: "farolillos", adorno: CLAVEL, fondo: fondo("rgba(229,57,59,.16)", "rgba(245,184,46,.18)") },
    "rocio": { icono: "✿", sim: ["✿"], col: ["#f1c84b", "#fff", "#9bc37a"], lento: true, fondo: fondo("rgba(90,135,70,.20)", "rgba(214,180,120,.24)") },
    "verano": { icono: "☀", sim: ["●"], col: ["rgba(255,255,255,.85)", "rgba(120,210,235,.8)"], sube: true, fondo: fondo("rgba(255,200,60,.30)", "rgba(60,170,210,.16)") },
    "rebajas-verano": { icono: "%", sim: ["%"], col: ["#e5393b", "#f5b82e"], fondo: fondo("rgba(229,57,59,.14)", "rgba(245,184,46,.14)"), negrita: true },
    "rebajas-invierno": { icono: "%", sim: ["%"], col: ["#e5393b", "#7fb4e8"], fondo: fondo("rgba(229,57,59,.14)", "rgba(120,170,225,.16)"), negrita: true },
    "otono": { icono: "🍂", sim: ["🍂", "🍁"], col: null, fondo: fondo("rgba(214,130,40,.22)", "rgba(150,70,30,.12)") },
    "blackfriday": { icono: "■", sim: ["■", "◆"], col: ["#111", "#d4af37"], fondo: fondo("rgba(0,0,0,.20)", "rgba(212,175,55,.18)") },
    "primavera": { icono: "✿", sim: ["✿", "❀"], col: ["#f7b6cf", "#fff", "#c9e4a8"], lento: true, fondo: fondo("rgba(247,182,207,.22)", "rgba(150,200,110,.14)") }
  };
  var ALIAS = { navidad: "navidad", valentin: "san-valentin", semana: "semana-santa", otoño: "otono" };

  // ---------- Estado local ----------
  function guardado() { try { return localStorage.getItem(CLAVE) || ""; } catch (e) { return ""; } }
  function guardar(v) { try { if (v) localStorage.setItem(CLAVE, v); else localStorage.removeItem(CLAVE); } catch (e) {} }
  var param = new URLSearchParams(location.search).get("temporada");
  if (param === "off") guardar("off");
  else if (param === "on") guardar("");
  else if (param) { param = ALIAS[param] || param; if (TEMAS[param]) guardar("forzar:" + param); }

  try { ov = JSON.parse(localStorage.getItem(CACHE) || "{}") || {}; } catch (e) { ov = {}; }
  var apagada = guardado() === "off", css = false, nodos = [], actual = "", vista = ""; // vista: previsualización en memoria (no se guarda)

  function activa() {
    if (vista) return vista;
    var g = guardado();
    if (g.indexOf("forzar:") === 0) return g.slice(7);
    return vigente(new Date());
  }

  var ESTILO = "" +
    ".tp-capa,.tp-fondo{position:fixed;inset:0;pointer-events:none;overflow:hidden}" +
    ".tp-fondo{z-index:2147482990}.tp-capa{z-index:2147483000}" +
    ".tp-copo{position:absolute;top:-14px;animation:tp-cae linear infinite;will-change:transform;text-shadow:0 0 3px rgba(80,110,150,.45);line-height:1}" +
    ".tp-sube .tp-copo{top:auto;bottom:-14px;animation-name:tp-sube;text-shadow:none}" +
    ".tp-negrita .tp-copo{font-weight:800}" +
    "@keyframes tp-cae{to{transform:translate3d(var(--dx),108vh,0) rotate(360deg)}}" +
    "@keyframes tp-sube{to{transform:translate3d(var(--dx),-108vh,0)}}" +
    ".tp-luces{position:fixed;top:0;left:0;right:0;height:30px;pointer-events:none;z-index:2147483001;display:flex;justify-content:space-around;overflow:hidden}" +
    ".tp-luces:before{content:'';position:absolute;left:0;right:0;top:3px;height:2px;background:#4a5a4a;opacity:.55}" +
    ".tp-luz{width:9px;height:13px;margin-top:3px;border-radius:50% 50% 55% 55%;position:relative;animation:tp-brilla 1.8s ease-in-out infinite}" +
    ".tp-faro{width:13px;height:19px;margin-top:3px;border-radius:45% 45% 40% 40%;position:relative;animation:tp-mece 3.2s ease-in-out infinite;transform-origin:50% -3px;box-shadow:0 0 8px rgba(255,190,60,.55)}" +
    ".tp-faro:before{content:'';position:absolute;left:50%;top:-4px;width:1px;height:4px;background:#555}" +
    "@keyframes tp-brilla{50%{opacity:.45;filter:saturate(.6)}}" +
    "@keyframes tp-mece{50%{transform:rotate(7deg)}}" +
    ".tp-gorro{position:relative;display:inline-block}" +
    ".tp-gorro>img{display:block}" +
    ".tp-gorro:after{content:'';position:absolute;left:-6%;top:-45%;width:34%;min-width:22px;aspect-ratio:40/32;max-width:48px;background:var(--tp-adorno) center/contain no-repeat;transform:rotate(-14deg)}" +
    ".tp-boton{background:none;border:1px solid rgba(255,255,255,.35);color:inherit;border-radius:999px;padding:.15rem .55rem;font:inherit;font-size:.8rem;cursor:pointer;margin-right:.5rem}" +
    ".tp-boton[aria-pressed=false]{opacity:.65}" +
    "body.tp-off .tp-capa,body.tp-off .tp-fondo,body.tp-off .tp-luces{display:none}" +
    "body.tp-off .tp-gorro:after{display:none}" +
    "@media (prefers-reduced-motion:reduce){.tp-copo,.tp-luz,.tp-faro{animation:none}.tp-capa{display:none}}";

  function desmontar() {
    nodos.forEach(function (n) { if (n.parentNode) n.parentNode.removeChild(n); });
    nodos = [];
    var w = document.querySelectorAll(".tp-gorro");
    Array.prototype.forEach.call(w, function (el) {
      if (el.tagName === "SPAN" && el.firstChild && el.firstChild.tagName === "IMG") { el.parentNode.insertBefore(el.firstChild, el); el.parentNode.removeChild(el); }
      else el.classList.remove("tp-gorro");
    });
  }
  function nodo(tag, cls) { var e = document.createElement(tag); if (cls) e.className = cls; e.setAttribute("aria-hidden", "true"); nodos.push(e); return e; }

  function avisar() { try { window.dispatchEvent(new CustomEvent("olivia-temporada")); } catch (e) {} }
  function montar() {
    montar1();
    avisar();
  }
  function montar1() {
    desmontar();
    actual = activa();
    var t = TEMAS[actual];
    if (!t || !document.body) return;
    if (!css) { var st = document.createElement("style"); st.textContent = ESTILO; document.head.appendChild(st); css = true; }
    document.documentElement.style.setProperty("--tp-adorno", t.adorno || "none");
    document.body.classList.toggle("tp-off", apagada && !vista);

    var bg = nodo("div", "tp-fondo"); bg.style.background = t.fondo; document.body.appendChild(bg);

    var capa = nodo("div", "tp-capa" + (t.sube ? " tp-sube" : "") + (t.negrita ? " tp-negrita" : ""));
    var n = t.lento ? 18 : 28;
    for (var i = 0; i < n; i++) {
      var c = document.createElement("span"); c.className = "tp-copo"; c.textContent = t.sim[i % t.sim.length];
      c.style.left = (Math.random() * 100).toFixed(1) + "%";
      c.style.fontSize = (9 + Math.random() * 12).toFixed(0) + "px";
      c.style.animationDuration = ((t.lento ? 14 : 9) + Math.random() * 9).toFixed(1) + "s";
      c.style.animationDelay = (-Math.random() * 18).toFixed(1) + "s";
      c.style.opacity = (0.6 + Math.random() * 0.4).toFixed(2);
      c.style.setProperty("--dx", ((Math.random() - 0.5) * 120).toFixed(0) + "px");
      if (t.col) c.style.color = t.col[i % t.col.length];
      capa.appendChild(c);
    }
    document.body.appendChild(capa);

    if (t.luces) {
      var luces = nodo("div", "tp-luces");
      var colores = t.lc || (t.luces === "farolillos" ? ["#e5393b", "#fff", "#2fa84f"] : ["#e5393b", "#f5b82e", "#2fa84f", "#2f7fe0"]);
      var cuantas = Math.max(14, Math.round(window.innerWidth / (t.luces === "farolillos" ? 46 : 38)));
      for (var j = 0; j < cuantas; j++) {
        var l = document.createElement("span"), col = colores[j % colores.length];
        l.className = t.luces === "farolillos" ? "tp-faro" : "tp-luz";
        if (t.luces === "farolillos") {
          l.style.background = "repeating-linear-gradient(90deg," + col + " 0 3px,#fff8e8 3px 6px)";
          l.style.animationDelay = (-(j % 5) * 0.6).toFixed(2) + "s";
        } else {
          l.style.background = col; l.style.boxShadow = "0 0 7px " + col;
          l.style.animationDelay = (-(j % 4) * 0.45).toFixed(2) + "s";
        }
        luces.appendChild(l);
      }
      document.body.appendChild(luces);
    }

    if (t.adorno) { // gorro / lazo / clavel sobre el logo
      Array.prototype.forEach.call(document.querySelectorAll(".marca, img.logo, .nav .logo img, .cabecera .logo"), function (el) {
        if (el.classList.contains("tp-gorro") || (el.parentNode && el.parentNode.classList && el.parentNode.classList.contains("tp-gorro"))) return;
        if (el.tagName === "IMG") {
          var w = document.createElement("span"); w.className = "tp-gorro";
          el.parentNode.insertBefore(w, el); w.appendChild(el);
        } else el.classList.add("tp-gorro");
      });
    }

    var salir = document.getElementById("salir"); // interruptor (solo en la app del equipo)
    if (salir && salir.parentNode) {
      var b = nodo("button", "tp-boton"); b.removeAttribute("aria-hidden"); b.type = "button"; b.id = "tp-boton";
      var pinta = function () {
        b.setAttribute("aria-pressed", apagada ? "false" : "true");
        b.textContent = t.icono + " " + (apagada ? "Adorno apagado" : "Adorno");
        b.title = (apagada ? "Encender" : "Apagar") + " el adorno de temporada en este dispositivo";
      };
      b.addEventListener("click", function () {
        apagada = !apagada; guardar(apagada ? "off" : ""); document.body.classList.toggle("tp-off", apagada); pinta(); avisar();
      });
      pinta(); salir.parentNode.insertBefore(b, salir);
    }
  }

  // ---------- Cambios del equipo (servidor) ----------
  function traer() {
    if (!window.fetch) return;
    fetch("/api/v1/publico/temporadas", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || typeof d !== "object") return;
        var nuevo = JSON.stringify(d);
        try { localStorage.setItem(CACHE, nuevo); } catch (e) {}
        if (nuevo !== JSON.stringify(ov)) { ov = d; montar(); }
      }).catch(function () {});
  }

  window.OliviaTemporadas = {
    ventanas: ventanas, vigente: vigente,
    // Tema activo ahora mismo (para la mascota): {id, icono, sim, col} o null si no hay o está apagado en este dispositivo
    tema: function () { var t = TEMAS[actual]; return !t || (apagada && !vista) ? null : { id: actual, icono: t.icono, sim: t.sim, col: t.col }; },
    // Previsualiza una temporada en este dispositivo (sin guardar; se quita al recargar). ver("") la quita.
    ver: function (id) { vista = id && TEMAS[id] ? id : ""; montar(); return vista; },
    viendo: function () { return vista; },
    temas: function () { return Object.keys(TEMAS); },
    cambios: function () { return JSON.parse(JSON.stringify(ov)); },
    fijar: function (c) { ov = c || {}; try { localStorage.setItem(CACHE, JSON.stringify(ov)); } catch (e) {} montar(); }
  };

  function iniciar() { montar(); traer(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar); else iniciar();
})();
