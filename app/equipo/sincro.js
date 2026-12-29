// Configuración › Sincro contactos: clientas → Google Contactos (antes en /equipo/google-contactos.html, que sigue sirviendo de vuelta del OAuth).
(function () {
  "use strict";
  const cab = () => { const p = localStorage.getItem("pase"); return p ? { Authorization: `Bearer ${p}` } : {}; };
  const poner = (el, t, cls) => { el.textContent = t; el.className = cls ? `nota ${cls}` : "nota"; };
  async function llamar(ruta, opc = {}) {
    const r = await fetch(`/api/v1/google-contactos${ruta}`, { ...opc, headers: { ...cab(), ...(opc.headers || {}) } });
    const d = r.status === 204 ? {} : await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Error ${r.status}`);
    return d;
  }
  async function cargarSincro() {
    const el = $("#sincro-estado");
    let d;
    try { d = await llamar(""); } catch (e) { el.textContent = e.message; return; }
    $("#sincro-uri").textContent = d.redirect_uri;
    el.textContent = "";
    const a = document.createElement("div");
    a.textContent = d.conectada ? `Conectada con ${d.cuenta || "Google"}` : (d.cliente_listo ? "Clave subida; falta conectar la cuenta" : "Sin conectar todavía");
    const b = document.createElement("div");
    b.textContent = `Contactos creados: ${d.contactos} de ${d.deberian} clientas activas con teléfono o correo${d.ultima ? " · última pasada " + new Date(d.ultima).toLocaleString("es-ES") : ""}`;
    el.append(a, b);
    if (d.ultimo_error) { const c = document.createElement("div"); c.textContent = "Aviso: " + d.ultimo_error; el.append(c); }
  }
  $("#sincro-subir").addEventListener("click", async () => {
    const f = $("#sincro-archivo").files[0];
    if (!f) { poner($("#sincro-r1"), "Elige primero el archivo .json", "error"); return; }
    const fd = new FormData(); fd.append("archivo", f);
    try { await llamar("/credenciales", { method: "POST", body: fd }); poner($("#sincro-r1"), "Clave guardada. Ahora pulsa «Conectar con Google»."); } catch (e) { poner($("#sincro-r1"), e.message, "error"); }
    cargarSincro();
  });
  $("#sincro-conectar").addEventListener("click", async () => {
    try { const d = await llamar("/conectar", { method: "POST" }); location.href = d.url; } catch (e) { poner($("#sincro-r2"), e.message, "error"); }
  });
  $("#sincro-ahora").addEventListener("click", async () => {
    poner($("#sincro-r3"), "Copiando…");
    try {
      const d = await llamar("/sincronizar", { method: "POST" });
      poner($("#sincro-r3"), d.error ? `Google dice: ${d.error}` : `Creados ${d.creados}, actualizados ${d.actualizados}, quitados ${d.quitados}${d.pendientes ? `; quedan ${d.pendientes} para las próximas pasadas` : ""}.`, d.error ? "error" : "");
    } catch (e) { poner($("#sincro-r3"), e.message, "error"); }
    cargarSincro();
  });
  $("#sincro-quitar").addEventListener("click", async () => {
    try { await llamar("", { method: "DELETE" }); poner($("#sincro-r3"), "Desconectada. Los contactos ya creados se quedan en Google."); } catch (e) { poner($("#sincro-r3"), e.message, "error"); }
    cargarSincro();
  });
  CARGAR_VISTA.sincro = cargarSincro;
})();
