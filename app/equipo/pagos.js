// Configuración › Control › Pagos (solo propietaria): enlaces de pago del TPV virtual Redsys (señales, bonos, tarjetas regalo)
// y excepciones manuales a la cláusula de devoluciones. Usa las utilidades de app.js ($, esc, euros, api, fechaCorta).
"use strict";

const TIPOS_PAGO = { senal: "Señal de reserva", bono: "Bono", tarjeta_regalo: "Tarjeta regalo", otro: "Otro" };
const ESTADOS_PAGO = { pendiente: "Pendiente", pagado: "Pagado", denegado: "Denegado" };

async function abrirPagos(destino) {
  const caja = $(destino);
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const [est, lista, promos] = await Promise.all([api("/pagos/estado"), api("/pagos"), api("/promos").catch(() => [])]);
    pintarPagos(caja, est, lista, destino, "", promos);
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function pintarPagos(caja, est, lista, destino, enlace = "", promos = []) {
  caja.innerHTML = `
    <div class="fa-cabecera"><h3>Pagos con tarjeta (Redsys)</h3></div>
    <p class="nota">${est.configurado
      ? `TPV conectado en modo <b>${est.entorno === "real" ? "REAL (cobra de verdad)" : "PRUEBAS (no cobra)"}</b>, terminal ${esc(est.terminal)}.`
      : "El TPV aún no está configurado en el servidor (faltan las claves en Railway)."}
      <b>${est.cobro_clientas ? "Cobro a clientas ACTIVADO." : "Cobro a clientas APAGADO: OlivIA no pide ni manda pagos online a las clientas (reservas, tarjeta regalo web, reincidentes). Solo valen los enlaces que crees aquí. Para encenderlo: variable COBRO_CLIENTAS=si en Railway."}</b>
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
      : `<p class="nota">Todavía no hay pagos.</p>`}
    <div class="fa-cabecera"><h3>Códigos promocionales</h3></div>
    <p class="nota">La clienta los escribe en la página de pago. El descuento rebaja el precio del tratamiento y la señal se calcula sobre el precio ya rebajado. Recepción debe aplicar la misma rebaja al cobrar en Caja (el pago guarda cuánto).</p>
    <form id="pr-crear" class="fa-subir">
      <input name="codigo" placeholder="Código (ej. VERANO10)" required minlength="3" maxlength="20" style="width:11rem;text-transform:uppercase">
      <select name="tipo"><option value="pct">% de descuento</option><option value="eur">€ de descuento</option></select>
      <input name="valor" type="number" step="0.01" min="0.01" placeholder="Valor" required style="width:6rem">
      <input name="caduca" type="date" title="Caduca (opcional)">
      <input name="max_usos" type="number" min="1" placeholder="Usos máx." style="width:6rem">
      <input name="nota" placeholder="Nota (opcional)" maxlength="120">
      <button type="submit">Crear código</button><span class="nota" id="pr-estado" role="status"></span></form>
    ${promos.length ? `<div class="fa-tabla"><table class="tabla"><thead><tr><th>Código</th><th>Descuento</th><th>Caduca</th><th>Usos</th><th>Nota</th><th></th></tr></thead><tbody>${promos.map((c) => `
      <tr><td><b>${esc(c.codigo)}</b></td><td>${c.tipo === "pct" ? `${c.valor} %` : euros(c.valor)}</td><td>${c.caduca ? fechaCorta(c.caduca) : "—"}</td>
      <td>${c.usos}${c.max_usos ? ` / ${c.max_usos}` : ""}</td><td>${esc(c.nota)}${c.activo ? "" : " (desactivado)"}</td>
      <td><button class="secundario" data-promo="${c.id}" data-activo="${c.activo ? 0 : 1}">${c.activo ? "Desactivar" : "Activar"}</button></td></tr>`).join("")}</tbody></table></div>`
      : `<p class="nota">Todavía no hay códigos.</p>`}`;
  $("#pr-crear").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), msg = $("#pr-estado");
    try {
      await api("/promos", { method: "POST", body: JSON.stringify({ codigo: f.get("codigo"), tipo: f.get("tipo"), valor: Number(f.get("valor")), caduca: f.get("caduca") || null, max_usos: f.get("max_usos") ? Number(f.get("max_usos")) : null, nota: f.get("nota") || "" }) });
      abrirPagos(destino);
    } catch (err) { msg.textContent = err.message; }
  });
  caja.querySelectorAll("[data-promo]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/promos/${b.dataset.promo}/activo`, { method: "POST", body: JSON.stringify({ activo: b.dataset.activo === "1" }) }); abrirPagos(destino); } catch (err) { alert(err.message); }
  }));
  $("#pg-crear").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), msg = $("#pg-estado");
    msg.textContent = "Creando…";
    try {
      const p = await api("/pagos", { method: "POST", body: JSON.stringify({ importe: Number(f.get("importe")), concepto: f.get("concepto"), tipo: f.get("tipo") }) });
      pintarPagos(caja, est, await api("/pagos"), destino, p.enlace, await api("/promos").catch(() => []));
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
