// Catálogo › Productos › Escanear factura › «Conciliar con el banco» (solo administración): se sube el extracto del banco
// (Excel o CSV) y OlivIA une cada cargo con su factura. Lo que queda sin factura se revisa aquí. Control interno.
// Usa las utilidades de app.js y modulos.js ($, $$, esc, euros, api, API, fechaCorta).
"use strict";

const bk = { estado: "pendiente", res: null, msg: "", destino: "#facturas" };
const ETIQUETA_ESTADO = { pendiente: "Sin factura", emparejado: "Con factura", sin_factura: "No la necesita", no_aplica: "Ingresos" };
const CATS_BANCO = { otros: "Otros gastos", personal: "Nóminas y Seguridad Social", impuestos: "Tasas e impuestos", banco: "Banco y comisiones",
  software: "Programas e IA", suministros: "Luz, agua, teléfono", marketing: "Marketing", producto: "Productos", seguros: "Seguros", gestoria: "Gestoría",
  alquiler: "Alquiler", equipos: "Equipos y reparaciones" };

// `destino`: dónde se pinta. Por defecto el panel de facturas del Catálogo; Configuración › Control › Banco usa el suyo.
async function abrirBanco(destino = "#facturas") {
  bk.destino = destino;
  const caja = $(bk.destino);
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    bk.res = await api("/banco/resumen");
    const lista = await api(`/banco/movimientos?estado=${bk.estado}`);
    const sinCargo = ["emparejado", "pendiente"].includes(bk.estado) ? await api("/banco/facturas-sin-cargo") : [];
    pintarBanco(lista, sinCargo);
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function pintarBanco(lista, sinCargo) {
  const caja = $(bk.destino);
  const enFacturas = bk.destino === "#facturas";
  const e = bk.res.estados;
  const n = (k) => (e[k] ? e[k].n : 0);
  const pend = e.pendiente ? Math.abs(e.pendiente.importe) : 0;
  caja.innerHTML = `
    <div class="fa-cabecera"><h3>Banco y facturas</h3>${enFacturas ? `<button class="secundario" id="bk-volver">Volver a facturas</button>` : ""}</div>
    <p class="nota">Sube el extracto que descargas de la banca online (Excel o CSV). OlivIA une cada cargo con su factura por importe, fecha y nombre; las nóminas, la Seguridad Social, los impuestos y los ingresos del TPV no piden factura. Si subes un extracto que se solapa con otro, solo entra lo nuevo.</p>
    <form id="bk-subir" class="fa-subir"><input type="file" name="archivo" accept=".xlsx,.csv" required><button type="submit">Subir extracto</button>
      <span class="nota" id="bk-estado" role="status">${esc(bk.msg)}</span></form>
    ${bk.res.desde ? `<p class="nota">Extracto cargado: ${fechaCorta(bk.res.desde)} – ${fechaCorta(bk.res.hasta)}.</p>` : ""}
    <div class="bk-filtros">${["pendiente", "emparejado", "sin_factura", "no_aplica"].map((k) =>
      `<button class="secundario ${bk.estado === k ? "activo" : ""}" data-estado="${k}">${ETIQUETA_ESTADO[k]} (${n(k)})</button>`).join("")}</div>
    ${bk.estado === "pendiente" ? `<p class="bk-alerta">${n("pendiente") ? `<b>${n("pendiente")} cargos (${euros(pend)}) sin factura.</b> Sube la factura al escáner, o márcalos como «no necesita factura».` : "No queda ningún cargo sin factura."}</p>` : ""}
    ${lista.length ? `<div class="fa-tabla"><table class="tabla"><thead><tr><th>Fecha</th><th>Concepto</th><th>Importe</th><th></th></tr></thead><tbody>
      ${lista.map(filaBanco).join("")}</tbody></table></div>` : `<p class="vacio">Nada aquí.</p>`}
    ${["emparejado", "pendiente"].includes(bk.estado) ? `<h4>Facturas y gastos sin cargo en el banco (${sinCargo.length})</h4>
      <p class="nota">Facturas confirmadas dentro del periodo del extracto que no tienen ningún cargo unido: ¿están sin pagar, o se pagaron por otra vía? Si se pagaron en efectivo, márcalo y dejan de esperar el cargo.</p>
      ${sinCargo.length ? `<table class="tabla"><tbody>${sinCargo.map((f) => `<tr><td>${f.fecha ? fechaCorta(f.fecha) : ""}</td><td>${esc(f.proveedor)} ${esc(f.numero)}</td><td>${euros(f.total)}</td>
        <td><button class="secundario" data-acc="efectivo" data-factura="${f.id}">Pagada en efectivo</button></td></tr>`).join("")}</tbody></table>` : `<p class="vacio">Todas tienen su cargo.</p>`}` : ""}`;
  $("#bk-volver")?.addEventListener("click", pintarListaFacturas);
  $("#bk-subir").addEventListener("submit", subirExtracto);
  $$("[data-estado]", caja).forEach((b) => b.addEventListener("click", () => { bk.estado = b.dataset.estado; bk.msg = ""; abrirBanco(bk.destino); }));
  $$("[data-acc]", caja).forEach((b) => b.addEventListener("click", () => accionBanco(b)));
}

function filaBanco(m) {
  let acciones = "";
  if (m.estado === "pendiente") {
    const sug = m.sugerencias.map((s) => `<button class="secundario" data-acc="unir" data-id="${m.id}" data-factura="${s.id}">Unir a ${esc(s.proveedor)} ${esc(s.numero)} (${s.fecha ? fechaCorta(s.fecha) : "s/f"})</button>`).join(" ");
    const cats = Object.entries(CATS_BANCO).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    acciones = `${sug}<div class="bk-sin"><select data-cat="${m.id}">${cats}</select>
      <label><input type="checkbox" data-recordar="${m.id}"> recordar</label><button class="secundario" data-acc="sin" data-id="${m.id}">No necesita factura</button></div>`;
  } else if (m.estado === "emparejado") {
    acciones = `${m.factura ? `${esc(m.factura.proveedor)} ${esc(m.factura.numero)}` : ""}${m.automatico ? ` <small class="nota">(unido solo)</small>` : ""}
      <button class="secundario" data-acc="deshacer" data-id="${m.id}">Deshacer</button>`;
  } else if (m.estado === "sin_factura") {
    acciones = `${esc(m.categoria_nombre)}${m.automatico ? ` <small class="nota">(automático)</small>` : ""}<button class="secundario" data-acc="deshacer" data-id="${m.id}">Deshacer</button>`;
  }
  return `<tr><td>${fechaCorta(m.fecha)}</td><td>${esc(m.concepto.slice(0, 110))}</td><td>${euros(m.importe)}</td><td>${acciones}</td></tr>`;
}

async function accionBanco(b) {
  const id = b.dataset.id;
  try {
    let r = null;
    if (b.dataset.acc === "efectivo") {
      const r = await api(`/facturas-proveedor/${b.dataset.factura}/pago-efectivo`, { method: "POST" });
      bk.msg = r.salio_de === "sobre" ? "Marcada como pagada en efectivo: sale de un sobre de la caja 2." : "Marcada como pagada en efectivo: sale de la caja del día (no hay sobre con saldo).";
    } else if (b.dataset.acc === "unir") r = await api(`/banco/movimientos/${id}/emparejar`, { method: "POST", body: JSON.stringify({ factura_id: Number(b.dataset.factura) }) });
    else if (b.dataset.acc === "sin") await api(`/banco/movimientos/${id}/sin-factura`, { method: "POST", body: JSON.stringify({
      categoria: $(`[data-cat="${id}"]`).value, recordar: $(`[data-recordar="${id}"]`).checked }) });
    else await api(`/banco/movimientos/${id}/deshacer`, { method: "POST" });
    if (r && r.alias_aprendido) bk.msg = `Aprendido: «${r.alias_aprendido}» es de ese proveedor; la próxima vez se unirá solo.`;
    abrirBanco(bk.destino);
  } catch (err) { alert(err.message); }
}

async function subirExtracto(e) {
  e.preventDefault();
  const estado = $("#bk-estado");
  const boton = e.target.querySelector("button");
  boton.disabled = true;
  estado.textContent = "Leyendo el extracto…";
  try {
    const datos = new FormData();
    datos.append("archivo", e.target.archivo.files[0]);
    const pase = localStorage.getItem("pase");
    const r = await fetch(`${API}/banco/importar`, { method: "POST", body: datos, headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "No se pudo leer el extracto");
    bk.msg = `${j.nuevos} movimientos nuevos (${j.repetidos} ya estaban). ${j.emparejados} unidos solos a su factura.`;
    bk.estado = "pendiente";
    abrirBanco(bk.destino);
  } catch (err) { estado.textContent = err.message; boton.disabled = false; }
}
