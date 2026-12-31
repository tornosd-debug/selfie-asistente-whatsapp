// Configuración › Claves API: la clave única para conectar programas externos (como la de Koibox), su enlace y el registro de usos.
(function () {
  "use strict";
  const cab = () => { const p = localStorage.getItem("pase"); return p ? { Authorization: `Bearer ${p}` } : {}; };
  const fecha = (iso) => (iso ? new Date(iso).toLocaleString("es-ES") : "nunca");
  async function pedir(ruta, opciones = {}) {
    const r = await fetch("/api/v1/claves-api" + ruta, { ...opciones, headers: cab() });
    return { ok: r.ok, estado: r.status, datos: r.status === 204 ? null : await r.json().catch(() => ({})) };
  }
  async function cargar() {
    $("#claves-base").textContent = location.origin + "/api/externo/";
    const { ok, estado, datos } = await pedir("");
    const el = $("#claves-estado");
    el.textContent = "";
    if (!ok) { el.textContent = `No se pudo leer (${estado}).`; return; }
    $("#claves-revocar").hidden = !datos.activa;
    el.textContent = datos.activa
      ? `Clave activa ${datos.prefijo}… · creada ${fecha(datos.creada)} por ${datos.creada_por} · último uso ${fecha(datos.ultimo_uso)} · ${datos.usos} peticiones`
      : "Todavía no hay clave. Pulsa «Crear o regenerar la clave».";
    const tot = await pedir("?ambito=total");
    $("#claves-total-revocar").hidden = !(tot.datos && tot.datos.activa);
    $("#claves-total-estado").textContent = tot.datos && tot.datos.activa
      ? `Clave total activa ${tot.datos.prefijo}… · creada ${fecha(tot.datos.creada)} · último uso ${fecha(tot.datos.ultimo_uso)} · ${tot.datos.usos} peticiones`
      : "No hay clave de acceso total.";
    const reg = await pedir("/registro?limite=50");
    const cuerpo = $("#claves-registro");
    cuerpo.textContent = "";
    for (const u of reg.datos || []) {
      const tr = document.createElement("tr");
      for (const t of [fecha(u.cuando), `${u.metodo} ${u.ruta}`, String(u.estado), u.ip]) {
        const td = document.createElement("td"); td.textContent = t; tr.appendChild(td);
      }
      cuerpo.appendChild(tr);
    }
    if (!cuerpo.children.length) { const tr = document.createElement("tr"); const td = document.createElement("td"); td.colSpan = 4; td.className = "nota"; td.textContent = "Aún no se ha usado."; tr.appendChild(td); cuerpo.appendChild(tr); }
  }
  const copiar = async (texto, boton) => { try { await navigator.clipboard.writeText(texto); const t = boton.textContent; boton.textContent = "Copiada ✓"; setTimeout(() => { boton.textContent = t; }, 1500); } catch { /* sin permiso: se puede seleccionar a mano */ } };
  $("#claves-regenerar").addEventListener("click", async () => {
    if (!confirm("Se creará una clave nueva y la anterior dejará de funcionar al instante. ¿Seguir?")) return;
    const { ok, datos } = await pedir("/regenerar", { method: "POST" });
    if (!ok) { alert(typeof datos.detail === "string" ? datos.detail : "No se pudo crear la clave"); return; }
    $("#claves-valor").textContent = datos.clave;
    $("#claves-nueva").hidden = false;
    cargar();
  });
  $("#claves-revocar").addEventListener("click", async () => {
    if (!confirm("La clave dejará de funcionar y los programas conectados se quedarán sin acceso. ¿Revocarla?")) return;
    await pedir("", { method: "DELETE" });
    $("#claves-nueva").hidden = true; $("#claves-valor").textContent = "";
    cargar();
  });
  $("#claves-total-regenerar").addEventListener("click", async () => {
    if (!confirm("La clave total da acceso a TODO OlivIA (también salud y caja). La anterior dejará de valer. ¿Crearla?")) return;
    const { ok, datos } = await pedir("/regenerar?ambito=total", { method: "POST" });
    if (!ok) { alert(typeof datos.detail === "string" ? datos.detail : "No se pudo crear la clave"); return; }
    $("#claves-total-valor").textContent = datos.clave;
    $("#claves-total-nueva").hidden = false;
    cargar();
  });
  $("#claves-total-revocar").addEventListener("click", async () => {
    if (!confirm("Claude perderá el acceso directo. ¿Revocar la clave total?")) return;
    await pedir("?ambito=total", { method: "DELETE" });
    $("#claves-total-nueva").hidden = true; $("#claves-total-valor").textContent = "";
    cargar();
  });
  $("#claves-total-copiar").addEventListener("click", (e) => copiar($("#claves-total-valor").textContent, e.target));
  $("#claves-copiar").addEventListener("click", (e) => copiar($("#claves-valor").textContent, e.target));
  $("#claves-copiar-base").addEventListener("click", (e) => copiar($("#claves-base").textContent, e.target));
  CARGAR_VISTA.claves = () => { $("#claves-nueva").hidden = true; $("#claves-total-nueva").hidden = true; $("#claves-total-valor").textContent = ""; $("#claves-valor").textContent = ""; return cargar(); };
})();
