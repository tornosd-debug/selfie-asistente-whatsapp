// Caja propia: cobrar con ticket (factura simplificada), imprimir, devolver, cobrar deudas y ajustes (interruptor).
// El interruptor está APAGADO hasta el día del corte con Koibox: apagado, Nueva venta sigue siendo un registro interno.

let tkCache = null;
async function tkEstado(forzar = false) {
  if (!tkCache || forzar) {
    try { tkCache = await api("/tickets/estado"); } catch { tkCache = { activo: false }; }
  }
  return tkCache;
}

const TK_FORMAS = ["Efectivo", "Tarjeta", "Bizum", "Transferencia", "Tarjeta regalo", "Paypal", "Online", "Vales", "Financiera"];

async function tkImprimir(id) {
  const pase = localStorage.getItem("pase");
  const r = await fetch(`${API}/tickets/${id}/imprimir`, { headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
  if (!r.ok) { alert("No se pudo preparar el ticket"); return; }
  const marco = document.createElement("iframe");
  marco.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  document.body.appendChild(marco);
  marco.onload = () => { marco.contentWindow.focus(); marco.contentWindow.print(); setTimeout(() => marco.remove(), 60000); };
  marco.srcdoc = await r.text();
}

function tkResultado(caja, r, titulo, alCerrar) {
  const t = r.ticket;
  caja.innerHTML = `<div class="ag-cita-tarjeta tarjeta"><header><h3>${esc(titulo)}</h3></header>
    <p><b>${esc(t.numero_serie)}</b> · ${euros(t.total)}${r.deuda ? ` · <b>queda a deber ${euros(r.deuda)}</b>` : ""}</p>
    ${(r.tarjetas || []).map((x) => `<p>🎁 Tarjeta regalo: <b>${esc(x.codigo)}</b> · ${euros(x.importe)} <button type="button" class="secundario tk-tarjeta" data-id="${x.id}" data-codigo="${esc(x.codigo)}">🖼 Ver imagen</button></p>`).join("")}
    <p class="nota">${t.tipo === "R5" ? "Factura rectificativa simplificada" : "Factura simplificada (ticket)"} emitida.</p>
    <footer><button type="button" class="secundario tk-imprimir">🖨 Imprimir ticket</button><button type="button" class="tk-cerrar">Cerrar</button></footer></div>`;
  $(".tk-imprimir", caja).addEventListener("click", () => tkImprimir(t.id));
  $$(".tk-tarjeta", caja).forEach((b) => b.addEventListener("click", () => imagenTarjeta(b.dataset.id, b.dataset.codigo)));
  $(".tk-cerrar", caja).addEventListener("click", () => { cerrarNueva(); alCerrar?.(); });
}

// Panel de pagos mezclados o a deber. Devuelve la lista de pagos o null si se cancela.
function tkPanelPagos(caja, total, forma) {
  return new Promise((resolver) => {
    const filas = forma === "A deber" ? [] : [{ forma: "Efectivo", importe: total }];
    const pintar = () => {
      const pagado = filas.reduce((t, f) => t + (Number(f.importe) || 0), 0);
      caja.innerHTML = `<div class="ag-cita-tarjeta tarjeta tk-pagos" role="dialog" aria-label="Pagos"><header><h3>Cobrar ${euros(total)}</h3></header>
        ${filas.map((f, i) => `<div class="nv-fila"><select data-i="${i}" data-c="forma">${TK_FORMAS.map((x) => `<option${x === f.forma ? " selected" : ""}>${x}</option>`).join("")}</select>
          <input type="number" min="0.01" step="0.01" value="${f.importe}" data-i="${i}" data-c="importe" aria-label="Importe">
          ${f.forma === "Tarjeta regalo" ? `<input data-i="${i}" data-c="codigo" placeholder="Código" value="${esc(f.codigo || "")}">` : ""}
          <button type="button" class="enlace" data-q="${i}" aria-label="Quitar">✕</button></div>`).join("")}
        <p><button type="button" class="secundario" id="tk-mas">+ Añadir pago</button></p>
        <p class="${pagado > total + 0.001 ? "error" : "nota"}">Pagado ${euros(pagado)} · ${pagado >= total - 0.001 ? "completo" : `<b>queda a deber ${euros(total - pagado)}</b> (hace falta elegir cliente)`}</p>
        <footer><button type="button" class="secundario" id="tk-no">Cancelar</button><button type="button" id="tk-ok"${pagado > total + 0.001 ? " disabled" : ""}>Cobrar y emitir ticket</button></footer></div>`;
      $$("[data-c]", caja).forEach((x) => x.addEventListener("change", () => {
        const f = filas[Number(x.dataset.i)];
        f[x.dataset.c] = x.dataset.c === "importe" ? Number(x.value) || 0 : x.value;
        pintar();
      }));
      $$("[data-q]", caja).forEach((b) => b.addEventListener("click", () => { filas.splice(Number(b.dataset.q), 1); pintar(); }));
      $("#tk-mas", caja).addEventListener("click", () => { filas.push({ forma: "Tarjeta", importe: Math.max(0, Math.round((total - pagado) * 100) / 100) }); pintar(); });
      $("#tk-no", caja).addEventListener("click", () => resolver(null));
      $("#tk-ok", caja).addEventListener("click", () => resolver(filas.filter((f) => f.importe > 0).map((f) => ({ forma: f.forma, importe: f.importe, codigo: f.codigo || "" }))));
    };
    pintar();
  });
}

// Lo llama Nueva venta cuando el interruptor está encendido. `volver` repinta la ventana de venta si se cancela.
async function tkCobrar(payload, forma, total, caja, volver, alCerrar) {
  let pagos;
  if (forma === "Mixto" || forma === "A deber") {
    pagos = await tkPanelPagos(caja, total, forma);
    if (pagos === null) { volver(); return; }
  } else {
    pagos = [{ forma, importe: total }];
  }
  try {
    const r = await api("/tickets/cobrar", { method: "POST", body: JSON.stringify({ ...payload, fecha: null, forma_pago: "", pagos }) });
    tkResultado(caja, r, "Cobrado", alCerrar);
  } catch (err) { alert(err.message); volver(); }
}

// Devolución desde la ventana de una venta (caja.js)
async function tkDevolver(ventaId) {
  let t;
  try { t = await api(`/tickets/venta/${ventaId}`); } catch (err) { alert(err.message); return; }
  const hechas = t.devuelto || {};
  const caja = ventanaCaja(`Devolver ${esc(t.numero_serie)}`, `
    <p class="nota">Se emite una factura rectificativa simplificada con la referencia a este ticket. Marca lo que se devuelve.</p>
    <table class="tabla"><thead><tr><th></th><th>Concepto</th><th class="num">Vendido</th><th class="num">Devolver</th><th class="num">Total</th></tr></thead><tbody>
    ${t.lineas.map((l) => { const quedan = l.cantidad - (hechas[l.linea_id] || 0);
      return `<tr><td><input type="checkbox" data-l="${l.linea_id}"${quedan > 0 ? "" : " disabled"}></td><td>${esc(l.concepto)}</td><td class="num">${l.cantidad}</td>
        <td class="num"><input type="number" min="1" max="${quedan}" step="1" value="${quedan}" data-n="${l.linea_id}" ${quedan > 0 ? "" : "disabled"}></td><td class="num">${euros(l.total)}</td></tr>`; }).join("")}
    </tbody></table>
    <label>Motivo <input id="tk-motivo" maxlength="300" placeholder="Obligatorio"></label>
    <label>Se devuelve por <select id="tk-forma"><option value="">Como se pagó</option>${TK_FORMAS.map((x) => `<option>${x}</option>`).join("")}</select></label>
    <p class="error" id="tk-err" role="alert"></p>`,
    `<button type="button" class="cj-ok">Emitir devolución</button>`, "cj-media");
  $(".cj-ok", caja).addEventListener("click", async () => {
    const lineas = $$("[data-l]:checked", caja).map((c) => ({ linea_id: Number(c.dataset.l), cantidad: Number($(`[data-n="${c.dataset.l}"]`, caja).value) }));
    const forma = $("#tk-forma", caja).value;
    try {
      // sin líneas marcadas = todo lo que queda; con forma elegida, el importe lo calcula el servidor
      const cuerpo = { motivo: $("#tk-motivo", caja).value.trim(), lineas };
      if (forma) {
        const calculo = lineas.length ? lineas : t.lineas.filter((l) => l.cantidad - (hechas[l.linea_id] || 0) > 0).map((l) => ({ linea_id: l.linea_id, cantidad: l.cantidad - (hechas[l.linea_id] || 0) }));
        const importe = calculo.reduce((s, c) => { const l = t.lineas.find((x) => x.linea_id === c.linea_id); return s + (l.total * c.cantidad / l.cantidad); }, 0);
        cuerpo.pagos = [{ forma, importe: Math.round(importe * 100) / 100 }];
      }
      const r = await api(`/tickets/${t.id}/devolver`, { method: "POST", body: JSON.stringify(cuerpo) });
      tkResultado(cajaNueva(), r, "Devolución emitida", () => { if (typeof cargarVentasCaja === "function") cargarVentasCaja(); });
    } catch (err) { $("#tk-err", caja).textContent = err.message; }
  });
}

async function tkCobrarDeuda(ventaId, deuda) {
  const forma = prompt(`Forma de pago (${TK_FORMAS.join(", ")})`, "Efectivo");
  if (!forma) return;
  const importe = Number((prompt(`Importe a cobrar (debe ${deuda} €)`, deuda) || "").replace(",", "."));
  if (!(importe > 0)) return;
  try {
    const r = await api(`/tickets/deudas/${ventaId}/cobro`, { method: "POST", body: JSON.stringify({ forma, importe }) });
    alert(`Cobrado ${euros(r.cobrado)}. ${r.queda ? `Queda a deber ${euros(r.queda)}.` : "Deuda saldada."}`);
    cerrarNueva();
  } catch (err) { alert(err.message); }
}

// --- Configuración › Tickets (solo administración) ------------------------------------------------

async function cargarTickets() {
  const caja = $("#tickets-cuerpo");
  let e, ev = null, integ = null;
  try { e = await tkEstado(true); } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  try { ev = await api("/tickets/sistema/eventos"); } catch { /* solo admin */ }
  caja.innerHTML = `
    <div class="tarjeta">
      <h3>Tickets propios de OlivIA ${e.activo ? '<span class="marca-olivia">ENCENDIDOS</span>' : '<span class="nota">apagados</span>'}</h3>
      <p class="nota">OlivIA emite <b>facturas simplificadas</b> (tickets) y sus rectificativas (devoluciones). No emite facturas completas con datos del cliente.
        Enciéndelos <b>solo el día del corte con Koibox</b>: con los dos a la vez habría dos numeraciones legales.</p>
      <form id="tk-form" class="nv-fila" autocomplete="off">
        <label>NIF <input name="nif" value="${esc(e.nif || "")}" maxlength="20"></label>
        <label>Nombre comercial (en el ticket) <input name="nombre_comercial" value="${esc(e.nombre_comercial ?? "Selfie Beauty")}" maxlength="120"></label>
        <label>Razón social <input name="razon_social" value="${esc(e.razon_social || "")}" maxlength="200"></label>
        <label class="nv-ancho">Domicilio <input name="domicilio" value="${esc(e.domicilio || "")}" maxlength="300"></label>
        <label class="nv-ancho">Pie del ticket <input name="pie" value="${esc(e.pie || "")}" maxlength="300"></label>
        <label>Serie tickets <input name="serie_ticket" value="${esc(e.serie_ticket)}" maxlength="6" ${e.tickets ? "disabled" : ""}></label>
        <label>Serie devoluciones <input name="serie_rectificativa" value="${esc(e.serie_rectificativa)}" maxlength="6" ${e.tickets ? "disabled" : ""}></label>
        <label class="casilla"><input type="checkbox" name="con_qr" ${e.con_qr ? "checked" : ""}> Imprimir QR de la AEAT (no hace falta hasta 2028; sin envío a Hacienda el QR no se podría comprobar)</label>
        <button type="submit" class="secundario">Guardar datos</button>
      </form>
      <p class="nota">Tickets emitidos: <b>${e.tickets}</b>${e.ultimo ? ` · último ${esc(e.ultimo)}` : ""}${e.activado_en ? ` · encendido el ${new Date(e.activado_en).toLocaleString("es-ES")}` : ""}</p>
      <p><button type="button" id="tk-interruptor" class="${e.activo ? "secundario" : ""}">${e.activo ? "Apagar tickets propios" : "Encender tickets propios (día del corte)"}</button>
        <button type="button" class="secundario" id="tk-integridad">Comprobar integridad</button>
        <button type="button" class="secundario" id="tk-exportar">Exportar registros</button></p>
      <p class="nota" id="tk-msg" role="status"></p>
    </div>
    ${ev ? `<div class="tarjeta"><h3>Registro de eventos</h3><table class="tabla"><thead><tr><th>Cuándo</th><th>Qué</th><th>Detalle</th><th>Quién</th></tr></thead><tbody>
      ${ev.eventos.slice(0, 30).map((x) => `<tr><td>${esc(x.fecha_hora.replace("T", " ").slice(0, 19))}</td><td>${esc(x.tipo)}</td><td>${esc(x.detalle)}</td><td>${esc(x.usuaria)}</td></tr>`).join("") || `<tr><td colspan="4" class="vacio">Sin eventos todavía.</td></tr>`}
      </tbody></table></div>` : ""}`;
  const msg = (t) => { $("#tk-msg", caja).textContent = t; };
  $("#tk-form", caja).addEventListener("submit", async (ev2) => {
    ev2.preventDefault();
    const f = ev2.target, cuerpo = {};
    for (const k of ["nif", "razon_social", "nombre_comercial", "domicilio", "pie"]) cuerpo[k] = f[k].value;
    if (!f.serie_ticket.disabled) { cuerpo.serie_ticket = f.serie_ticket.value; cuerpo.serie_rectificativa = f.serie_rectificativa.value; }
    cuerpo.con_qr = f.con_qr.checked;
    try { await api("/tickets/ajustes", { method: "PUT", body: JSON.stringify(cuerpo) }); tkCache = null; msg("Guardado."); cargarTickets(); } catch (err) { msg(err.message); }
  });
  $("#tk-interruptor", caja).addEventListener("click", async () => {
    const encender = !e.activo;
    if (encender && !confirm("¿Confirmas que desde ahora los tickets dejan de emitirse en Koibox y se emiten en OlivIA?")) return;
    try { await api("/tickets/ajustes", { method: "PUT", body: JSON.stringify({ activo: encender, confirmo_corte_con_koibox: encender }) }); tkCache = null; cargarTickets(); } catch (err) { msg(err.message); }
  });
  $("#tk-integridad", caja).addEventListener("click", async () => {
    try { const r = await api("/tickets/sistema/integridad"); msg(r.ok ? `Todo correcto: ${r.tickets_revisados} tickets y ${r.eventos_revisados} eventos revisados.` : `PROBLEMAS: ${r.problemas.join(" | ")}`); } catch (err) { msg(err.message); }
  });
  $("#tk-exportar", caja).addEventListener("click", async () => {
    try {
      const r = await api("/tickets/sistema/exportar");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(r, null, 1)], { type: "application/json" }));
      a.download = `registros-tickets-${hoyISO()}.json`;
      a.click();
    } catch (err) { msg(err.message); }
  });
}

(function montarTickets() {
  $("#app").insertAdjacentHTML("beforeend", `<section id="vista-tickets" class="vista modulo" hidden>
    <div class="pestanas config-pestanas">${[["equipo", "Equipo e importación"], ["catalogo", "Catálogo"], ["horarios", "Horarios"], ["tickets", "Tickets"]]
      .map(([v, t]) => `<button class="secundario${v === "tickets" ? " activa" : ""}" data-config="${v}">${t}</button>`).join("")}</div>
    <div id="tickets-cuerpo" class="modulo-cuerpo"></div></section>`);
  $$("#vista-tickets [data-config]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.config)));
  CARGAR_VISTA.tickets = cargarTickets;
  for (const v of ["equipo", "catalogo", "horarios"]) {
    const barra = $(`#vista-${v} .config-pestanas`);
    if (barra) {
      const b = document.createElement("button");
      b.className = "secundario"; b.dataset.config = "tickets"; b.textContent = "Tickets";
      b.addEventListener("click", () => irA("tickets"));
      barra.appendChild(b);
    }
  }
})();
