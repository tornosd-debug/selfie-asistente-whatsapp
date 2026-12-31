// Configuración › Llamadas (solo la propietaria): si contesta la voz de OlivIA y tras cuántas señales, teléfonos VIP
// y las cifras y llamadas de los últimos 30 días con su estado. El contenido vive en #vista-llamadas del index.
(function montarLlamadas() {
  "use strict";
  const admin = () => Boolean(estado.yo && estado.yo.rol === "admin");
  const ESTADO = { completada: "Completada", pendiente: "Acción pendiente", sin_informacion: "Sin información" };
  const esc = (x) => String(x ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const dur = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`);

  // La pestaña «Llamadas» sale en todas las pantallas de Configuración y esta lleva las mismas
  const copia = $("#vista-cuentas .config-pestanas").cloneNode(true);
  $$("button", copia).forEach((b) => b.classList.remove("activa"));
  $("#vista-llamadas").insertAdjacentElement("afterbegin", copia);
  $$(".config-pestanas").forEach((barra) => {
    if (!$("[data-config=llamadas]", barra)) {
      const b = document.createElement("button");
      b.className = "secundario"; b.dataset.config = "llamadas"; b.dataset.soloPropietaria = ""; b.textContent = "Llamadas";
      b.hidden = !admin();
      barra.appendChild(b);
    }
    $$("button[data-config]", barra).forEach((b) => { b.onclick = () => irA(b.dataset.config); });
  });
  $("#vista-llamadas [data-config=llamadas]").classList.add("activa");

  async function cargar() {
    const [aj, res] = await Promise.all([api("/llamadas/ajustes"), api("/llamadas/resumen?dias=30")]);
    $("#ll-ia").checked = aj.ia_activa;
    $("#ll-tonos").value = String(aj.tonos_antes_ia);
    $("#ll-vip").innerHTML = aj.vip.map((v) => `<li>${esc(v.nombre || "Sin nombre")} · +${esc(v.telefono)}
      <button type="button" class="secundario" data-quitar="${v.id}">Quitar</button></li>`).join("") || `<li class="nota">Ninguno todavía.</li>`;
    $("#ll-cifras").textContent = `${res.entrantes} entrantes · ${res.atendidas} atendidas · ${res.perdidas} sin coger · ` +
      `${res.salientes} salientes · duración media ${dur(res.duracion_media_seg)} · ${res.pendientes} por devolver`;
    $("#ll-lista").innerHTML = res.llamadas.map((l) => `<tr>
      <td>${new Date(l.inicio).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
      <td>${esc(l.nombre || "+" + l.telefono)}${l.sentido === "saliente" ? " ↗" : ""}</td><td>${dur(l.duracion_seg)}</td>
      <td>${ESTADO[l.estado]}</td><td>${esc((l.resumen || "").split("\n")[0])}</td></tr>`).join("")
      || `<tr><td colspan="5" class="nota">Sin llamadas en este periodo.</td></tr>`;
  }

  $("#ll-guardar").addEventListener("click", async () => {
    try {
      await api("/llamadas/ajustes", { method: "PUT", body: JSON.stringify({ ia_activa: $("#ll-ia").checked, tonos_antes_ia: Number($("#ll-tonos").value) }) });
      $("#ll-ok").textContent = "Guardado.";
      setTimeout(() => { $("#ll-ok").textContent = ""; }, 2500);
    } catch (e) { $("#ll-ok").textContent = e.message || "No se pudo guardar."; }
  });
  $("#ll-form-vip").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    try {
      await api("/llamadas/vip", { method: "POST", body: JSON.stringify({ telefono: f.telefono.value, nombre: f.nombre.value }) });
      f.reset(); $("#ll-error").textContent = ""; cargar();
    } catch (e) { $("#ll-error").textContent = e.message || "No se pudo añadir."; }
  });
  $("#ll-vip").addEventListener("click", async (ev) => {
    const id = ev.target.dataset && ev.target.dataset.quitar;
    if (id) { await api(`/llamadas/vip/${id}`, { method: "DELETE" }); cargar(); }
  });
  $("#ll-diag").addEventListener("click", async () => {
    const out = $("#ll-diag-res");
    out.textContent = "Mirando…";
    try { out.textContent = JSON.stringify(await api("/llamadas/diagnostico-voz"), null, 1); }
    catch (e) { out.textContent = e.message || "No se pudo comprobar."; }
  });
  CARGAR_VISTA.llamadas = () => cargar().catch((e) => { $("#ll-error").textContent = e.message || "No se pudo cargar."; });
})();
