/* Selector de idioma (español · English · Français) de la web y de las reservas.
   Los textos están escritos en español; el diccionario de cada idioma sale de la app (Marketing › Página web / Reservas):
   GET <api>/api/v1/publico/traducciones/<ámbito>/<idioma>. Lo que no tenga traducción se queda en español.
   Misma normalización que app/nucleo/traducciones.py (claves = texto con espacios colapsados y números como «#»,
   etiquetas en línea como {a}…{/a} y {br}). COPIA IDÉNTICA en web/assets/i18n.js y app/reservar/i18n.js (lo vigila una prueba). */
(function () {
  "use strict";
  var S = document.currentScript;
  var AMBITO = (S && S.getAttribute("data-ambito")) || "web";
  var API = (S && S.getAttribute("data-api")) || "";
  var RECARGAR = !!(S && S.hasAttribute("data-recargar"));
  var IDIOMAS = [["es", "ES", "Español"], ["en", "EN", "English"], ["fr", "FR", "Français"]];
  // Banderas en SVG (los emojis de bandera no se ven en Windows)
  var BANDERAS = {
    es: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 20"><rect width="30" height="20" fill="#c60b1e"/><rect y="5" width="30" height="10" fill="#ffc400"/></svg>',
    en: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 40"><rect width="60" height="40" fill="#012169"/><path d="M0 0L60 40M60 0L0 40" stroke="#fff" stroke-width="8"/><path d="M0 0L60 40M60 0L0 40" stroke="#c8102e" stroke-width="3"/><path d="M30 0V40M0 20H60" stroke="#fff" stroke-width="13"/><path d="M30 0V40M0 20H60" stroke="#c8102e" stroke-width="8"/></svg>',
    fr: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 20"><rect width="10" height="20" fill="#0055a4"/><rect x="10" width="10" height="20" fill="#fff"/><rect x="20" width="10" height="20" fill="#ef4135"/></svg>'
  };
  var LOCALES = { es: "es-ES", en: "en-GB", fr: "fr-FR" };
  var NUM = /[0-9]+(?:[.,:][0-9]+)*(?:\s?[€%])?/g;
  var LETRA = /[A-Za-zÀ-ÖØ-öø-ÿ]/;
  var EN_LINEA = { A: 1, B: 1, STRONG: 1, EM: 1, I: 1, SPAN: 1, SMALL: 1, SUP: 1, SUB: 1, U: 1, MARK: 1, BUTTON: 1, LABEL: 1 };
  var SALTAR = { SCRIPT: 1, STYLE: 1, SVG: 1, TEXTAREA: 1, NOSCRIPT: 1, HEAD: 1 };
  var ATRIBUTOS = ["placeholder", "title", "aria-label", "alt"];

  function guardado(k, v) {
    try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { /* sin almacenamiento */ }
    return null;
  }
  function valido(l) { return l === "es" || l === "en" || l === "fr"; }
  function elegir() {
    var q = new URLSearchParams(location.search).get("lang");
    if (valido(q)) { guardado("idioma", q); return q; }
    var g = guardado("idioma");
    if (valido(g)) return g;
    var n = String((navigator.languages && navigator.languages[0]) || navigator.language || "es").slice(0, 2).toLowerCase();
    return n === "en" || n === "fr" ? n : "es";
  }

  var LANG = elegir(), VER = 0, D = {};
  window.IDIOMA = LANG;
  window.LOCALE = LOCALES[LANG];

  // --- Claves --------------------------------------------------------------------------------------------------------
  function norm(s) { return s.replace(/\s+/g, " ").trim(); }
  function mascara(s) {
    var vals = [];
    var k = norm(s).replace(NUM, function (m) { vals.push(m); return "#"; });
    return { k: k, vals: vals };
  }
  function rellenar(t, vals) { var i = 0; return t.replace(/#/g, function () { return i < vals.length ? vals[i++] : "#"; }); }
  function buscar(es) {
    if (LANG === "es" || !LETRA.test(es)) return null;
    var m = mascara(es), t = D[m.k];
    return t ? rellenar(t, m.vals) : null;
  }
  function conEspacios(es, t) { return es.match(/^\s*/)[0] + t + es.match(/\s*$/)[0]; }
  // T("Cita cambiada al #, #.", fecha, hora): para frases con datos que la página compone en JavaScript
  window.T = function (es) {
    var vals = Array.prototype.slice.call(arguments, 1);
    var t = LANG === "es" ? null : D[norm(es)];
    return rellenar(t || es, vals);
  };
  function traducirTexto(es) { var t = buscar(es); return t == null ? es : conEspacios(es, t); }

  // --- Nodos de texto y atributos --------------------------------------------------------------------------------------
  var NODOS = new WeakMap(), ATRS = new WeakMap(), UNI = new WeakMap();

  function nodoTexto(n) {
    var cur = n.nodeValue, r = NODOS.get(n);
    var es = r && cur === r.out ? r.es : cur;
    var t = buscar(es), out = t == null ? es : conEspacios(es, t);
    if (out !== cur) n.nodeValue = out;
    if (out === es) NODOS.delete(n); else NODOS.set(n, { es: es, out: out });
  }

  function atributos(e) {
    var r = ATRS.get(e) || {};
    ATRIBUTOS.forEach(function (a) {
      var cur = e.getAttribute(a);
      if (cur == null) return;
      var x = r[a], es = x && cur === x.out ? x.es : cur;
      var t = buscar(es), out = t == null ? es : conEspacios(es, t);
      if (out !== cur) e.setAttribute(a, out);
      if (out === es) delete r[a]; else r[a] = { es: es, out: out };
    });
    ATRS.set(e, r);
  }

  // --- Unidades: un elemento con texto y etiquetas en línea se traduce entero ({a}enlace{/a}) ---------------------------------
  function hijos(e) { return Array.prototype.filter.call(e.childNodes, function (c) { return c.nodeType === 1 || c.nodeType === 3; }); }
  function esHoja(h) {
    return h.nodeType === 1 && EN_LINEA[h.tagName] && hijos(h).every(function (c) { return c.nodeType === 3; });
  }
  function unidadDe(e) {
    var s = "", hojas = [];
    var hs = hijos(e);
    for (var j = 0; j < hs.length; j++) {
      var h = hs[j];
      if (h.nodeType === 3) s += h.nodeValue;
      else if (h.tagName === "BR") s += "{br}";
      else if (esHoja(h) && hojas.length < 26) {
        var L = String.fromCharCode(97 + hojas.length);
        s += "{" + L + "}" + h.textContent + "{/" + L + "}";
        hojas.push(h);
      } else return null;
    }
    return { s: s, hojas: hojas };
  }

  function aplicarUnidad(e, t, hojas) {
    var partes = t.split(/(\{\/?[a-z]+\})/), nodos = [], abierta = null, buf = "";
    for (var j = 0; j < partes.length; j++) {
      var p = partes[j], m = /^\{(\/?)([a-z]+)\}$/.exec(p);
      if (!m) {
        if (abierta) buf += p; else if (p) nodos.push(document.createTextNode(p));
      } else if (m[2] === "br" && !m[1]) {
        if (abierta) return false;
        nodos.push(document.createElement("br"));
      } else if (!m[1]) {
        var h = hojas[m[2].charCodeAt(0) - 97];
        if (abierta || !h) return false;
        abierta = { h: h, l: m[2] }; buf = "";
      } else {
        if (!abierta || abierta.l !== m[2]) return false;
        abierta.h.textContent = buf;
        nodos.push(abierta.h); abierta = null;
      }
    }
    if (abierta) return false;
    e.replaceChildren.apply(e, nodos);
    return true;
  }

  function unidad(e, u) {
    var r = UNI.get(e), propio = r && norm(u.s) === r.salida;
    if (propio && r.lang === LANG && r.ver === VER) return true;
    var es = propio ? r.es : u.s;
    var orig = propio ? r.orig : Array.prototype.slice.call(e.childNodes);
    var hojasOrig = propio ? r.hojas : u.hojas.map(function (h) { return [h, h.textContent]; });
    var t = buscar(es);
    if (propio) { // volver al español antes de rehacer o de dejarlo así
      e.replaceChildren.apply(e, orig);
      hojasOrig.forEach(function (x) { x[0].textContent = x[1]; });
    }
    if (t == null) { UNI.delete(e); return false; }
    var hojas = hojasOrig.map(function (x) { return x[0]; });
    if (!aplicarUnidad(e, conEspacios(es, t), hojas)) {   // traducción mal formada: se queda en español
      e.replaceChildren.apply(e, orig);
      hojasOrig.forEach(function (x) { x[0].textContent = x[1]; });
      UNI.delete(e); return false;
    }
    var nuevo = unidadDe(e);
    UNI.set(e, { es: es, salida: nuevo ? norm(nuevo.s) : "", orig: orig, hojas: hojasOrig, lang: LANG, ver: VER });
    return true;
  }

  function elemento(e) {
    atributos(e);
    var hs = hijos(e);
    var conTexto = hs.some(function (h) { return h.nodeType === 3 && LETRA.test(h.nodeValue); });
    var propia = UNI.get(e);
    if (!conTexto && !propia) return;
    var hayEl = hs.some(function (h) { return h.nodeType === 1 && h.tagName !== "BR"; });
    var u = hayEl ? unidadDe(e) : null;
    if (u && unidad(e, u)) return;   // si la unidad entera no está traducida, se prueba frase a frase
    hs.forEach(function (h) { if (h.nodeType === 3) nodoTexto(h); });
  }

  function recorrer(raiz) {
    if (raiz.nodeType === 3) { if (raiz.parentNode && raiz.parentNode.nodeType === 1 && !omitido(raiz.parentNode)) elemento(raiz.parentNode); return; }
    if (raiz.nodeType !== 1 || omitido(raiz)) return;
    elemento(raiz);
    var hs = hijos(raiz);
    var enLinea = UNI.get(raiz);
    for (var j = 0; j < hs.length; j++) {
      if (hs[j].nodeType !== 1) continue;
      if (enLinea && esHoja(hs[j])) { atributos(hs[j]); continue; }
      recorrer(hs[j]);
    }
  }
  function omitido(e) {
    for (var x = e; x && x.nodeType === 1; x = x.parentNode) {
      if (SALTAR[x.tagName] || x.getAttribute("translate") === "no") return true;
    }
    return false;
  }

  // --- Título de la pestaña, enlaces a las reservas, selector --------------------------------------------------------------
  var TITULO_ES = document.title;
  function extras() {
    document.title = traducirTexto(TITULO_ES);
    document.documentElement.setAttribute("lang", LANG);
    if (AMBITO === "web") {
      Array.prototype.forEach.call(document.querySelectorAll('a[href*="/reservar/"]'), function (a) {
        try {
          var u = new URL(a.getAttribute("data-href-es") || a.getAttribute("href"), location.href);
          if (!a.hasAttribute("data-href-es")) a.setAttribute("data-href-es", a.getAttribute("href"));
          if (LANG === "es") u.searchParams.delete("lang"); else u.searchParams.set("lang", LANG);
          a.setAttribute("href", u.href);
        } catch (e) { /* enlace raro: se deja */ }
      });
    }
    Array.prototype.forEach.call(document.querySelectorAll(".idioma button"), function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-l") === LANG));
    });
  }
  function aplicar() {
    VER++;
    if (document.body) recorrer(document.body);
    extras();
  }

  function cargar(lang) {
    if (lang === "es") { D = {}; aplicar(); return; }
    var clave = "i18n:" + AMBITO + ":" + lang, c = null;
    try { c = JSON.parse(guardado(clave) || "null"); } catch (e) { c = null; }
    if (c && c.d) { D = c.d; aplicar(); }
    if (c && Date.now() - c.t < 300000) return;
    fetch(API + "/api/v1/publico/traducciones/" + AMBITO + "/" + lang, { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function (j) {
        if (lang !== LANG) return;
        D = j.textos || {};
        guardado(clave, JSON.stringify({ t: Date.now(), d: D }));
        aplicar();
      }).catch(function () { /* sin red o sin traducciones: se queda como esté */ });
  }

  function cambiar(l) {
    if (!valido(l) || l === LANG) return;
    guardado("idioma", l);
    if (RECARGAR) {   // la reserva pinta fechas y cifras al construir cada paso: se recarga entera
      var u = new URL(location.href); u.searchParams.delete("lang");
      history.replaceState(null, "", u.href);
      location.reload();
      return;
    }
    LANG = l; window.IDIOMA = l; window.LOCALE = LOCALES[l];
    cargar(l);
    if (l === "es") aplicar();
  }
  window.cambiarIdioma = cambiar;

  function selector() {
    var css = document.createElement("style");
    css.textContent = ".idioma{display:inline-flex;gap:.2rem;align-items:center;margin-left:.6rem;flex:none}" +
      ".idioma button{font:inherit;font-size:.74rem;font-weight:600;letter-spacing:.03em;line-height:1;padding:.25rem .3rem;border-radius:6px;display:inline-flex;" +
      "border:1px solid currentColor;background:transparent;color:inherit;cursor:pointer;opacity:.55}" +
      ".idioma button img{display:block;width:22px;height:15px;object-fit:cover;border-radius:2px}" +
      ".idioma button[aria-pressed=true]{opacity:1;background:rgba(127,127,127,.18)}" +
      ".idioma button:focus-visible{outline:2px solid currentColor;outline-offset:2px;opacity:1}";
    document.head.appendChild(css);
    var d = document.createElement("div");
    d.className = "idioma"; d.setAttribute("translate", "no"); d.setAttribute("role", "group"); d.setAttribute("aria-label", "Idioma / Language");
    IDIOMAS.forEach(function (x) {
      var b = document.createElement("button");
      b.type = "button"; b.title = x[2]; b.lang = x[0]; b.setAttribute("aria-label", x[2]);
      var im = document.createElement("img"); im.alt = ""; im.width = 22; im.height = 15; im.draggable = false;
      im.src = "data:image/svg+xml," + encodeURIComponent(BANDERAS[x[0]]); b.appendChild(im);
      b.setAttribute("data-l", x[0]); b.setAttribute("aria-pressed", String(x[0] === LANG));
      b.addEventListener("click", function () { cambiar(x[0]); });
      d.appendChild(b);
    });
    var sitio = document.querySelector(".nav") || document.querySelector(".cabecera") || document.querySelector("header");
    if (sitio) sitio.appendChild(d);
  }

  function arrancar() {
    selector();
    // La página puede crear o cambiar textos después (reservas, chat): se traducen en cuanto aparecen.
    var pendiente = false, cola = new Set();
    var obs = new MutationObserver(function (regs) {
      if (LANG === "es") return;
      regs.forEach(function (r) {
        if (r.type === "childList") {
          if (r.target.nodeType === 1) cola.add(r.target);
          r.addedNodes.forEach(function (n) { cola.add(n); });
        } else if (r.type === "characterData") { if (r.target.parentNode) cola.add(r.target); }
        else if (r.type === "attributes") cola.add(r.target);
      });
      if (pendiente) return;
      pendiente = true;
      Promise.resolve().then(function () {
        pendiente = false;
        var lista = Array.from(cola); cola.clear();
        lista.forEach(function (n) {
          if (n.nodeType === 1) { if (n.isConnected && !omitido(n)) { if (UNI.has(n) || hijos(n).length) recorrer(n); } }
          else if (n.nodeType === 3 && n.parentNode) recorrer(n);
        });
      });
    });
    obs.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATRIBUTOS });
    extras();
    cargar(LANG);
  }

  // alert()/confirm() de la reserva también salen en el idioma elegido
  if (AMBITO === "reservas") {
    ["alert", "confirm"].forEach(function (f) {
      var orig = window[f].bind(window);
      window[f] = function (m) { return orig(traducirTexto(String(m))); };
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", arrancar); else arrancar();
})();
