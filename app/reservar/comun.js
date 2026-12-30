"use strict";
// Utilidades comunes de las páginas de reservas (todo se pinta con textContent).
function el(tag, attrs = {}, ...hijos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v === true) n.setAttribute(k, "");
    else if (v !== false && v != null) n.setAttribute(k, v);
  }
  for (const h of hijos.flat()) if (h != null) n.append(h.nodeType ? h : document.createTextNode(h));
  return n;
}
const euros = (v) => new Intl.NumberFormat(window.LOCALE || "es-ES", { style: "currency", currency: "EUR" }).format(v);
const duracion = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? " " + (m % 60) + " min" : ""}` : `${m} min`);
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const fechaLarga = (s) => new Date(s + "T12:00:00").toLocaleDateString(window.LOCALE || "es-ES", { weekday: "long", day: "numeric", month: "long" });

async function llamar(base, ruta, opciones) {
  const r = await fetch(base + ruta, opciones);
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(typeof datos.detail === "string" ? datos.detail : "No hemos podido completar la operación");
    e.estado = r.status;
    throw e;
  }
  return datos;
}

// Menú inferior común: Reservar · Mis citas · Mi cuenta. «Mis citas» y «Mi cuenta» son la misma página (#citas / #cuenta).
const ICONOS = {
  reservar: '<path d="M7 3v3M17 3v3M4 8h16M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM12 12v5M9.5 14.5h5"/>',
  citas: '<path d="M7 3v3M17 3v3M4 8h16M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM8.5 14l2.5 2.5 4.5-5"/>',
  cuenta: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6 8-6s8 2 8 6"/>',
  regalo: '<path d="M4 11h16v9a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zM3 7h18v4H3zM12 7v14M12 7c-2.5 0-4-1-4-2.4C8 3.6 9 3 10 3c1.6 0 2 2.2 2 4zM12 7c2.5 0 4-1 4-2.4C16 3.6 15 3 14 3c-1.6 0-2 2.2-2 4z"/>',
};
function menuInferior() {
  const enReservar = !/mis-citas\.html$/.test(location.pathname);
  const pestana = () => (location.hash === "#cuenta" ? "cuenta" : location.hash === "#regalo" ? "regalo" : "citas");
  const actual = enReservar ? "reservar" : pestana();
  const nav = el("nav", { class: "menu-inferior", "aria-label": "Menú de la app" });
  for (const [id, texto, href] of [["reservar", "Reservar", "./"], ["citas", "Mis citas", "mis-citas.html#citas"], ["regalo", "Regalo", "mis-citas.html#regalo"], ["cuenta", "Mi cuenta", "mis-citas.html#cuenta"]]) {
    const a = el("a", { href, "data-id": id }, texto);
    a.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONOS[id]}</svg>`);
    if (id === actual) a.setAttribute("aria-current", "page");
    nav.append(a);
  }
  document.body.append(nav);
  window.addEventListener("hashchange", () => nav.querySelectorAll("a").forEach((a) =>
    { if (!enReservar && a.dataset.id === pestana()) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }));
}
menuInferior();

// Código de verificación: método principal = SMS al móvil («Enviarme el código por SMS»). Alternativa: escribir «Quiero entrar»
// al WhatsApp del centro y se le contesta con el código (gratis, dentro de las 24 h).
let _enlaceWa;
async function enlaceCodigo() {
  if (_enlaceWa === undefined) {
    try { _enlaceWa = (await llamar("/api/clienta", "/info")).whatsapp_enlace || ""; } catch { _enlaceWa = ""; }
  }
  return _enlaceWa;
}
function botonCodigoWhatsApp(alAbrir) {
  const a = el("a", { class: "salir", href: "#", target: "_blank", rel: "noopener", style: "display:block;text-align:center;margin-top:.4rem" },
    "¿Prefieres WhatsApp? Pide el código por WhatsApp");
  enlaceCodigo().then((u) => { if (u) a.href = u; else a.hidden = true; });
  a.addEventListener("click", () => alAbrir());
  return a;
}
const AYUDA_CODIGO = "Se abre WhatsApp con «Quiero entrar» escrito: envíalo y te contestamos al momento con un código de 6 cifras. Escríbelo aquí. Vale 10 minutos.";
const textoEnviado = (canal) => T("Te lo hemos enviado por #. Vale # minutos.", canal === "whatsapp" ? "WhatsApp" : "SMS", 10);

// Ventana con la novedad del centro (hoy: el láser LEAXER): sale una vez por dispositivo y se cierra con un toque.
function novedadCentro() {
  const CLAVE = "novedad-leaxer-1";
  if (localStorage.getItem(CLAVE)) return;
  const cerrar = () => { localStorage.setItem(CLAVE, "1"); caja.remove(); };
  const wa = "https://wa.me/34954424813?text=" + encodeURIComponent("Hola, quería información sobre el láser LEAXER");
  const caja = el("div", { class: "novedad", role: "dialog", "aria-modal": "true", "aria-label": "Novedad" },
    el("div", { class: "novedad-tarjeta" },
      el("img", { class: "novedad-foto", src: "/img/leaxer-480.webp", alt: "Láser LEAXER", width: "480", loading: "eager" }),
      el("span", { class: "novedad-etiqueta" }, "Nuevo"),
      el("h2", {}, "Láser LEAXER"),
      el("p", {}, "La nueva era del rejuvenecimiento facial. Láser de nueva generación (fraccionado, no ablativo, de 1470 nm) para cuidar y mejorar el aspecto de la piel."),
      el("ul", { class: "novedad-lista" }, ["Rejuvenecimiento facial", "Mejora de manchas y tono irregular", "Marcas, cicatrices y estrías", "Mejora de la textura y la firmeza de la piel"].map((t) => el("li", {}, t))),
      el("a", { class: "boton", href: wa, target: "_blank", rel: "noopener", onclick: cerrar }, "Pregúntanos por WhatsApp"),
      el("button", { class: "salir", type: "button", onclick: cerrar }, "Cerrar")));
  caja.addEventListener("click", (e) => { if (e.target === caja) cerrar(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && caja.isConnected) cerrar(); });
  document.body.append(caja);
}
setTimeout(novedadCentro, 600);
