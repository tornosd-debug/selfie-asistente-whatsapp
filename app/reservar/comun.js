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
const euros = (v) => new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR" }).format(v);
const duracion = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? " " + (m % 60) + " min" : ""}` : `${m} min`);
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const fechaLarga = (s) => new Date(s + "T12:00:00").toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });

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
