// Configuración › Pruebas: lista y borra las fichas y citas de prueba (solo la propietaria).
(function () {
  "use strict";
  const cab = () => { const p = localStorage.getItem("pase"); return p ? { Authorization: `Bearer ${p}` } : {}; };
  async function pedir(ruta, opciones = {}) {
    const r = await fetch("/api/v1/limpieza-pruebas" + ruta, { ...opciones, headers: cab() });
    return { ok: r.ok, estado: r.status, datos: await r.json().catch(() => ({})) };
  }
  function filas(cuerpo, lista, campos, vacio) {
    cuerpo.textContent = "";
    for (const x of lista) {
      const tr = document.createElement("tr");
      for (const c of campos) { const td = document.createElement("td"); td.textContent = x[c] || ""; tr.appendChild(td); }
      cuerpo.appendChild(tr);
    }
    if (!lista.length) { const tr = document.createElement("tr"); const td = document.createElement("td"); td.colSpan = campos.length; td.className = "nota"; td.textContent = vacio; tr.appendChild(td); cuerpo.appendChild(tr); }
  }
  async function cargar() {
    const { ok, estado, datos } = await pedir("");
    const el = $("#pruebas-estado");
    if (!ok) { el.textContent = `No se pudo leer (${estado}).`; return; }
    const libres = datos.fichas.filter((f) => !f.bloqueada).length;
    el.textContent = `${datos.fichas.length} fichas (${datos.fichas.length - libres} se conservarían) y ${datos.citas.length} citas.`;
    $("#pruebas-borrar").hidden = !(libres || datos.citas.length);
    filas($("#pruebas-fichas"), datos.fichas, ["codigo", "nombre", "creada", "bloqueada"], "Ninguna.");
    filas($("#pruebas-citas"), datos.citas, ["fecha", "hora", "servicios", "clienta"], "Ninguna.");
  }
  $("#pruebas-borrar").addEventListener("click", async (e) => {
    if (!confirm("Se hará una copia en Dropbox y se borrarán estas fichas y citas. No se puede deshacer salvo restaurando la copia. ¿Seguir?")) return;
    e.target.disabled = true;
    const { ok, datos } = await pedir("/borrar", { method: "POST" });
    e.target.disabled = false;
    if (!ok) { alert(typeof datos.detail === "string" ? datos.detail : "No se pudo borrar"); return; }
    alert(`Borradas ${datos.citas} citas y ${datos.fichas} fichas.` + (datos.bloqueadas.length ? `\nSe conservan: ${datos.bloqueadas.join("; ")}` : ""));
    cargar();
  });
  CARGAR_VISTA.pruebas = cargar;
})();
