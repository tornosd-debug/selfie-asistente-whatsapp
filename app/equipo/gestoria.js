// Configuración › Gestoría: estado de la hoja de facturas y subida de la clave de Google (dentro de «Avanzado»).
(function () {
  "use strict";
  const cab = () => { const p = localStorage.getItem("pase"); return p ? { Authorization: `Bearer ${p}` } : {}; };
  const poner = (el, t) => { el.textContent = t; };
  async function cargarGestoria() {
    const el = $("#gestoria-estado");
    const r = await fetch("/api/v1/hoja-facturas", { headers: cab() });
    if (!r.ok) { poner(el, `No se pudo leer el estado (${r.status}).`); return; }
    const d = await r.json();
    $("#gestoria-clave-ok").hidden = !d.activa;
    if (!d.activa) $("#gestoria-avanzado").open = true;
    el.textContent = "";
    const l1 = document.createElement("div");
    poner(l1, d.activa ? `Conectada con ${d.correo_cuenta}` : "Sin clave de Google todavía");
    const l2 = document.createElement("div");
    poner(l2, `Filas escritas: ${d.filas}${d.ultima ? " · última vez " + d.ultima : ""}${d.ultimo_error ? " · Aviso: " + d.ultimo_error : ""}`);
    const a = document.createElement("a");
    a.href = d.enlace; a.target = "_blank"; a.rel = "noopener"; a.textContent = "Abrir la hoja";
    el.append(l1, l2, a);
  }
  $("#gestoria-subir").addEventListener("click", async () => {
    const res = $("#gestoria-resultado");
    const f = $("#gestoria-archivo").files[0];
    if (!f) { poner(res, "Elige primero el archivo .json"); return; }
    const fd = new FormData();
    fd.append("archivo", f);
    poner(res, "Subiendo…");
    const r = await fetch("/api/v1/hoja-facturas/credenciales", { method: "POST", headers: cab(), body: fd });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { poner(res, typeof d.detail === "string" ? d.detail : `Error ${r.status}`); return; }
    poner(res, d.error ? `Guardada, pero Google dice: ${d.error}` : `Hecho: ${d.filas} facturas escritas en la hoja.`);
    cargarGestoria();
  });
  CARGAR_VISTA.gestoria = cargarGestoria;
})();
