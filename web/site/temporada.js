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
    "navidad": { icono: "❄", sim: ["❄", "❅"], col: ["#fff"], luces: "bombillas", adorno: HAT, fondo: fondo("rgba(120,170,225,.20)", "rgba(214,60,70,.12)") },
    "san-valentin": { icono: "♥", sim: ["♥"], col: ["#f4a0bd", "#e75480"], luces: "bombillas", lc: ["#e75480", "#f7a8c4", "#fff"], adorno: LAZO, fondo: fondo("rgba(244,160,189,.24)", "rgba(231,84,128,.12)") },
    "semana-santa": { icono: "✿", sim: ["✿"], col: ["#fff", "#efe3f7"], lento: true, humo: true, fondo: fondo("rgba(110,70,150,.20)", "rgba(190,150,60,.12)") },
    "feria": { icono: "●", sim: ["●", "●", "🌺"], col: ["#e5393b", "#fff", "#2fa84f", "#f5b82e"], luces: "farolillos", adorno: CLAVEL, fondo: fondo("rgba(229,57,59,.16)", "rgba(245,184,46,.18)") },
    "rocio": { icono: "✿", sim: ["🌼", "✿", "🌺", "✿"], col: ["#f1c84b", "#fff", "#9bc37a"], lento: true, fondo: fondo("rgba(90,135,70,.20)", "rgba(214,180,120,.24)") },
    "verano": { icono: "☀", sim: ["●"], col: ["rgba(255,255,255,.85)", "rgba(120,210,235,.8)"], sube: true, fondo: fondo("rgba(255,200,60,.30)", "rgba(60,170,210,.16)") },
    "rebajas-verano": { icono: "%", sim: ["%", "🏷️"], col: ["#e5393b", "#f5b82e"], luces: "banderines", fondo: fondo("rgba(229,57,59,.14)", "rgba(245,184,46,.14)"), negrita: true },
    "rebajas-invierno": { icono: "%", sim: ["%", "🏷️"], col: ["#e5393b", "#7fb4e8"], luces: "banderines", fondo: fondo("rgba(229,57,59,.14)", "rgba(120,170,225,.16)"), negrita: true },
    "otono": { icono: "🍂", sim: ["🍂", "🍁"], col: null, fondo: fondo("rgba(214,130,40,.22)", "rgba(150,70,30,.12)") },
    "blackfriday": { icono: "■", sim: ["■", "🏷️", "◆", "🛍️"], col: ["#111", "#d4af37"], fondo: fondo("rgba(0,0,0,.20)", "rgba(212,175,55,.18)") },
    "primavera": { icono: "✿", sim: ["✿", "❀"], col: ["#f7b6cf", "#fff", "#c9e4a8"], lento: true, fondo: fondo("rgba(247,182,207,.22)", "rgba(150,200,110,.14)") }
  };
  var ALIAS = { navidad: "navidad", valentin: "san-valentin", semana: "semana-santa", otoño: "otono" };

  // ---------- Escenas (ilustraciones propias, tamaño 1200×120, se repiten en horizontal) ----------
  function R(x, y, w, h, c, extra) { return '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" fill="' + c + '"' + (extra || "") + '/>'; }
  function C(x, y, r, c, extra) { return '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + c + '"' + (extra || "") + '/>'; }
  function E(x, y, rx, ry, c, extra) { return '<ellipse cx="' + x + '" cy="' + y + '" rx="' + rx + '" ry="' + ry + '" fill="' + c + '"' + (extra || "") + '/>'; }
  function P(d, c, extra) { return '<path d="' + d + '" fill="' + c + '"' + (extra || "") + '/>'; }
  function L(x1, y1, x2, y2, c, w) { return '<line x1="' + x1 + '" y1="' + y1 + '" x2="' + x2 + '" y2="' + y2 + '" stroke="' + c + '" stroke-width="' + (w || 2) + '" stroke-linecap="round"/>'; }
  function flor(x, y, r, c, centro) { x = +x; y = +y; var s = ""; for (var i = 0; i < 5; i++) { var a = i * 1.2566; s += C((x + Math.cos(a) * r).toFixed(1), (y + Math.sin(a) * r).toFixed(1), r * 0.8, c); } return s + C(x, y, r * 0.6, centro || "#f7c93c"); }
  function corazon(x, y, s, c) { return P("M" + x + " " + (y + s * 0.9) + "C" + (x - s * 1.5) + " " + (y + s * 0.1) + " " + (x - s * 0.8) + " " + (y - s) + " " + x + " " + (y - s * 0.3) + "C" + (x + s * 0.8) + " " + (y - s) + " " + (x + s * 1.5) + " " + (y + s * 0.1) + " " + x + " " + (y + s * 0.9) + "Z", c); }
  // Volante de flamenca (borde con festón y lunares) que ocupa y 100‑120
  function volante(c, lunar) { var s = R(0, 104, 1200, 16, c); for (var x = 0; x < 1200; x += 40) { s += C(x + 20, 104, 20, c) + C(x + 20, 108, 2.6, lunar) + C(x + 9, 114, 2.6, lunar) + C(x + 31, 114, 2.6, lunar); } return s; }
  function pino(x, h) { return R(x - 2, 100 - h, 4, h, "#6b4a2a") + E(x, 100 - h, 34, 11, "#3f7a3a") + E(x - 14, 100 - h + 7, 20, 8, "#4d8f47") + E(x + 16, 100 - h + 6, 18, 7, "#356b34"); }
  function carreta(x) {
    var rueda = function (cx) { var s = C(cx, 90, 15, "none", ' stroke="#5a3a1a" stroke-width="3.5"') + C(cx, 90, 3, "#5a3a1a"); for (var i = 0; i < 4; i++) { var a = i * 0.785; s += L((cx - Math.cos(a) * 14).toFixed(1), (90 - Math.sin(a) * 14).toFixed(1), (cx + Math.cos(a) * 14).toFixed(1), (90 + Math.sin(a) * 14).toFixed(1), "#5a3a1a", 1.6); } return s; };
    var s = L(x + 40, 84, x + 96, 88, "#6b4a2a", 3.5) + P("M" + (x - 42) + " 80Q" + x + " 14 " + (x + 42) + " 80Z", "#fffaf0", ' stroke="#cdbb8a" stroke-width="1.5"');
    for (var i = -3; i <= 3; i++) s += L(x + i * 10, 76 - (3 - Math.abs(i)) * 1, x + i * 11, 80 - Math.round((1 - Math.abs(i) / 4) * 48), "#e6d9b4", 1.2);
    for (var k = 0; k < 7; k++) { var a = Math.PI * (0.12 + k * 0.126); s += flor((x - Math.cos(a) * 42).toFixed(1), (80 - Math.sin(a) * 60).toFixed(1), 3, k % 2 ? "#d8232a" : "#f7c93c", "#fff"); }
    return s + R(x - 46, 78, 92, 9, "#8a5a2b") + R(x - 46, 78, 92, 2.5, "#b9824a") + rueda(x - 22) + rueda(x + 24) + L(x + 46, 80, x + 46, 60, "#6b4a2a", 2) + P("M" + (x + 46) + " 60l14 4-14 5z", "#1f6fb5");
  }
  function caseta(x, c1) {
    var s = R(x, 52, 112, 52, "#fff7e6") + R(x + 40, 66, 32, 38, "#3b2a24") + R(x + 8, 62, 22, 18, "#9fd3e6") + R(x + 82, 62, 22, 18, "#9fd3e6");
    for (var i = 0; i < 7; i++) s += R(x + i * 16, 40, 16, 22, i % 2 ? "#fff" : c1) + C(x + i * 16 + 8, 62, 8, i % 2 ? "#fff" : c1);
    return s + P("M" + (x - 4) + " 40L" + (x + 56) + " 24 " + (x + 116) + " 40Z", c1) + L(x + 20, 52, x + 20, 62, "#555", 1) + C(x + 20, 66, 5, "#f5b82e") + C(x + 92, 66, 5, "#e5393b");
  }
  function nazareno(x, c, vela) {
    var s = P("M" + (x - 16) + " 104L" + (x - 11) + " 56Q" + x + " 50 " + (x + 11) + " 56L" + (x + 16) + " 104Z", c) + P("M" + x + " 6L" + (x - 10) + " 56L" + (x + 10) + " 56Z", c) + R(x - 12, 62, 24, 4, "#f3e2b3") + C(x - 3.5, 42, 1.8, "#fff") + C(x + 3.5, 42, 1.8, "#fff") + P("M" + (x - 10) + " 56Q" + x + " 60 " + (x + 10) + " 56L" + (x + 11) + " 52Q" + x + " 55 " + (x - 11) + " 52Z", "rgba(255,255,255,.18)");
    if (vela) s += R(x + 18, 70, 4, 30, "#fff4d6") + E(x + 20, 66, 3.2, 5.5, "#ffb81c") + E(x + 20, 66.5, 1.6, 3, "#fff3a0");
    return s;
  }
  function abeto(x, h, luces) {
    var s = R(x - 4, 96, 8, 8, "#6b4a2a") + P("M" + x + " " + (96 - h) + "L" + (x - h * 0.34) + " " + (96 - h * 0.45) + "L" + (x + h * 0.34) + " " + (96 - h * 0.45) + "Z", "#2d7a46") + P("M" + x + " " + (96 - h * 0.78) + "L" + (x - h * 0.42) + " " + (96 - h * 0.2) + "L" + (x + h * 0.42) + " " + (96 - h * 0.2) + "Z", "#2a7142") + P("M" + x + " " + (96 - h * 0.52) + "L" + (x - h * 0.5) + " 96L" + (x + h * 0.5) + " 96Z", "#25683d") + P("M" + x + " " + (96 - h - 4) + "l3 7 7 1-5 5 1 7-6-4-6 4 1-7-5-5 7-1z", "#f7c93c");
    var col = ["#e5393b", "#f5b82e", "#2f7fe0", "#fff"];
    for (var i = 0; i < 7; i++) s += C(x + ((i * 37) % 31 - 15) * h / 110, 96 - h * (0.12 + i * 0.11), 2.8, col[i % 4]);
    return s;
  }
  function regalo(x, y, w, c, cinta) { return R(x, y, w, w, c) + R(x + w / 2 - 2.5, y, 5, w, cinta) + R(x, y + w / 2 - 2.5, w, 5, cinta) + P("M" + (x + w / 2) + " " + y + "q-9-11-12-3 0 3 12 0 12-3-12-8 0 3z", cinta); }
  function bolsa(x, h, c, asa) { return R(x, 100 - h, h * 0.8, h, c) + P("M" + (x + h * 0.22) + " " + (100 - h) + "q" + (h * 0.18) + " -" + (h * 0.3) + " " + (h * 0.36) + " 0", "none", ' stroke="' + asa + '" stroke-width="3"') + '<text x="' + (x + h * 0.4) + '" y="' + (100 - h * 0.35) + '" font-size="' + (h * 0.45) + '" font-weight="800" text-anchor="middle" fill="' + asa + '" font-family="Arial,sans-serif">%</text>'; }
  function etiqueta(x, y, c, hueco) { return P("M" + x + " " + y + "l22 0 10 12-10 12-22 0z", c) + C(x + 5, y + 12, 2.6, hueco); }
  function palmera(x) {
    var s = P("M" + (x - 4) + " 104Q" + (x + 8) + " 70 " + (x + 2) + " 38L" + (x + 8) + " 38Q" + (x + 16) + " 72 " + (x + 6) + " 104Z", "#8a5a2b");
    var fr = [[-46, 28], [-30, 14], [-6, 8], [24, 12], [46, 26], [-40, 46], [40, 44]];
    fr.forEach(function (f) { s += P("M" + (x + 5) + " 38Q" + (x + 5 + f[0] / 2) + " " + (f[1] - 10) + " " + (x + 5 + f[0]) + " " + (f[1] + 12) + "Q" + (x + 5 + f[0] / 2) + " " + (f[1] + 2) + " " + (x + 5) + " 42Z", "#2f9e5a"); });
    return s + C(x + 3, 42, 4, "#6b4a2a") + C(x + 10, 43, 4, "#6b4a2a");
  }
  function arbolOtono(x) { return R(x - 5, 56, 10, 48, "#6b4a2a") + C(x, 44, 26, "#e07b2a") + C(x - 20, 56, 18, "#c8481e") + C(x + 20, 56, 18, "#f0b429") + C(x + 6, 30, 16, "#d9631f"); }
  function tulipan(x, c) { return L(x, 104, x, 82, "#3f8f45", 2.5) + P("M" + (x - 6) + " 82Q" + (x - 6) + " 68 " + x + " 66Q" + (x + 6) + " 68 " + (x + 6) + " 82Q" + x + " 87 " + (x - 6) + " 82Z", c) + P("M" + x + " 98q-12-4-14-12 10 2 14 12z", "#3f8f45"); }
  function mariposa(x, y, c) { return E(x - 5, y, 6, 4.5, c, ' transform="rotate(-25 ' + (x - 5) + " " + y + ')"') + E(x + 5, y, 6, 4.5, c, ' transform="rotate(25 ' + (x + 5) + " " + y + ')"') + R(x - 0.8, y - 4, 1.6, 8, "#4a3a3a"); }

  var ESCENAS = {
    "rocio": function () {
      var s = E(600, 106, 640, 14, "#e9d39a") + E(270, 99, 90, 5, "#a8d8d0") + E(900, 99, 110, 5, "#a8d8d0");
      [70, 250, 470, 960, 1120].forEach(function (x, i) { s += pino(x, 40 + (i % 3) * 8); });
      s += carreta(690);
      [150, 360, 560, 820, 1040].forEach(function (x, i) { s += flor(x, 96, 4, ["#f7c93c", "#fff", "#d8232a", "#f7c93c", "#fff"][i]) + L(x, 100, x, 104, "#3f8f45", 2); });
      return s + volante("#d8232a", "#fff");
    },
    "feria": function () {
      var s = R(0, 98, 1200, 14, "#e8c26a"), cs = ["#d8232a", "#2fa84f", "#f5b82e", "#d8232a", "#2f7fe0", "#2fa84f", "#d8232a", "#f5b82e"];
      for (var i = 0; i < 8; i++) s += caseta(8 + i * 150, cs[i]);
      for (var j = 0; j < 8; j++) s += L(8 + j * 150 + 56, 24, 8 + j * 150 + 80, 8, "#777", 1) + C(8 + j * 150 + 80, 12, 4, "#f5b82e");
      return s + volante("#d8232a", "#fff");
    },
    "semana-santa": function () {
      var s = E(600, 108, 660, 10, "#3a2349"), cols = ["#5b2a86", "#f4ecdf", "#2a1a33", "#5b2a86", "#f4ecdf", "#2a1a33"];
      for (var i = 0; i < 12; i++) s += nazareno(40 + i * 100, cols[i % 6], i % 2 === 0);
      for (var k = 0; k < 14; k++) s += flor(20 + k * 86, 104, 3.2, "#fff", "#f3e2b3");
      return s;
    },
    "navidad": function () {
      var s = P("M0 104Q150 82 330 98T700 96T1040 94T1200 100V120H0Z", "#fff") + P("M0 112Q250 100 520 110T1200 106V120H0Z", "#e8f1fb");
      [70, 260, 520, 880, 1100].forEach(function (x, i) { s += abeto(x, 64 + (i % 3) * 10); });
      s += regalo(330, 82, 18, "#d8232a", "#f7c93c") + regalo(352, 88, 12, "#2f7fe0", "#fff") + regalo(600, 84, 16, "#2fa84f", "#d8232a") + regalo(1005, 80, 20, "#f5b82e", "#d8232a");
      return s + C(700, 90, 12, "#fff", ' stroke="#cfd8e3"') + C(700, 70, 9, "#fff", ' stroke="#cfd8e3"') + C(700, 54, 7, "#fff", ' stroke="#cfd8e3"') + C(697, 52, 1.2, "#222") + C(703, 52, 1.2, "#222") + P("M700 55l9 2-9 2z", "#f08a24") + R(690, 40, 20, 3, "#222") + R(693, 30, 14, 11, "#222") + R(690, 62, 20, 4, "#d8232a");
    },
    "san-valentin": function () {
      var s = "", c = ["#e75480", "#f4a0bd", "#d8232a", "#ff8fb1"];
      for (var i = 0; i < 13; i++) { var x = 40 + i * 92, y = 40 + (i % 3) * 14; s += L(x, y + 26, x + (i % 2 ? 5 : -5), 112, "#c98a9a", 1) + corazon(x, y, 14, c[i % 4]); }
      return s + R(0, 112, 1200, 8, "#f6d4de");
    },
    "verano": function () {
      var s = P("M0 96Q60 86 120 96T240 96T360 96T480 96T600 96T720 96T840 96T960 96T1080 96T1200 96V120H0Z", "#4fb6d6") + P("M0 108Q60 100 120 108T240 108T360 108T480 108T600 108T720 108T840 108T960 108T1080 108T1200 108V120H0Z", "#37a3c7");
      s += E(150, 108, 190, 12, "#f3d9a0") + palmera(130) + C(1090, 36, 20, "#ffc83d") + E(300, 106, 40, 7, "#f3d9a0");
      for (var i = 0; i < 8; i++) { var a = i * 0.785; s += L((1090 + Math.cos(a) * 25).toFixed(1), (36 + Math.sin(a) * 25).toFixed(1), (1090 + Math.cos(a) * 34).toFixed(1), (36 + Math.sin(a) * 34).toFixed(1), "#ffc83d", 3); }
      s += L(320, 104, 322, 62, "#7a5a3a", 3) + P("M290 66Q322 34 354 66Z", "#e5393b") + P("M306 66Q322 40 322 40Q322 66 322 66Z", "#fff") + P("M322 40Q338 46 354 66L322 66Z", "#fff");
      return s + P("M720 100l60 0-8 14-44 0z", "#8a5a2b") + L(750, 100, 750, 52, "#6b4a2a", 2.5) + P("M752 54L752 96 790 96Z", "#fff") + P("M748 60L748 96 720 96Z", "#ffd54a");
    },
    "otono": function () {
      var s = E(600, 108, 640, 12, "#c27a2c") + arbolOtono(150) + arbolOtono(1020) + arbolOtono(620);
      [380, 410, 800, 840].forEach(function (x, i) { var r = i % 2 ? 9 : 13; s += E(x, 98, r, r * 0.8, "#f08a24") + R(x - 1.5, 98 - r * 0.8 - 4, 3, 5, "#3f6b2a"); });
      [520, 940].forEach(function (x) { s += R(x - 2.5, 94, 5, 10, "#f4ecdf") + E(x, 94, 10, 6, "#c8481e") + C(x - 3, 92, 1.6, "#fff") + C(x + 3, 93, 1.4, "#fff"); });
      for (var i = 0; i < 30; i++) s += E(10 + i * 40, 104 + (i % 3) * 2, 6, 3, ["#e07b2a", "#c8481e", "#f0b429"][i % 3]);
      return s;
    },
    "blackfriday": function () {
      var s = "";
      for (var i = 0; i < 15; i++) s += P("M" + (i * 80) + " 108l40 0-14 12-40 0z", i % 2 ? "#111" : "#d4af37");
      [60, 190, 330, 480, 640, 800, 960, 1100].forEach(function (x, k) { var h = 46 + (k % 3) * 12; s += bolsa(x, h, k % 2 ? "#111" : "#1b1b1b", "#d4af37"); });
      [130, 420, 720, 1040].forEach(function (x, k) { s += etiqueta(x, 70 + (k % 2) * 8, "#d4af37", "#111"); });
      return s;
    },
    "rebajas": function (c1) {
      var s = "";
      for (var i = 0; i < 15; i++) s += P("M" + (i * 80) + " 108l40 0-14 12-40 0z", i % 2 ? "#fff" : "#e5393b");
      [50, 200, 360, 520, 700, 880, 1040].forEach(function (x, k) { var h = 44 + (k % 3) * 12; s += bolsa(x, h, k % 2 ? "#e5393b" : (c1 || "#f5b82e"), "#fff"); });
      [120, 300, 600, 790, 960, 1130].forEach(function (x, k) { s += etiqueta(x, 66 + (k % 2) * 10, "#e5393b", "#fff"); });
      return s;
    },
    "primavera": function () {
      var s = E(600, 110, 640, 12, "#8fcf6a"), cs = ["#e75480", "#f5b82e", "#fff", "#9b59d0", "#e5393b", "#f7b6cf"];
      for (var i = 0; i < 28; i++) s += tulipan(20 + i * 43, cs[i % 6]);
      return s + mariposa(250, 60, "#f59ac3") + mariposa(700, 48, "#8ec5f2") + mariposa(1000, 66, "#ffd54a");
    }
  };
  ESCENAS["rebajas-verano"] = function () { return ESCENAS.rebajas("#f5b82e"); };
  ESCENAS["rebajas-invierno"] = function () { return ESCENAS.rebajas("#2f7fe0"); };
  function escenaUrl(id) {
    var f = ESCENAS[id];
    if (!f) return "";
    return "url(\"data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 120" width="1200" height="120">' + f() + "</svg>") + "\")";
  }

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
    ".tp-escena{position:fixed;left:0;right:0;bottom:0;height:clamp(64px,9vw,112px);pointer-events:none;z-index:8;background-repeat:repeat-x;background-position:left bottom;background-size:auto 100%}" +
    ".tp-escena.tp-trabajo{height:44px;opacity:.5}" +
    ".tp-ban{width:0;height:0;margin-top:3px;border-left:9px solid transparent;border-right:9px solid transparent;border-top:20px solid #e5393b}" +
    ".tp-humo{position:absolute;bottom:34px;width:46px;height:70px;border-radius:50%;background:radial-gradient(closest-side,rgba(255,255,255,.55),rgba(255,255,255,0));filter:blur(5px);animation:tp-humo 9s ease-in infinite;opacity:0}" +
    "@keyframes tp-humo{0%{opacity:0;transform:translate(0,0) scale(.6)}20%{opacity:.8}100%{opacity:0;transform:translate(var(--dx),-48vh) scale(2.2)}}" +
    ".tp-gorro{position:relative;display:inline-block}" +
    ".tp-gorro>img{display:block}" +
    ".tp-gorro:after{content:'';position:absolute;left:-6%;top:-45%;width:34%;min-width:22px;aspect-ratio:40/32;max-width:48px;background:var(--tp-adorno) center/contain no-repeat;transform:rotate(-14deg)}" +
    ".tp-boton{background:none;border:1px solid rgba(255,255,255,.35);color:inherit;border-radius:999px;padding:.15rem .55rem;font:inherit;font-size:.8rem;cursor:pointer;margin-right:.5rem}" +
    ".tp-boton[aria-pressed=false]{opacity:.65}" +
    "body.tp-off .tp-capa,body.tp-off .tp-fondo,body.tp-off .tp-luces,body.tp-off .tp-escena{display:none}" +
    "body.tp-off .tp-gorro:after{display:none}" +
    "@media (prefers-reduced-motion:reduce){.tp-copo,.tp-luz,.tp-faro,.tp-humo{animation:none}.tp-capa{display:none}}";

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

    var url = escenaUrl(actual);
    if (url) {
      var esc = nodo("div", "tp-escena" + (document.getElementById("salir") ? " tp-trabajo" : ""));
      esc.style.backgroundImage = url;
      var menu = document.querySelector(".menu-inferior"); // en reservas hay una barra fija abajo: la escena se apoya encima
      if (menu) esc.style.bottom = menu.offsetHeight + "px";
      document.body.appendChild(esc);
    }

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
    if (t.humo) { // incienso que sube entre los nazarenos
      for (var h = 0; h < 7; h++) {
        var u = document.createElement("span"); u.className = "tp-humo";
        u.style.left = (8 + h * 13 + Math.random() * 6).toFixed(0) + "%";
        u.style.animationDelay = (-Math.random() * 9).toFixed(1) + "s";
        u.style.animationDuration = (8 + Math.random() * 5).toFixed(1) + "s";
        u.style.setProperty("--dx", ((Math.random() - 0.3) * 80).toFixed(0) + "px");
        capa.appendChild(u);
      }
    }
    document.body.appendChild(capa);

    if (t.luces) {
      var luces = nodo("div", "tp-luces");
      var colores = t.lc || (t.luces === "banderines" ? ["#e5393b"] : t.luces === "farolillos" ? ["#e5393b", "#fff", "#2fa84f"] : ["#e5393b", "#f5b82e", "#2fa84f", "#2f7fe0"]);
      var cuantas = Math.max(14, Math.round(window.innerWidth / (t.luces === "farolillos" ? 46 : 38)));
      for (var j = 0; j < cuantas; j++) {
        var l = document.createElement("span"), col = colores[j % colores.length];
        l.className = t.luces === "farolillos" ? "tp-faro" : t.luces === "banderines" ? "tp-ban" : "tp-luz";
        if (t.luces === "banderines") {
          l.style.borderTopColor = ["#e5393b", "#fff", "#f5b82e"][j % 3];
        } else if (t.luces === "farolillos") {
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
    var API = /(^|\.)selfie-beauty\.com$/.test(location.hostname) ? "https://selfie-asistente-whatsapp-production.up.railway.app" : "";
    fetch(API + "/api/v1/publico/temporadas", { headers: { Accept: "application/json" } })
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
