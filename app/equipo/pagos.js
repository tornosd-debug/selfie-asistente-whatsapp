// Configuración › Control › Pagos (solo propietaria): enlaces de pago del TPV virtual Redsys (señales, bonos, tarjetas regalo)
// y excepciones manuales a la cláusula de devoluciones. Usa las utilidades de app.js ($, esc, euros, api, fechaCorta).
"use strict";

const TIPOS_PAGO = { senal: "Señal de reserva", bono: "Bono", tarjeta_regalo: "Tarjeta regalo", otro: "Otro" };
const ESTADOS_PAGO = { pendiente: "Pendiente", pagado: "Pagado", denegado: "Denegado" };

async function abrirPagos(destino) {
  const caja = $(destino);
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const [est, lista] = await Promise.all([api("/pagos/estado"), api("/pagos")]);
    pintarPagos(caja, est, lista, destino);
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function pintarPagos(caja, est, lista, destino, enlace = "") {
  caja.innerHTML = `
    <div class="fa-cabecera"><h3>Pagos con tarjeta (Redsys)</h3></div>
    <p class="nota">${est.configurado
      ? `TPV conectado en modo <b>${est.entorno === "real" ? "REAL (cobra de verdad)" : "PRUEBAS (no cobra)"}</b>, terminal ${esc(est.terminal)}.`
      : "El TPV aún no está configurado en el servidor (faltan las claves en Railway)."}
      La clienta ve tu política de devoluciones y la acepta antes de pagar.</p>
    <form id="pg-crear" class="fa-subir">
      <input name="importe" type="number" step="0.01" min="0.5" placeholder="Importe €" required style="width:7rem">
      <input name="concepto" placeholder="Concepto (ej. Señal corporal completo)" required minlength="3" maxlength="120" style="min-width:16rem">
      <select name="tipo">${Object.entries(TIPOS_PAGO).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
      <button type="submit" ${est.configurado ? "" : "disabled"}>Crear enlace de pago</button>
      <span class="nota" id="pg-estado" role="status"></span></form>
    ${enlace ? `<p class="nota">Enlace creado: <input id="pg-enlace" readonly value="${esc(enlace)}" style="width:min(32rem,100%)"> <button class="secundario" id="pg-copiar">Copiar</button></p>` : ""}
    ${lista.length ? `<div class="fa-tabla"><table class="tabla"><thead><tr><th>Fecha</th><th>Concepto</th><th>Tipo</th><th>Importe</th><th>Estado</th><th></th></tr></thead><tbody>${lista.map((p) => `
      <tr><td>${fechaCorta(p.creado.slice(0, 10))}</td><td>${esc(p.concepto)}</td><td>${esc(TIPOS_PAGO[p.tipo] || p.tipo)}</td><td>${euros(p.importe)}</td>
      <td>${esc(ESTADOS_PAGO[p.estado] || p.estado)}${p.entorno === "pruebas" ? " (prueba)" : ""}${p.excepcion ? `<br><span class="nota">Excepción: ${p.excepcion === "devolver" ? "devolver" : "crédito"} · ${esc(p.excepcion_motivo)}</span>` : ""}</td>
      <td>${p.estado === "pagado" && !p.excepcion ? `<button class="secundario" data-exc="${p.id}">Excepción…</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="nota">Todavía no hay pagos.</p>`}`;
  $("#pg-crear").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), msg = $("#pg-estado");
    msg.textContent = "Creando…";
    try {
      const p = await api("/pagos", { method: "POST", body: JSON.stringify({ importe: Number(f.get("importe")), concepto: f.get("concepto"), tipo: f.get("tipo") }) });
      pintarPagos(caja, est, await api("/pagos"), destino, p.enlace);
    } catch (err) { msg.textContent = err.message; }
  });
  const copiar = $("#pg-copiar");
  if (copiar) copiar.addEventListener("click", async () => { try { await navigator.clipboard.writeText($("#pg-enlace").value); copiar.textContent = "Copiado"; } catch { $("#pg-enlace").select(); } });
  caja.querySelectorAll("[data-exc]").forEach((b) => b.addEventListener("click", async () => {
    const accion = prompt("Excepción para este pago: escribe «devolver» (hay que hacer la devolución en el panel de Redsys) o «credito» (se queda como crédito para otra fecha).");
    if (!accion || !["devolver", "credito"].includes(accion.trim().toLowerCase())) return;
    const motivo = prompt("Motivo (queda anotado):");
    if (!motivo || motivo.trim().length < 3) return;
    try {
      await api(`/pagos/${b.dataset.exc}/excepcion`, { method: "POST", body: JSON.stringify({ accion: accion.trim().toLowerCase() === "credito" ? "conservar_credito" : "devolver", motivo: motivo.trim() }) });
      abrirPagos(destino);
    } catch (err) { alert(err.message); }
  }));
}
