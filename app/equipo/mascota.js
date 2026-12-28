// Mascota de OlivIA: la chica que da la cara por el asistente (web y app del equipo).
// - Lleva el adorno de la temporada vigente (gorro de Navidad, clavel de Feria…) que da OliviaTemporadas.
// - modo "web": está a la vista y pasea sola por el borde de la pantalla.
// - Tras 1 minuto sin actividad hace cosas divertidas por toda la pantalla; al tocar (ratón, dedo o tecla) vuelve a su sitio.
// Imágenes fijas: /mascota/{reposo,saludo,pensando,ok}.webp. Vídeos cortos con transparencia: /mascota/{saludo,pensando,bailando,columpio}.webm
// (en Safari/iPhone, WebP animado). Si falta una imagen se usa /mascota/placeholder.svg. El columpio cuelga de arriba de la pantalla.
(function () {
  "use strict";
  var RUTA = "/mascota/", ESPERA = 60000;
  var DUR = { saludo: 5200, pensando: 5200, bailando: 6200, corriendo: 5000, andando: 5000, asomando: 6500, columpio: 6500 }; // ms de cada clip
  // Tamaño en píxeles de cada vídeo (ancho, alto) con la misma escala que las imágenes fijas (366x640)
  var CABEZA = { corriendo: [0.52, 0.04] }; // dónde está lo alto de la cabeza en el vídeo (fracción del ancho y alto), para colocar el adorno
  var TAM = { saludo: [366, 640], pensando: [366, 640], bailando: [366, 640], corriendo: [306, 602], andando: [278, 600], asomando: [366, 640], columpio: [172, 624], "andando-feria": [352, 586], "andando-navidad": [304, 584], "andando-rocio": [346, 582], "andando-semana-santa": [304, 590], "andando-verano": [296, 564], "asomando-feria": [366, 640], "asomando-navidad": [366, 640], "asomando-rocio": [366, 640], "asomando-semana-santa": [366, 640], "asomando-verano": [366, 640], "corriendo-feria": [340, 554], "corriendo-navidad": [298, 598], "corriendo-rocio": [354, 596], "corriendo-semana-santa": [280, 568], "corriendo-verano": [292, 560], "saludo-rocio": [366, 640], "pensando-rocio": [366, 640], "bailando-rocio": [366, 640], "reposo-rocio": [366, 640], "saludo-feria": [366, 640], "pensando-feria": [366, 640], "bailando-feria": [366, 640], "reposo-feria": [366, 640], "saludo-semana-santa": [366, 640], "pensando-semana-santa": [366, 640], "bailando-semana-santa": [366, 640], "reposo-semana-santa": [366, 640], "saludo-navidad": [366, 640], "pensando-navidad": [366, 640], "bailando-navidad": [366, 640], "reposo-navidad": [366, 640], "saludo-verano": [366, 640], "pensando-verano": [366, 640], "bailando-verano": [366, 640], "reposo-verano": [366, 640], "columpio-rocio": [244, 640], "columpio-feria": [290, 640], "columpio-semana-santa": [282, 640], "columpio-navidad": [278, 640], "columpio-verano": [334, 640] };
  var SAFARI = /iPad|iPhone|iPod/.test(navigator.userAgent) || /^((?!chrome|android|crios|fxios|edg).)*safari/i.test(navigator.userAgent);
  var AHORRO = !!(navigator.connection && navigator.connection.saveData);
  var reducir = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  function rnd(a, b) { return a + Math.random() * (b - a); }
  function el(t, c) { var e = document.createElement(t); if (c) e.className = c; return e; }

  var GORRO = "url(\"data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 32"><path d="M6 27C8 12 17 4 30 3c-5 4-6 9-5 14l8 10z" fill="#d8232a"/><rect x="3" y="24" width="32" height="8" rx="4" fill="#fff"/><circle cx="31" cy="4" r="4" fill="#fff"/></svg>') + "\")";
  // Traje de la mascota según la temporada (clips «andando-rocio», «corriendo-feria», «asomando-verano»…); el resto del año y los demás movimientos usan la ropa normal
  var TRAJES = { "rocio": "rocio", "feria": "feria", "semana-santa": "semana-santa", "navidad": "navidad", "verano": "verano" }, CON_TRAJE = { andando: 1, corriendo: 1, asomando: 1, saludo: 1, pensando: 1, bailando: 1, columpio: 1, reposo: 1 };
  function nombre(n) { var T = window.OliviaTemporadas && OliviaTemporadas.tema && OliviaTemporadas.tema(), t = T && TRAJES[T.id]; return (t && CON_TRAJE[n] && TAM[n + "-" + t]) ? n + "-" + t : n; }
  var ADORNO = { "navidad": "gorro", "san-valentin": "💖", "semana-santa": "🌸", "feria": "🌺", "rocio": "🌼", "verano": "👒",
    "rebajas-verano": "🏷️", "rebajas-invierno": "🏷️", "otono": "🍂", "blackfriday": "🏷️", "primavera": "🌸" };
  var DICHOS = ["¡Mira cómo corro! 🏃‍♀️", "¿Me echabas de menos?", "¡Tócame y vuelvo a mi sitio!", "¿Hacemos una pausa? ☕", "Yo aquí, dando una vuelta 💃",
    "Pregúntame lo que quieras ✨", "¡Ya me aburría!", "¿Jugamos al pilla-pilla?"];
  var DICHOS_T = { "navidad": "¡Felices fiestas! 🎄", "san-valentin": "¡Cuídate mucho! 💖", "feria": "¡Vamos a la Feria! 💃", "rocio": "¡Viva el Rocío! 🌼",
    "semana-santa": "Que tengas una buena Semana Santa", "verano": "¡Qué calor! ¿Una depilación para la playa? ☀️", "otono": "¡Llega el otoño! 🍂",
    "blackfriday": "¡Black Friday! 🖤", "rebajas-verano": "¡Rebajas! 🏷️", "rebajas-invierno": "¡Rebajas! 🏷️", "primavera": "¡Primavera! 🌸" };

  var ESTILO = ".ms-mov{position:relative;display:block;will-change:transform;pointer-events:auto}" +
    ".ms-giro{display:block;transform-origin:50% 60%}" +
    ".ms-fig{position:relative;display:block}" +
    ".ms-img{display:block;height:var(--ms-h,150px);width:auto;max-width:none;filter:drop-shadow(0 8px 10px rgba(80,40,140,.35));-webkit-user-drag:none;user-select:none}" +
    ".ms-vid{position:absolute;left:50%;bottom:0;transform:translateX(-50%);width:auto;max-width:none;pointer-events:none;display:none;background:transparent}" +
    ".ms-hablando .ms-img{visibility:hidden}.ms-hablando .ms-vid{display:block}" +
    ".ms-col{position:fixed;top:0;z-index:2147483002;pointer-events:none;transform-origin:50% 0;transform:translateY(-110%);transition:transform .7s ease-out}" +
    ".ms-col.ms-col-in{transform:translateY(0);animation:ms-pendulo 2.8s ease-in-out .7s infinite alternate}" +
    ".ms-asoma{position:fixed;bottom:0;z-index:2147483002;pointer-events:none}.ms-asoma video,.ms-asoma img{display:block;height:100%;width:auto}" +
    ".ms-col video,.ms-col img{display:block;height:100%;width:auto}" +
    "@keyframes ms-pendulo{from{transform:rotate(-11deg)}to{transform:rotate(11deg)}}" +
    ".ms-adorno{position:absolute;left:50%;top:-3%;transform:translateX(-50%) rotate(-10deg);width:34%;aspect-ratio:40/32;background:center/contain no-repeat;" +
    "font-size:calc(var(--ms-h,150px)*.16);line-height:1;text-align:center;pointer-events:none}" +
    ".ms-adorno[hidden]{display:none}" +
    ".ms-anda .ms-fig{animation:ms-bob .5s ease-in-out infinite}" +
    ".ms-salto .ms-fig{animation:ms-salto .7s ease-out}" +
    ".ms-gira .ms-giro{animation:ms-gira .9s ease-in-out}" +
    ".ms-dicho{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);width:max-content;max-width:190px;background:#fff;color:#2b1a3d;border-radius:14px;padding:7px 11px;" +
    "font:600 13px/1.3 system-ui,sans-serif;box-shadow:0 10px 26px -10px rgba(80,60,160,.6);border:1px solid #e7e3f3;pointer-events:none;margin-bottom:4px}" +
    ".ms-mov.ms-oculta{visibility:hidden}.ms-fx{position:fixed;inset:0;pointer-events:none;z-index:2147483002;overflow:hidden}" +
    ".ms-fx span{position:absolute;line-height:1;animation:ms-chispa 1.3s ease-out forwards}" +
    "@keyframes ms-bob{50%{transform:translateY(-6px)}}" +
    "@keyframes ms-salto{40%{transform:translateY(-70px) scale(1.04,.97)}70%{transform:translateY(0) scale(1.06,.92)}100%{transform:none}}" +
    "@keyframes ms-gira{to{transform:rotateY(360deg)}}" +
    "@keyframes ms-chispa{to{transform:translate(var(--dx),var(--dy)) scale(.4);opacity:0}}" +
    "@media (prefers-reduced-motion:reduce){.ms-col,.ms-asoma{display:none}.ms-anda .ms-fig,.ms-salto .ms-fig,.ms-gira .ms-giro{animation:none}.ms-fx{display:none}}";
  var estiloPuesto = false;

  // o: { host (botón o contenedor donde va), modo: "web"|"app", ancla (elemento con el desplazamiento «medio escondida», opcional),
  //      claseJuego (clase que se pone al ancla mientras juega), ocupada: function→bool }
  function crear(o) {
    if (!estiloPuesto) { var st = el("style"); st.textContent = ESTILO; document.head.appendChild(st); estiloPuesto = true; }
    var host = o.host, ancla = o.ancla || null;
    var mov = el("span", "ms-mov"), giro = el("span", "ms-giro"), fig = el("span", "ms-fig"), img = el("img", "ms-img"), ad = el("span", "ms-adorno");
    img.alt = ""; img.draggable = false;
    var vid = el(SAFARI ? "img" : "video", "ms-vid"); vid.setAttribute("aria-hidden", "true");
    if (!SAFARI) { vid.muted = true; vid.setAttribute("playsinline", ""); vid.preload = "none"; }
    fig.appendChild(img); fig.appendChild(vid); fig.appendChild(ad); giro.appendChild(fig); mov.appendChild(giro); host.appendChild(mov);
    var fx = null, col = null, tAsoma = null, tClip = null, tCol = null, jugando = false, tJuego = null, tPaseo = null, tVer = null, ultima = Date.now(), home = null, tHabla = null, dicho = null;

    function pose(n) {
      n = nombre(n); // las poses fijas (reposo, saludo, pensando, asomando) llevan el traje de temporada
      var antes = img.getAttribute("data-pose");
      if (antes === n) return;
      img.setAttribute("data-pose", n);
      img.onerror = function () { img.onerror = null; img.src = RUTA + "placeholder.svg"; };
      img.src = RUTA + n + ".webp";
    }
    function adorno() {
      var T = window.OliviaTemporadas && OliviaTemporadas.tema && OliviaTemporadas.tema();
      var a = T && ADORNO[T.id];
      if (!jugando && REPOSO) pose(REPOSO); // al cambiar de temporada, cambia el traje de la pose de espera
      ad.hidden = true; // sin adorno en la cabeza (david: no queda bien); la temporada se nota en el fondo y en las chispas
      return T;
    }
    function ir(dx, dy, ms, mirar, lineal) {
      mov.style.transition = ms ? "transform " + ms + "ms " + (lineal ? "linear" : "ease-in-out") + "" : "none";
      mov.style.transform = "translate(" + dx.toFixed(0) + "px," + dy.toFixed(0) + "px)";
      if (mirar) giro.style.transform = dx >= (ir.x || 0) ? "scaleX(1)" : "scaleX(-1)";
      ir.x = dx; ir.y = dy;
    }
    ir.x = 0; ir.y = 0;
    var BASE = o.modo === "app" ? "scaleX(-1)" : "", REPOSO = o.modo === "app" ? "asomando" : "reposo"; giro.style.transform = BASE; // en la app espera asomada y saludando por el borde derecho
    function caja() { var r = host.getBoundingClientRect(); return home || { left: r.left, top: r.top, w: r.width, h: r.height }; }
    function suelo() { var b = caja(); return innerHeight - b.h - 2 - b.top; } // dy para que pise el borde inferior de la pantalla
    function asomo() { var b = caja(); return innerHeight - b.top - b.h * 0.3; } // dy para que solo se vea un poco de la cabeza sobre el borde
    function destino() { // punto de la línea de abajo: nunca sube
      var b = caja();
      return [rnd(8, Math.max(9, innerWidth - b.w - 8)) - b.left, suelo()];
    }
    // Desplazamiento: vídeo de ella corriendo (el sentido lo da giro); sin vídeo, salta un poco
    function corre(ms) { if (!clip("corriendo", ms, true)) anda(ms); }
    function anda(ms) { mov.classList.add("ms-anda"); setTimeout(function () { mov.classList.remove("ms-anda"); }, ms); }
    function chispas(n) {
      var T = window.OliviaTemporadas && OliviaTemporadas.tema && OliviaTemporadas.tema();
      var sim = T ? T.sim : ["✨", "💖", "⭐"], col = T && T.col;
      if (!fx) { fx = el("div", "ms-fx"); fx.setAttribute("aria-hidden", "true"); document.body.appendChild(fx); }
      var r = mov.getBoundingClientRect();
      for (var i = 0; i < n; i++) {
        var s = el("span"); s.textContent = sim[i % sim.length];
        s.style.left = (r.left + r.width / 2 + rnd(-20, 20)).toFixed(0) + "px"; s.style.top = (r.top + r.height * rnd(.3, .9)).toFixed(0) + "px";
        s.style.fontSize = rnd(12, 24).toFixed(0) + "px"; if (col) s.style.color = col[i % col.length];
        s.style.setProperty("--dx", rnd(-50, 50).toFixed(0) + "px"); s.style.setProperty("--dy", rnd(-70, 30).toFixed(0) + "px");
        fx.appendChild(s); (function (x) { setTimeout(function () { if (x.parentNode) x.parentNode.removeChild(x); }, 1400); })(s);
      }
    }
    function habla(txt, ms) {
      quitaDicho(); dicho = el("span", "ms-dicho"); dicho.textContent = txt; mov.appendChild(dicho);
      tHabla = setTimeout(quitaDicho, ms || 2600);
    }
    function quitaDicho() { clearTimeout(tHabla); if (dicho && dicho.parentNode) dicho.parentNode.removeChild(dicho); dicho = null; }
    function una(clase, ms) { mov.classList.remove(clase); void mov.offsetWidth; mov.classList.add(clase); setTimeout(function () { mov.classList.remove(clase); }, ms); }

    function sinClip() { clearTimeout(tClip); clearTimeout(tVer); vid.onplaying = vid.onload = null; ad.style.left = ""; ad.style.top = ""; mov.classList.remove("ms-hablando"); if (!SAFARI) { try { vid.pause(); } catch (e) {} } else vid.removeAttribute("src"); }
    // Vídeo corto de ella encima de la imagen fija; al acabar vuelve a la imagen
    function clip(n, dur, bucle) {
      if (reducir || AHORRO) return 0;
      n = nombre(n);
      clearTimeout(tClip);
      var tm = TAM[n] || [366, 640]; vid.style.height = "calc(var(--ms-h,150px) * " + (tm[1] / 640).toFixed(4) + ")";
      var hc = CABEZA[n];
      if (hc) { ad.style.left = (50 + (hc[0] - 0.5) * (tm[0] / 366) * 100 / 0.5719 * 0.5719).toFixed(1) + "%"; ad.style.top = (((640 - tm[1]) / 640 + hc[1] * tm[1] / 640 - 0.089) * 100).toFixed(1) + "%"; } else { ad.style.left = ""; ad.style.top = ""; }
      if (SAFARI) vid.src = RUTA + n + ".anim.webp?" + Date.now();
      else { vid.src = RUTA + n + ".webm"; vid.loop = !!bucle; vid.currentTime = 0; var pr = vid.play(); if (pr && pr.catch) pr.catch(function () { sinClip(); }); }
      var ver = function () { clearTimeout(tVer); vid.onplaying = vid.onload = null; mov.classList.add("ms-hablando"); };
      clearTimeout(tVer); if (SAFARI) vid.onload = ver; else vid.onplaying = ver; tVer = setTimeout(ver, 900); // la imagen fija se oculta cuando el vídeo ya tiene imagen, no antes
      var d = dur || DUR[n] || DUR[n.split("-")[0]] || 5000;
      tClip = setTimeout(sinClip, d);
      return d;
    }
    // Columpio: cuelga de lo alto de la pantalla (cuerdas incluidas) y se balancea; ella desaparece de su sitio mientras tanto
    function columpio(ms) {
      if (reducir || AHORRO || col) return 0;
      var h = Math.round(Math.min(innerHeight * 0.62, 480));
      col = el("div", "ms-col"); col.setAttribute("aria-hidden", "true"); col.style.height = h + "px";
      var nc = nombre("columpio"), ta = (TAM[nc] || [172, 624]), asp = ta[0] / ta[1]; col.style.left = Math.round(rnd(4, Math.max(5, innerWidth - h * asp - 4))) + "px";
      var v = el(SAFARI ? "img" : "video");
      if (SAFARI) v.src = RUTA + nc + ".anim.webp?" + Date.now();
      else { v.src = RUTA + nc + ".webm"; v.muted = true; v.loop = true; v.setAttribute("playsinline", ""); v.autoplay = true; }
      col.appendChild(v); document.body.appendChild(col);
      void col.offsetWidth; col.classList.add("ms-col-in");
      if (!SAFARI) { var pr = v.play(); if (pr && pr.catch) pr.catch(function () {}); }
      mov.classList.add("ms-oculta");
      tCol = setTimeout(quitaColumpio, ms || 9000);
      return (ms || 9000) + 800;
    }
    function quitaColumpio() {
      clearTimeout(tCol);
      if (col) { var c = col; col = null; c.classList.remove("ms-col-in"); c.style.animation = "none"; c.style.transform = "translateY(-110%)"; setTimeout(function () { if (c.parentNode) c.parentNode.removeChild(c); }, 800); }
      mov.classList.remove("ms-oculta");
    }

    // Se asoma desde un lateral de la pantalla (el vídeo nace en el borde izquierdo; a la derecha se voltea) y saluda
    function asoma(lado) {
      if (reducir || AHORRO || document.getElementById("ms-asoma")) return 0;
      lado = lado || (Math.random() < .5 ? "izq" : "der");
      var h = Math.round(Math.min(innerHeight * 0.36, 300)), a = el("div", "ms-asoma"); a.id = "ms-asoma"; a.setAttribute("aria-hidden", "true");
      a.style.height = h + "px"; a.style[lado === "izq" ? "left" : "right"] = "0";
      var v = el(SAFARI ? "img" : "video");
      if (lado === "der") v.style.transform = "scaleX(-1)";
      var na = nombre("asomando");
      if (SAFARI) v.src = RUTA + na + ".anim.webp?" + Date.now();
      else { v.src = RUTA + na + ".webm"; v.muted = true; v.setAttribute("playsinline", ""); v.autoplay = true; }
      a.appendChild(v); document.body.appendChild(a);
      if (!SAFARI) { var pr = v.play(); if (pr && pr.catch) pr.catch(function () {}); }
      mov.classList.add("ms-oculta");
      tAsoma = setTimeout(quitaAsoma, DUR.asomando);
      return DUR.asomando + 300;
    }
    function quitaAsoma() {
      clearTimeout(tAsoma);
      var a = document.getElementById("ms-asoma"); if (a && a.parentNode) a.parentNode.removeChild(a);
      if (!col) mov.classList.remove("ms-oculta");
    }

    // Patrulla por la línea de abajo (solo web): anda a un lado y otro, parándose de vez en cuando
    function anda2(ms) { if (!clip("andando", ms, true)) anda(ms); }
    function descansa(ms) { // espera abajo: solo asoma un poco la cabeza por el borde inferior
      if (o.modo === "web") { giro.style.transform = BASE; ir(ir.x, asomo(), ms, false); }
    }
    function patrulla(espera) {
      clearTimeout(tPaseo);
      tPaseo = setTimeout(function () {
        if (jugando || document.hidden || (o.ocupada && o.ocupada()) || o.modo !== "web") { patrulla(3000); return; }
        var b = caja(), min = 8 - b.left, max = innerWidth - b.w - 8 - b.left, y = suelo();
        var tx = rnd(min, max);
        if (Math.abs(tx - ir.x) < 220) tx = ir.x > (min + max) / 2 ? min : max;
        var ms = Math.abs(tx - ir.x) / 0.07; // unos 70 px por segundo
        ir(ir.x, y, 700, false); // sube desde el borde hasta la línea de abajo
        setTimeout(function () {
          if (jugando || (o.ocupada && o.ocupada())) return;
          ir(tx, y, ms, true, true); anda2(ms);
          setTimeout(function () { if (!jugando && !(o.ocupada && o.ocupada())) descansa(700); }, ms + 300);
        }, 750);
        patrulla(ms + 1800 + rnd(9000, 20000)); // vuelve a su sitio y espera un buen rato
      }, espera);
    }

    function jugar() {
      if (jugando || reducir) return;
      jugando = true;
      if (o.modo === "app") pose("reposo"); // mientras juega, que no se vea suelta la pose de asomada (parpadeo antes/después de cada movimiento)
      if (ancla) { var m = new DOMMatrix(getComputedStyle(ancla).transform), r = host.getBoundingClientRect();
        home = { left: r.left - m.m41, top: r.top - m.m42, w: r.width, h: r.height }; ancla.classList.add(o.claseJuego || "ms-jugando");
      } else home = null;
      var T = window.OliviaTemporadas && OliviaTemporadas.tema && OliviaTemporadas.tema();
      var paso = 0;
      (function siguiente() {
        if (!jugando) return;
        var k = paso++ % 6;
        if (k === 0) { var d = destino(true), ms = Math.min(5000, 1200 + Math.hypot(d[0] - ir.x, d[1] - ir.y) * 3.2); ir(d[0], d[1], ms, true); corre(ms); chispas(4); tJuego = setTimeout(siguiente, ms + 300); }
        else if (k === 1) { var t1 = clip("bailando"); chispas(8); tJuego = setTimeout(siguiente, (t1 || 1400) + 300); }
        else if (k === 2) { habla((T && DICHOS_T[T.id] && Math.random() < .6) ? DICHOS_T[T.id] : DICHOS[Math.floor(Math.random() * DICHOS.length)], 3000); var t2 = clip("saludo"); tJuego = setTimeout(siguiente, Math.max(3400, t2 + 300)); }
        else if (k === 3) { var e = destino(true), me = Math.min(5000, 1200 + Math.hypot(e[0] - ir.x, e[1] - ir.y) * 3.2); ir(e[0], e[1], me, true); corre(me); tJuego = setTimeout(function () { var t3 = clip("pensando"); if (!t3) { pose("pensando"); una("ms-gira", 900); } chispas(6); tJuego = setTimeout(siguiente, (t3 || 1800) + 300); }, me + 200); }
        else if (k === 4) { var t4 = columpio(9000); if (!t4) { pose("ok"); una("ms-salto", 700); chispas(8); t4 = 1500; } tJuego = setTimeout(function () { quitaColumpio(); siguiente(); }, t4); }
        else { var t5 = asoma(); if (!t5) { pose("saludo"); una("ms-gira", 900); chispas(8); t5 = 1500; } tJuego = setTimeout(function () { quitaAsoma(); siguiente(); }, t5); }
      })();
    }
    function parar() {
      if (!jugando) return;
      jugando = false; clearTimeout(tJuego); quitaDicho(); sinClip(); quitaColumpio(); quitaAsoma();
      mov.classList.remove("ms-anda", "ms-salto", "ms-gira");
      if (ancla) ancla.classList.remove(o.claseJuego || "ms-jugando");
      home = null; giro.style.transform = BASE; pose(REPOSO); if (o.modo === "web") descansa(500); else ir(0, 0, 500, false);
    }
    function actividad() {
      ultima = Date.now();
      if (jugando) parar();
    }
    ["pointerdown", "keydown", "touchstart", "wheel"].forEach(function (ev) { addEventListener(ev, actividad, { passive: true, capture: true }); });
    addEventListener("scroll", actividad, { passive: true, capture: true });
    var mv = 0; addEventListener("pointermove", function (e) { if (e.pointerType === "mouse" && Date.now() - mv > 400) { mv = Date.now(); actividad(); } }, { passive: true });
    setInterval(function () {
      if (!jugando && Date.now() - ultima > ESPERA && !document.hidden && !(o.ocupada && o.ocupada())) jugar();
    }, 4000);
    addEventListener("olivia-temporada", adorno);
    // En la app, escondida en el lateral: cada unos 3 minutos se asoma y saluda desde ese lado
    if (o.modo === "app" && !reducir) {
      (function asomadas() {
        setTimeout(function () {
          if (!jugando && !document.hidden && !(o.ocupada && o.ocupada()) && !(document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName))) asoma("der");
          asomadas();
        }, rnd(165000, 200000));
      })();
    }

    if (o.modo === "app" && !reducir) { var pre = new Image(); pre.src = RUTA + "reposo.webp"; }
    pose(REPOSO); adorno();
    if (!reducir && o.modo === "web") { setTimeout(function () { ir(0, asomo(), 0, false); }, 0); addEventListener("resize", function () { if (!jugando && !(o.ocupada && o.ocupada())) ir(ir.x, ir.y > suelo() + 5 ? asomo() : suelo(), 0, false); }); patrulla(rnd(6000, 10000)); }
    var api = { anclar: function () { var d = [ir.x, ir.y]; ir(0, 0, 0, false); sinClip(); return d; }, asoma: asoma, quitaAsoma: quitaAsoma, pose: pose, adorno: adorno, habla: habla, parar: parar, clip: clip, columpio: columpio, quitaColumpio: quitaColumpio, jugar: jugar, jugando: function () { return jugando; } };
    window.OliviaMascota.actual = api;
    return api;
  }

  window.OliviaMascota = { crear: crear };
})();
