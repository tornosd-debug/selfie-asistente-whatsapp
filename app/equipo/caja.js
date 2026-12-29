// Caja (como la pantalla de Koibox): días de caja, resumen del día, ingreso, extracción, arqueo/cierre con
// contador de billetes, buscar venta y buscar movimientos. Lo de Koibox llega solo (copia cada 15 min).
// Lo que se apunta aquí es registro interno de OlivIA: sale marcado y no cambia nada en Koibox.

const cj = { desde: "", hasta: "", ventas: { pagina: 1, orden: "fecha", sentido: "desc", filtros: {} },
  opciones: null, servicios: null, resumen: null, ceros: true, pagMov: 1 };
const TIPO_MOV = { apertura: "Apertura de caja", venta: "Venta", deuda: "Abono de deuda", ingreso: "Ingreso",
  extraccion: "Extracción", cuota: "Cuota", otro: "Otro" };

(function montarCaja() {
  const b = document.createElement("button");
  b.dataset.vista = "caja";
  b.textContent = "Caja";
  b.addEventListener("click", () => irA("caja"));
  $(".barra nav").insertBefore(b, $('.barra nav [data-vista="bonos"]') || $("#nav-equipo"));
  $("#app").insertAdjacentHTML("beforeend", `
    <section id="vista-caja" class="vista modulo caja" hidden>
      <div id="cj-principal">
        <div class="modulo-cabecera">
          <h2>Caja</h2>
          <button type="button" class="secundario" id="cj-exportar" hidden>Exportar cajas</button>
        </div>
        <p class="nota">Las ventas y los movimientos de Koibox llegan solos cada 15 minutos. Lo que apuntes aquí (ingresos, extracciones, cierres) es un registro de OlivIA y sale marcado: no cambia nada en Koibox.</p>
        <h3 class="cj-sub">Caja del día</h3>
        <div class="cj-acciones">
          <button type="button" data-accion="ingreso"><span class="cj-ico cj-verde">⬇</span>Ingreso</button>
          <button type="button" data-accion="extraccion"><span class="cj-ico cj-naranja">⬆</span>Extracción</button>
          <button type="button" data-accion="caja2"><span class="cj-ico cj-azul">🗄</span>Caja 2</button>
          <button type="button" data-accion="resumen"><span class="cj-ico cj-azul">👁</span>Resumen</button>
          <button type="button" data-accion="cierre"><span class="cj-ico cj-verde-osc">🔒</span>Arqueo / Cierre</button>
          <button type="button" data-accion="ventas"><span class="cj-ico cj-gris">🔍</span>Buscar venta</button>
          <button type="button" data-accion="movimientos"><span class="cj-ico cj-gris">⇄</span>Buscar movimientos</button>
        </div>
        <details class="tarjeta cj-buscar">
          <summary>🔍 Buscar</summary>
          <form id="cj-fechas" class="cl-filtros">
            <label>Inicio fecha <input type="date" name="desde"></label>
            <label>Fin fecha <input type="date" name="hasta"></label>
            <div class="cl-filtros-botones"><button type="submit">Buscar</button></div>
          </form>
        </details>
        <div id="cj-dias"></div>
      </div>
      <div id="cj-ventas" hidden></div>
    </section>`);
  CARGAR_VISTA.caja = () => {
    $("#cj-exportar").hidden = !tienePermiso("cifras");
    if (!$("#cj-ventas").hidden) return cargarVentasCaja();
    cargarDiasCaja();
  };
  $$("#vista-caja .cj-acciones button").forEach((x) => x.addEventListener("click", () => accionCaja(x.dataset.accion)));
  $("#cj-fechas").addEventListener("submit", (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    cj.desde = f.get("desde") || "";
    cj.hasta = f.get("hasta") || "";
    cargarDiasCaja();
  });
  $("#cj-exportar").addEventListener("click", () => descargarCaja(`/caja/dias/exportar?${new URLSearchParams(rangoCaja())}`, "cajas.csv", $("#cj-exportar")));
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".cj-menu")) $$(".cj-menu-lista").forEach((m) => { m.hidden = true; });
  });
})();

function rangoCaja() {
  const p = {};
  if (cj.desde) p.desde = cj.desde;
  if (cj.hasta) p.hasta = cj.hasta;
  return p;
}

function accionCaja(accion) {
  if (accion === "ingreso" || accion === "extraccion") return ventanaMovimiento(accion);
  if (accion === "caja2") return abrirCaja2();
  if (accion === "resumen") return abrirResumenCaja(hoyISO());
  if (accion === "cierre") return abrirCierreCaja(hoyISO());
  if (accion === "ventas") return abrirBuscarVentas();
  if (accion === "movimientos") return abrirBuscarMovimientos();
}

async function descargarCaja(ruta, nombre, boton) {
  if (boton) boton.disabled = true;
  try {
    const r = await fetch(API + ruta, { headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    if (!r.ok) throw new Error(`Error ${r.status}`);
    const url = URL.createObjectURL(await r.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: nombre });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  } catch (err) { alert(err.message); } finally { if (boton) boton.disabled = false; }
}

function fechaCaja(iso) {
  const t = new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function menuCaja(opciones) {
  return `<div class="cj-menu"><button type="button" class="enlace cj-menu-abrir" aria-label="Opciones">⋮</button>
    <div class="cj-menu-lista" hidden>${opciones.map(([accion, texto]) => `<button type="button" data-menu="${accion}">${texto}</button>`).join("")}</div></div>`;
}

function activarMenus(raiz, manejar) {
  $$(".cj-menu-abrir", raiz).forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    const lista = b.nextElementSibling;
    const abierta = !lista.hidden;
    $$(".cj-menu-lista").forEach((m) => { m.hidden = true; });
    lista.hidden = abierta;
  }));
  $$(".cj-menu-lista [data-menu]", raiz).forEach((b) => b.addEventListener("click", () => {
    b.parentElement.hidden = true;
    manejar(b.dataset.menu, b.closest("[data-id]")?.dataset.id);
  }));
}

// --- Días de caja ---------------------------------------------------------------

async function cargarDiasCaja() {
  const caja = $("#cj-dias");
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const r = await api(`/caja/dias?${new URLSearchParams(rangoCaja())}`);
    const f = $("#cj-fechas");
    f.desde.value = r.desde;
    f.hasta.value = r.hasta;
    if (!r.dias.length) {
      caja.innerHTML = `<p class="vacio">No hay movimientos de caja en estas fechas. La copia de Koibox trae el día de hoy cada 15 minutos y los últimos 7 días cada noche.</p>`;
      return;
    }
    caja.innerHTML = `<table class="tabla cj-tabla"><thead><tr><th>Fecha</th><th class="num">Caja inicial</th><th class="num">Abonos efectivo</th>
      <th class="num">Ingresos</th><th class="num">Extracciones</th><th class="num">Efectivo en caja</th><th class="num">Descuadre</th><th class="num">Caja</th><th></th></tr></thead>
      <tbody>${r.dias.map((d) => `<tr data-id="${d.fecha}">
        <td>${esc(fechaCaja(d.fecha))}</td><td class="num">${euros(d.apertura)}</td><td class="num">${euros(d.abonos_efectivo)}</td>
        <td class="num">${euros(d.ingresos)}${d.olivia.ingresos ? ` <span class="marca-olivia" title="Apuntado en OlivIA">+${euros(d.olivia.ingresos)}</span>` : ""}</td>
        <td class="num">${euros(d.extracciones)}${d.olivia.extracciones ? ` <span class="marca-olivia" title="Apuntado en OlivIA">+${euros(d.olivia.extracciones)}</span>` : ""}</td>
        <td class="num">${euros(d.efectivo_en_caja)}</td>
        <td class="num ${d.descuadre ? "cj-descuadre" : ""}">${d.descuadre == null ? "" : euros(d.descuadre)}${d.cerrada_en_olivia ? ` <span class="marca-olivia" title="Cierre hecho en OlivIA">OlivIA</span>` : ""}</td>
        <td class="num"><b>${euros(d.caja)}</b></td>
        <td>${menuCaja([["detalle", "👁 Detalles de la caja"], ["imprimir", "🖨 Imprimir"], ["cierre", "✎ Arqueo / cierre"]])}</td></tr>`).join("")}</tbody></table>`;
    activarMenus(caja, (accion, fecha) => {
      if (accion === "detalle") abrirResumenCaja(fecha);
      if (accion === "imprimir") abrirResumenCaja(fecha, true);
      if (accion === "cierre") abrirCierreCaja(fecha);
    });
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

// --- Ventanas -------------------------------------------------------------------

function ventanaCaja(titulo, cuerpo, pie = "", clase = "") {
  const caja = cajaNueva();
  caja.innerHTML = `<div class="tarjeta cj-ventana ${clase}" role="dialog" aria-label="${esc(titulo)}">
    <header><h3>${titulo}</h3><button type="button" class="enlace cj-cerrar" aria-label="Cerrar">✕</button></header>
    <div class="cj-cuerpo">${cuerpo}</div>${pie ? `<footer>${pie}</footer>` : ""}</div>`;
  $(".cj-cerrar", caja).addEventListener("click", cerrarNueva);
  caja.onclick = (e) => { if (e.target === caja) cerrarNueva(); };
  return caja;
}

function ventanaMovimiento(tipo) {
  const ingreso = tipo === "ingreso";
  const caja = ventanaCaja(ingreso ? "Ingreso" : "Extracción", `
    <p class="nota">${ingreso ? "Un ingreso es una entrada de dinero en efectivo en la caja del día que no va unida a ninguna venta. Por ejemplo: 20 € para cambio."
      : "Una extracción es una salida de dinero en efectivo de la caja del día que no va unida a ninguna venta. Por ejemplo: 20 € para comprar revistas."}</p>
    <p class="nota"><span class="marca-olivia">OlivIA</span> Se apunta solo en OlivIA; en Koibox hay que hacerlo también mientras se cobre allí.</p>
    <form class="cj-form" id="cj-form-mov">
      <label>Fecha <input type="date" name="fecha" value="${hoyISO()}" required></label>
      <label>Descripción <input name="descripcion" maxlength="300" value="${ingreso ? "Ingreso en caja" : "Extracción en caja"}"></label>
      <label>Importe (€) <input type="number" name="importe" min="0.01" step="0.01" required></label>
      <p class="error" role="alert"></p>
    </form>`, `<button type="submit" form="cj-form-mov">💾 Guardar</button>`, "cj-estrecha");
  $("#cj-form-mov", caja).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api("/caja/movimientos", { method: "POST", body: JSON.stringify({ tipo, fecha: f.get("fecha"), descripcion: f.get("descripcion"), importe: Number(f.get("importe")) }) });
      cerrarNueva();
      cargarDiasCaja();
    } catch (err) { $(".error", caja).textContent = err.message; }
  });
  $("[name=importe]", caja).focus();
}

async function abrirResumenCaja(fecha, imprimir = false) {
  const caja = ventanaCaja(`Resumen de caja · ${esc(fechaCaja(fecha))}`, `<p class="nota">Cargando…</p>`,
    `<button type="button" class="cj-imprimir">🖨 Imprimir</button>`, "cj-ancha");
  $(".cj-imprimir", caja).addEventListener("click", () => imprimirCaja($(".cj-ventana", caja)));
  try {
    cj.resumen = await api(`/caja/dia/${fecha}`);
    cj.pagMov = 1;
    pintarResumenCaja(caja);
    if (imprimir) imprimirCaja($(".cj-ventana", caja));
  } catch (err) { $(".cj-cuerpo", caja).innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function pintarResumenCaja(caja) {
  const r = cj.resumen;
  const movs = r.movimientos.filter((m) => cj.ceros || m.importe !== 0);
  const paginas = Math.max(1, Math.ceil(movs.length / 50));
  cj.pagMov = Math.min(cj.pagMov, paginas);
  const trozo = movs.slice((cj.pagMov - 1) * 50, cj.pagMov * 50);
  const filas = (obj, extra = "") => Object.entries(obj).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${euros(v)}</td></tr>`).join("") + extra;
  $(".cj-cuerpo", caja).innerHTML = `
    <div class="cj-cifras">
      <div class="tarjeta"><span class="nota">Caja del día</span><b>${euros(r.caja_del_dia)}</b></div>
      <div class="tarjeta"><span class="nota">Efectivo en caja</span><b>${euros(r.efectivo_en_caja)}</b></div>
    </div>
    ${r.olivia.ingresos || r.olivia.extracciones ? `<p class="nota"><span class="marca-olivia">OlivIA</span> Apuntado solo en OlivIA, fuera de estas cuentas: ingresos ${euros(r.olivia.ingresos)}, extracciones ${euros(r.olivia.extracciones)}.</p>` : ""}
    <label class="casilla cj-ceros"><input type="checkbox" ${cj.ceros ? "checked" : ""}> Mostrar importes a 0</label>
    <h4>Movimientos de caja</h4>
    ${trozo.length ? `<div class="cj-scroll"><table class="tabla"><thead><tr><th>Hora</th><th>Tipo</th><th>Descripción</th><th class="num">Importe</th><th class="num">Importe venta</th><th class="num">Impuestos venta</th><th>Forma de pago</th><th>Empleado</th></tr></thead>
      <tbody>${trozo.map((m) => `<tr class="${m.tipo === "venta" ? "cj-venta" : ""}" ${m.venta_id ? `data-venta="${m.venta_id}"` : ""}>
        <td>${esc(m.hora)}</td><td>${esc(TIPO_MOV[m.tipo] || m.tipo)}${m.de_olivia ? ` <span class="marca-olivia">OlivIA</span>` : ""}</td>
        <td>${esc(m.descripcion)}</td><td class="num">${euros(m.importe)}</td><td class="num">${m.importe_venta == null ? "" : euros(m.importe_venta)}</td>
        <td class="num">${m.impuestos_venta == null ? "" : euros(m.impuestos_venta)}</td><td>${esc(m.forma_pago)}</td><td>${esc(m.empleado)}</td></tr>`).join("")}</tbody></table></div>
      ${paginas > 1 ? `<div class="cl-paginas"><button type="button" class="enlace" data-pag="-1" ${cj.pagMov === 1 ? "disabled" : ""}>‹</button>${(cj.pagMov - 1) * 50 + 1}-${Math.min(cj.pagMov * 50, movs.length)} de ${movs.length}<button type="button" class="enlace" data-pag="1" ${cj.pagMov === paginas ? "disabled" : ""}>›</button></div>` : ""}`
      : `<p class="vacio">Sin movimientos este día.</p>`}
    <div class="cj-dos">
      <div><h4>Ventas</h4><table class="tabla">${filas(r.ventas_por_forma, `<tr><td>Importe deudas generadas</td><td class="num">${euros(r.deudas_generadas)}</td></tr>`)}</table></div>
      <div><h4>Abonos de deudas</h4><table class="tabla">${filas(r.abonos_por_forma, `<tr class="cj-total"><td>Total</td><td class="num">${euros(r.abonos_total)}</td></tr>`)}</table></div>
    </div>
    <h4>Empleados ${r.empleados_estimado ? `<span class="nota" title="Koibox no da el importe de cada servicio: se reparte el total de cada ticket según el precio de catálogo">(importes aproximados)</span>` : ""}</h4>
    ${r.empleados.length ? `<table class="tabla"><thead><tr><th>Empleado</th><th class="num">Ventas</th><th class="num">Conceptos</th></tr></thead>
      <tbody>${r.empleados.map((e) => `<tr><td>${esc(e.empleado)}</td><td class="num">${euros(e.ventas)}</td><td class="num">${e.conceptos}</td></tr>`).join("")}</tbody></table>` : `<p class="nota">Sin ventas.</p>`}`;
  $(".cj-ceros input", caja).addEventListener("change", (e) => { cj.ceros = e.target.checked; pintarResumenCaja(caja); });
  $$("[data-pag]", caja).forEach((b) => b.addEventListener("click", () => { cj.pagMov += Number(b.dataset.pag); pintarResumenCaja(caja); }));
  $$("tr[data-venta]", caja).forEach((tr) => tr.addEventListener("click", () => verVentaCaja(tr.dataset.venta)));
}

function imprimirCaja(nodo, titulo = "Caja") {
  const v = window.open("", "_blank", "width=900,height=700");
  if (!v) return;
  const copia = nodo.cloneNode(true);
  $$("button, input[type=checkbox], .cj-menu", copia).forEach((x) => x.remove());
  v.document.write(`<!doctype html><html lang="es"><head><meta charset="utf-8"><title>${esc(titulo)}</title>
    <style>body{font:13px system-ui,sans-serif;margin:16px;color:#222}table{width:100%;border-collapse:collapse;margin:.4rem 0}th,td{text-align:left;padding:4px 6px;border-bottom:1px solid #ddd}
    .num{text-align:right}.cj-cifras,.cj-dos{display:flex;gap:16px}.cj-cifras>div,.cj-dos>div{flex:1}.cj-cifras b{display:block;font-size:20px}
    .marca-olivia{font-size:10px;border:1px solid #888;border-radius:4px;padding:0 3px}.nota{color:#666}h3{margin:0 0 8px}</style></head>
    <body>${copia.innerHTML}</body></html>`);
  v.document.close();
  v.focus();
  v.print();
}

// --- Arqueo / cierre ----------------------------------------------------------------

// Billetes: de 5 € para arriba; monedas: de 2 € para abajo
const esBillete = (b) => Number(b) >= 5;
const BILLETES = ["0.01", "0.02", "0.05", "0.1", "0.2", "0.5", "1", "2", "5", "10", "20", "50", "100", "200", "500"];

async function abrirCierreCaja(fecha) {
  const caja = ventanaCaja(`Cierre de caja ${new Date(fecha + "T12:00:00").toLocaleDateString("es-ES")}`, `<p class="nota">Cargando…</p>`,
    `<button type="submit" form="cj-form-cierre">💾 Guardar</button>`);
  let r;
  try { r = await api(`/caja/dia/${fecha}`); } catch (err) { $(".cj-cuerpo", caja).innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const a = r.arqueo, c = r.cierre;
  const recuento = { ...(c?.recuento || {}) };
  const fila = (b) => `<label class="cj-billete"><span>${b.replace(".", ",")}</span><input type="number" min="0" step="1" data-b="${b}" value="${recuento[b] || ""}" placeholder="0"></label>`;
  $(".cj-cuerpo", caja).innerHTML = `
    <p class="nota">En el arqueo/cierre de caja cuentan todos los movimientos de caja en efectivo: ventas, abonos de deudas, apertura de caja, ingresos y extracciones (los de Koibox).</p>
    ${a.caja_inicial_origen === "koibox" ? "" : `<p class="nota">Koibox no da la caja inicial a otros programas: OlivIA usa la «caja siguiente jornada» del último cierre hecho aquí, o la que escribas en «Caja inicial».</p>`}
    <p class="nota"><span class="marca-olivia">OlivIA</span> El cierre se guarda solo en OlivIA; mientras se cobre en Koibox, ciérrala también allí.${c ? ` Último guardado por ${esc(c.hecho_por)}.` : ""}</p>
    ${a.pagos_proveedor ? `<p class="nota">La cantidad teórica ya descuenta ${euros(a.pagos_proveedor)} pagados a proveedores en efectivo desde esta caja (se ven en Control › Gastos).</p>` : ""}
    <div class="cj-cifras">
      <div class="tarjeta"><span class="nota">Cantidad teórica</span><b class="cj-teorico-valor">${euros(a.efectivo_teorico)}</b></div>
      <div class="tarjeta"><span class="nota cj-descuadre-titulo">Descuadre</span><b class="cj-descuadre-valor"></b></div>
    </div>
    <form id="cj-form-cierre" class="cj-dos">
      <div>
        <h4>Resumen arqueo</h4>
        <div class="tarjeta cj-form">
          <div class="cj-recuento">
            <h5>Billetes</h5><div class="cj-billetes">${BILLETES.filter(esBillete).map(fila).join("")}</div>
            <h5>Monedas</h5><div class="cj-billetes">${BILLETES.filter((b) => !esBillete(b)).map(fila).join("")}</div>
          </div>
          <label>Retirada (el sobre va a la caja 2 hasta llevarlo al banco) <input type="number" name="retirada" min="0" step="0.01" value="${c ? c.retirada : 0}"></label>
          <table class="tabla cj-suma"><tr><td>Billetes</td><td class="num cj-s-billetes"></td></tr><tr><td>Monedas</td><td class="num cj-s-monedas"></td></tr>
            <tr><td>Retirada (sobre a la caja 2)</td><td class="num cj-s-retirada"></td></tr>
            ${a.traspaso_caja2 ? `<tr><td>Cambio pasado a la caja 2 hoy</td><td class="num">${euros(a.traspaso_caja2)}</td></tr>` : ""}
            <tr><th>Cantidad real (suma)</th><th class="num cj-s-real"></th></tr></table>
          <label>Caja siguiente jornada <input type="number" name="siguiente_jornada" min="0" step="0.01" value="${c ? c.siguiente_jornada : 0}" required></label>
        </div>
        <h4>Ventas y abonos con tarjeta</h4>
        <div class="tarjeta cj-form">
          <label>Cantidad teórica <input type="number" value="${a.tarjeta_teorica}" disabled></label>
          <label>Cantidad real <input type="number" name="tarjeta_real" min="0" step="0.01" value="${c ? c.tarjeta_real : a.tarjeta_teorica}" required></label>
        </div>
      </div>
      <div>
        <h4>Ventas en efectivo</h4>
        <table class="tabla"><tr><td>Importe tickets</td><td class="num">${euros(a.importe_tickets)}</td></tr><tr><td>Importe abonos</td><td class="num">${euros(a.importe_abonos)}</td></tr></table>
        <h4>Movimientos no asociados a ventas</h4>
        <table class="tabla"><tr><td>Caja inicial${a.caja_inicial_origen === "cierre anterior" ? ` <span class="nota">(del cierre anterior)</span>` : ""}</td><td class="num">${a.caja_inicial_origen === "koibox" ? euros(a.caja_inicial)
          : `<input type="number" name="caja_inicial" min="0" step="0.01" value="${a.caja_inicial}" class="cj-inicial" aria-label="Caja inicial">`}</td></tr><tr><td>Importe ingresos</td><td class="num">${euros(a.ingresos)}</td></tr><tr><td>Importe extracciones</td><td class="num">${euros(a.extracciones)}</td></tr></table>
      </div>
      <label class="cj-ancho">Observaciones <textarea name="observaciones" rows="3" maxlength="2000">${esc(c?.observaciones || "")}</textarea></label>
      <p class="error cj-ancho" role="alert"></p>
    </form>`;
  const form = $("#cj-form-cierre", caja);
  const teorico = () => Math.round((a.efectivo_teorico - a.caja_inicial
    + (form.caja_inicial ? Number(form.caja_inicial.value || 0) : a.caja_inicial)) * 100) / 100;
  const redondeo = (n) => Math.round(n * 100) / 100;
  const sumas = () => {
    let bi = 0, mo = 0;
    $$("[data-b]", form).forEach((i) => {
      const n = Math.max(0, Math.floor(Number(i.value || 0)));
      if (n) recuento[i.dataset.b] = n; else delete recuento[i.dataset.b];
      if (esBillete(i.dataset.b)) bi += Number(i.dataset.b) * n; else mo += Number(i.dataset.b) * n;
    });
    const re = Math.max(0, Number(form.retirada.value || 0));
    return { bi: redondeo(bi), mo: redondeo(mo), re: redondeo(re), real: redondeo(bi + mo + re + (a.traspaso_caja2 || 0)) };
  };
  const descuadre = () => {
    const s = sumas();
    $(".cj-s-billetes", caja).textContent = euros(s.bi); $(".cj-s-monedas", caja).textContent = euros(s.mo);
    $(".cj-s-retirada", caja).textContent = euros(s.re); $(".cj-s-real", caja).textContent = euros(s.real);
    $(".cj-teorico-valor", caja).textContent = euros(teorico());
    const d = redondeo(s.real - teorico());
    $(".cj-descuadre-valor", caja).textContent = euros(d);
    $(".cj-descuadre-valor", caja).classList.toggle("cj-descuadre", d !== 0);
  };
  form.addEventListener("input", (e) => { if (e.target.matches("[data-b], [name=retirada]")) descuadre(); });
  if (form.caja_inicial) form.caja_inicial.addEventListener("input", descuadre);
  descuadre();
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(form);
    try {
      await api(`/caja/cierre/${fecha}`, { method: "PUT", body: JSON.stringify({
        retirada: sumas().re, tarjeta_real: Number(f.get("tarjeta_real")),
        siguiente_jornada: Number(f.get("siguiente_jornada")), recuento,
        caja_inicial: form.caja_inicial && (a.caja_inicial_origen === "a mano" || Number(form.caja_inicial.value || 0) !== a.caja_inicial)
          ? Number(form.caja_inicial.value || 0) : null, observaciones: f.get("observaciones") || "" }) });
      try { imprimirCierre(fecha, r, sumas().re, Number(f.get("siguiente_jornada"))); } catch { /* la impresión no debe impedir el cierre */ }
      cerrarNueva();
      if (estado.vista === "caja") cargarDiasCaja();
    } catch (err) { $(".error", form).textContent = err.message; }
  });
}

// Ticket del cierre: fecha (lunes 4/01/27), facturación del día y la retirada en doble altura (rollo de 80 mm).
function imprimirCierre(fecha, r, retirada, siguiente) {
  const [y, m, d] = fecha.split("-").map(Number);
  const dia = new Date(y, m - 1, d).toLocaleDateString("es-ES", { weekday: "long" });
  const txt = `${dia.charAt(0).toUpperCase()}${dia.slice(1)} ${d}/${String(m).padStart(2, "0")}/${String(y).slice(2)}`;
  const hora = new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  const ef = r.ventas_por_forma?.Efectivo || 0, ta = r.ventas_por_forma?.Tarjeta || 0;
  const otros = Math.round((r.caja_del_dia - ef - ta) * 100) / 100;
  const fila = (n, v) => `<tr><td>${n}</td><td class="n">${euros(v)}</td></tr>`;
  const marco = document.createElement("iframe");
  marco.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  document.body.appendChild(marco);
  marco.onload = () => { marco.contentWindow.focus(); marco.contentWindow.print(); setTimeout(() => marco.remove(), 60000); };
  marco.srcdoc = `<!doctype html><html lang="es"><meta charset="utf-8"><title>Cierre de caja</title>
<style>@page{size:80mm auto;margin:3mm}body{font:13px/1.4 monospace;width:74mm;margin:0 auto;color:#000}
.c{text-align:center}table{width:100%;border-collapse:collapse}.n{text-align:right;white-space:nowrap}
.dob{display:block;font-size:30px;font-weight:bold;line-height:1.1;margin:4px 0}hr{border:0;border-top:1px dashed #000}</style>
<p class="c"><b style="font-size:15px">SELFIE BEAUTY</b><br>CIERRE DE CAJA<br>${esc(txt)}  ${hora}</p><hr>
<table><tr><td><b>Facturación del día</b></td><td class="n"><b>${euros(r.caja_del_dia)}</b></td></tr>
${fila("&nbsp;&nbsp;Efectivo", ef)}${fila("&nbsp;&nbsp;Tarjeta", ta)}${otros ? fila("&nbsp;&nbsp;Otros", otros) : ""}</table><hr>
<p class="c">RETIRADA<span class="dob">${euros(retirada)}</span></p><hr>
<table>${fila("Caja siguiente jornada", siguiente)}</table>
<p>Cerrado por: ${esc(estado.yo?.nombre || "")}</p></html>`;
}

// --- Caja 2: cambio y sobres ---------------------------------------------------------

const nombreBillete = (b) => `${b.replace(".", ",")} €`;

async function abrirCaja2() {
  const caja = ventanaCaja("Caja 2", `<p class="nota">Cargando…</p>`, "", "cj-media");
  const pintar = async () => {
    let r;
    try { r = await api("/caja2"); } catch (err) { $(".cj-cuerpo", caja).innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    const comp = Object.entries(r.composicion).sort((x, y) => Number(y[0]) - Number(x[0]));
    const puede = tienePermiso("caja");
    const campo = (b) => `<label class="cj-billete"><span>${b.replace(".", ",")}</span><input type="number" min="0" step="1" data-t="${b}" placeholder="0"></label>`;
    $(".cj-cuerpo", caja).innerHTML = `
      <p class="nota">La caja 2 tiene dos cosas separadas: los <b>sobres</b> de retirada del arqueo, que solo esperan a que los lleves al banco, y el <b>efectivo de caja 2</b>, el exceso de monedas y billetes que no caben en la caja 1. Los pagos y adelantos salen siempre de los sobres, nunca del efectivo de caja 2, que solo sirve para el cambio entre las dos cajas.</p>
      <section class="tarjeta cj-bloque cj-sobres">
      <h3>📨 Sobres (van al banco)</h3>
      <div class="cj-cifras"><div class="tarjeta"><span class="nota">Sobres sin llevar al banco</span><b>${euros(r.en_sobres)}</b></div></div>
      <h4>Pendientes de llevar al banco</h4>
      ${r.sobres_pendientes.length ? `<table class="tabla"><tbody>${r.sobres_pendientes.map((m) => `<tr>
        <td>${esc(fechaCaja(m.fecha))}</td><td>${esc(m.hecho_por)}</td><td class="num"><b>${euros(m.pendiente)}</b>${m.sacado ? ` <span class="nota">(de ${euros(m.importe)}; sacado ${euros(m.sacado)})</span>` : ""}</td>
        <td>${puede ? `<button type="button" class="secundario" data-banco="${m.id}">Llevado al banco</button>` : ""}</td></tr>`).join("")}</tbody></table>`
        : `<p class="vacio">No hay sobres pendientes.</p>`}
      ${r.sobres_llevados.length ? `<details><summary>Sobres ya llevados al banco (últimos ${r.sobres_llevados.length})</summary><table class="tabla"><tbody>${r.sobres_llevados.map((m) => `<tr>
        <td>${esc(fechaCaja(m.fecha))}</td><td class="num">${euros(m.importe)}</td><td>Banco el ${new Date(m.llevado_banco + "T12:00:00").toLocaleDateString("es-ES")}${m.llevado_por ? ` · ${esc(m.llevado_por)}` : ""}</td>
        <td>${puede ? `<button type="button" class="enlace" data-deshacer="${m.id}">Deshacer</button>` : ""}</td></tr>`).join("")}</tbody></table></details>` : ""}
      ${puede ? `<h4>Pagar, dar un adelanto o llevar al banco (siempre desde los sobres)</h4>
      <form id="cj-form-extraccion" class="cj-form">
        <label>Motivo <select name="motivo"><option value="pago">Pago (proveedor, gasto…)</option><option value="adelanto">Adelanto a una trabajadora</option><option value="banco">A banco (elegir los días de sobres)</option></select></label>
        <label class="cj-ext-adelanto" hidden>Trabajadora <select name="profesional_id">${r.trabajadoras.map((p) => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("")}</select></label>
        <label class="cj-ext-adelanto" hidden>Se resta en la nómina de <input type="month" name="mes_descuento" value="${hoyISO().slice(0, 7)}"></label>
        <fieldset class="cj-ext-banco" hidden><legend>Marca los días de sobres que llevas al banco</legend>
          ${r.sobres_pendientes.length ? r.sobres_pendientes.map((m) => `<label><input type="checkbox" data-sobre="${m.id}"> ${esc(fechaCaja(m.fecha))} · <b>${euros(m.pendiente)}</b></label>`).join("<br>")
            : `<span class="vacio">No hay sobres pendientes.</span>`}
          <p>Total marcado: <b class="cj-banco-total">0,00 €</b></p></fieldset>
        <label class="cj-ext-dinero">Sale del sobre <select name="sobre_id" required>${r.sobres_pendientes.map((m) => `<option value="${m.id}">Sobre del ${new Date(m.fecha + "T12:00:00").toLocaleDateString("es-ES")} (quedan ${euros(m.pendiente)})</option>`).join("")}</select></label>
        <label>Fecha <input type="date" name="fecha" value="${hoyISO()}" required></label>
        <label class="cj-ext-dinero">Importe (€) <input type="number" name="importe" min="0.01" step="0.01"></label>
        <label class="cj-ext-dinero">Descripción <input name="descripcion" maxlength="300" placeholder="Opcional"></label>
        <p class="error cj-err-ext" role="alert"></p>
        <button type="submit">💾 Sacar</button></form>` : ""}
      ${(() => {
        const ad = r.movimientos.filter((m) => m.motivo === "adelanto");
        return ad.length ? `<h4>Adelantos a trabajadoras (se restan en la nómina)</h4><table class="tabla"><tbody>${ad.map((m) => `<tr>
          <td>${esc(m.profesional)}</td><td class="num">${euros(m.importe)}</td><td>Nómina de ${esc(m.mes_descuento || "")}</td>
          <td>${m.descontado ? `✔ descontado` : `<b>por descontar</b>`}</td>
          <td>${puede ? `<button type="button" class="enlace" data-descontado="${m.id}" data-valor="${m.descontado ? 0 : 1}">${m.descontado ? "Desmarcar" : "Marcar descontado"}</button>${m.descontado ? "" : ` <button type="button" class="enlace" data-sacar="${m.id}">Quitar</button>`}` : ""}</td></tr>`).join("")}</tbody></table>` : "";
      })()}
      ${(() => {
        const sal = r.movimientos.filter((m) => m.tipo === "extraccion" && m.motivo !== "adelanto");
        return sal.length ? `<h4>Pagos hechos con sobres</h4><table class="tabla"><tbody>${sal.map((m) => `<tr><td>${esc(fechaCaja(m.fecha))}</td><td>${esc(m.descripcion)}</td><td class="num">−${euros(m.importe)}</td>
          <td>${puede ? `<button type="button" class="enlace" data-sacar="${m.id}">Quitar</button>` : ""}</td></tr>`).join("")}</tbody></table>` : "";
      })()}
      </section>
      <section class="tarjeta cj-bloque cj-efectivo2">
      <h3>💰 Efectivo de caja 2 (exceso de monedas y billetes)</h3>
      <div class="cj-cifras"><div class="tarjeta"><span class="nota">Efectivo en caja 2</span><b>${euros(r.cambio)}</b></div></div>
      <h4>Billetes y monedas que hay</h4>
      ${comp.length ? `<p>${comp.map(([k, n]) => `<span class="marca-olivia">${n} × ${nombreBillete(k)}</span>`).join(" ")}</p>` : `<p class="vacio">Sin billetes ni monedas contados.</p>`}
      ${puede ? `<form id="cj-form-traspaso" class="cj-form">
        <label>Movimiento <select name="sentido"><option value="a_caja2">Pasar de la caja 1 a la caja 2 (me sobra cambio)</option>
          <option value="a_caja1">Pasar de la caja 2 a la caja 1 (necesito cambio)</option></select></label>
        <label>Fecha <input type="date" name="fecha" value="${hoyISO()}" required></label>
        <div class="cj-recuento"><h5>Billetes</h5><div class="cj-billetes">${BILLETES.filter(esBillete).map(campo).join("")}</div>
        <h5>Monedas</h5><div class="cj-billetes">${BILLETES.filter((b) => !esBillete(b)).map(campo).join("")}</div></div>
        <p>Total: <b class="cj-t-total">0,00 €</b></p>
        <p class="nota">Si ese día ya hiciste el arqueo, se recalcula solo.</p>
        <p class="error" role="alert"></p>
        <button type="submit">💾 Apuntar</button></form>` : ""}
      ${r.movimientos.filter((m) => m.tipo.startsWith("cambio")).length ? `<h4>Día a día del efectivo (últimos 90 días)</h4><table class="tabla"><tbody>${r.movimientos.filter((m) => m.tipo.startsWith("cambio")).map((m) => {
        const que = m.tipo === "sobre" ? `Sobre del cierre${m.llevado_banco ? ` · llevado al banco el ${new Date(m.llevado_banco + "T12:00:00").toLocaleDateString("es-ES")}` : ""}`
          : m.tipo === "cambio_entra" ? "Cambio a caja 2" : m.tipo === "cambio_sale" ? "Cambio a caja 1"
          : m.motivo === "adelanto" ? `Adelanto a ${m.profesional}` : `Pago${m.descripcion && m.descripcion !== "Pago desde la caja 2" ? `: ${m.descripcion}` : ""}`;
        const saca = "";
        const quita = puede && (m.tipo === "extraccion" ? `data-sacar="${m.id}"` : m.tipo.startsWith("cambio") ? `data-quitar="${m.id}"` : "");
        return `<tr><td>${esc(fechaCaja(m.fecha))}</td><td>${esc(que)}${saca}</td><td class="num">${m.tipo === "extraccion" || m.tipo === "cambio_sale" ? "−" : ""}${euros(m.importe)}</td>
          <td>${esc(Object.entries(m.recuento).map(([k, n]) => `${n}×${k.replace(".", ",")}`).join(" "))}</td>
          <td>${quita ? `<button type="button" class="enlace" ${quita}>Quitar</button>` : ""}</td></tr>`;
      }).join("")}</tbody></table>` : ""}
      </section>`;
    const accion = async (fn, sel = ".error") => { try { await fn(); await pintar(); if (estado.vista === "caja") cargarDiasCaja(); } catch (err) { const e = $(sel, caja); if (e) e.textContent = err.message; else alert(err.message); } };
    $$("[data-banco]", caja).forEach((b) => b.addEventListener("click", () => accion(() =>
      api(`/caja2/sobres/${b.dataset.banco}/banco`, { method: "PUT", body: JSON.stringify({ fecha: hoyISO() }) }))));
    $$("[data-deshacer]", caja).forEach((b) => b.addEventListener("click", () => accion(() =>
      api(`/caja2/sobres/${b.dataset.deshacer}/banco`, { method: "DELETE" }))));
    $$("[data-quitar]", caja).forEach((b) => b.addEventListener("click", () => accion(() =>
      api(`/caja2/traspasos/${b.dataset.quitar}`, { method: "DELETE" }))));
    $$("[data-sacar]", caja).forEach((b) => b.addEventListener("click", () => accion(() =>
      api(`/caja2/extracciones/${b.dataset.sacar}`, { method: "DELETE" }))));
    $$("[data-descontado]", caja).forEach((b) => b.addEventListener("click", () => accion(() =>
      api(`/caja2/adelantos/${b.dataset.descontado}/descontado`, { method: "PUT", body: JSON.stringify({ descontado: b.dataset.valor === "1" }) }))));
    const ext = $("#cj-form-extraccion", caja);
    if (ext) {
      const mostrar = () => {
        const banco = ext.motivo.value === "banco";
        $$(".cj-ext-adelanto", ext).forEach((x) => { x.hidden = ext.motivo.value !== "adelanto"; });
        $(".cj-ext-banco", ext).hidden = !banco;
        $$(".cj-ext-dinero", ext).forEach((x) => { x.hidden = banco; });
        ext.importe.required = !banco;
        ext.sobre_id.required = !banco;
      };
      const marcados = () => $$("[data-sobre]:checked", ext).map((i) => Number(i.dataset.sobre));
      ext.addEventListener("change", (e) => {
        if (e.target.matches("[data-sobre]")) {
          const suma = r.sobres_pendientes.filter((m) => marcados().includes(m.id)).reduce((a, m) => a + m.pendiente, 0);
          $(".cj-banco-total", ext).textContent = euros(Math.round(suma * 100) / 100);
        }
      });
      ext.motivo.addEventListener("change", mostrar);
      mostrar();
      ext.addEventListener("submit", (e) => {
        e.preventDefault();
        if (ext.motivo.value === "banco") {
          const ids = marcados();
          if (!ids.length) { $(".cj-err-ext", caja).textContent = "Marca al menos un día de sobres."; return; }
          accion(() => api("/caja2/banco", { method: "POST", body: JSON.stringify({ sobre_ids: ids, fecha: ext.fecha.value }) }), ".cj-err-ext");
          return;
        }
        const adelanto = ext.motivo.value === "adelanto";
        accion(() => api("/caja2/extracciones", { method: "POST", body: JSON.stringify({
          motivo: ext.motivo.value, fecha: ext.fecha.value, importe: Number(ext.importe.value), descripcion: ext.descripcion.value,
          sobre_id: Number(ext.sobre_id.value),
          profesional_id: adelanto ? Number(ext.profesional_id.value) : null, mes_descuento: adelanto ? ext.mes_descuento.value : null }) }), ".cj-err-ext");
      });
    }
    const form = $("#cj-form-traspaso", caja);
    if (!form) return;
    const cuenta = () => {
      const rec = {};
      let total = 0;
      $$("[data-t]", form).forEach((i) => { const n = Math.max(0, Math.floor(Number(i.value || 0))); if (n) { rec[i.dataset.t] = n; total += Number(i.dataset.t) * n; } });
      return { rec, total: Math.round(total * 100) / 100 };
    };
    form.addEventListener("input", () => { $(".cj-t-total", form).textContent = euros(cuenta().total); });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const { rec, total } = cuenta();
      if (!total) { $(".error", form).textContent = "Cuenta los billetes y monedas que pasas."; return; }
      accion(() => api("/caja2/traspasos", { method: "POST", body: JSON.stringify({ sentido: form.sentido.value, fecha: form.fecha.value, recuento: rec }) }));
    });
  };
  pintar();
}

// --- Buscar ventas (pantalla aparte, como Koibox) -------------------------------------------

async function opcionesCaja() {
  if (!cj.opciones) cj.opciones = await api("/caja/opciones").catch(() => ({ formas_pago: [], categorias: [] }));
  if (!cj.servicios) cj.servicios = await api("/catalogo/servicios").then((r) => r.categorias.flatMap((c) => c.servicios)).catch(() => []);
  if (!estado.profesionales?.length) estado.profesionales = await api("/profesionales").catch(() => []);
}

async function abrirBuscarVentas() {
  await opcionesCaja();
  $("#cj-principal").hidden = true;
  const v = $("#cj-ventas");
  v.hidden = false;
  const hoy = hoyISO();
  const hace = new Date(Date.now() - 90 * 864e5).toISOString().slice(0, 10);
  const lista = (nombre, opciones) => `<select name="${nombre}"><option value="">Todos</option>${opciones}</select>`;
  v.innerHTML = `
    <div class="modulo-cabecera">
      <button type="button" class="enlace" id="cj-volver">← Caja</button>
      <h2>Buscar ventas <small id="cj-ventas-total" class="nota"></small></h2>
      <button type="button" class="secundario" id="cj-exportar-ventas" ${tienePermiso("cifras") ? "" : "hidden"}>Exportar ventas</button>
    </div>
    <details class="tarjeta cj-buscar" open>
      <summary>🔍 Buscar</summary>
      <form id="cj-filtros-ventas" class="cl-filtros">
        <label>Número de ticket <input name="ticket"></label>
        <label>Inicio fecha <input type="date" name="desde" value="${hace}"></label>
        <label>Fin fecha <input type="date" name="hasta" value="${hoy}"></label>
        <label>Importe mín. (ticket) <input type="number" name="importe_min" step="0.01"></label>
        <label>Importe máx. (ticket) <input type="number" name="importe_max" step="0.01"></label>
        <label>Empleados ${lista("empleado_id", (estado.profesionales || []).map((p) => `<option value="${p.id}">${esc(p.nombre)}</option>`).join(""))}</label>
        <label>Nombre cliente <input name="nombre"></label>
        <label>Primer apellido <input name="apellido1"></label>
        <label>Segundo apellido <input name="apellido2"></label>
        <label>Categorías ${lista("categoria", cj.opciones.categorias.map((c) => `<option>${esc(c)}</option>`).join(""))}</label>
        <label>Servicio <input name="servicio" list="cj-lista-servicios" placeholder="Escribe y elige"></label>
        <label>Producto o concepto <input name="concepto"></label>
        <label>Pagado <select name="pagado"><option value="">Todos</option><option value="si">Sí</option><option value="no">No (con deuda)</option></select></label>
        <label>Forma de pago ${lista("forma_pago", cj.opciones.formas_pago.map((f) => `<option>${esc(f)}</option>`).join(""))}</label>
        <label>Origen <select name="origen"><option value="">Koibox y OlivIA</option><option value="koibox">Solo Koibox</option><option value="olivia">Solo OlivIA (no es ticket)</option></select></label>
        <datalist id="cj-lista-servicios">${cj.servicios.map((s) => `<option value="${esc(s.nombre)}">`).join("")}</datalist>
        <div class="cl-filtros-botones"><button type="submit">🔍 Buscar</button><button type="button" class="secundario" id="cj-limpiar-ventas">Limpiar filtros</button></div>
      </form>
    </details>
    <p class="nota">Los importes mínimo y máximo miran el total del ticket. Imprimir factura, enviar por email y la venta rectificativa siguen en Koibox.</p>
    <div id="cj-tabla-ventas"></div>`;
  $("#cj-volver").addEventListener("click", () => { v.hidden = true; $("#cj-principal").hidden = false; cargarDiasCaja(); });
  const form = $("#cj-filtros-ventas");
  form.addEventListener("submit", (e) => { e.preventDefault(); cj.ventas.filtros = leerFiltrosVentas(); cj.ventas.pagina = 1; cargarVentasCaja(); });
  $("#cj-limpiar-ventas").addEventListener("click", () => { form.reset(); cj.ventas.filtros = leerFiltrosVentas(); cj.ventas.pagina = 1; cargarVentasCaja(); });
  $("#cj-exportar-ventas").addEventListener("click", () => descargarCaja(`/caja/ventas/exportar?${consultaVentas(false)}`, "ventas.csv", $("#cj-exportar-ventas")));
  cj.ventas.filtros = leerFiltrosVentas();
  cj.ventas.pagina = 1;
  cargarVentasCaja();
}

function leerFiltrosVentas() {
  const form = $("#cj-filtros-ventas");
  const p = new URLSearchParams();
  for (const [k, val] of new FormData(form).entries()) {
    if (k === "servicio" || val === "") continue;
    p.append(k, val);
  }
  const nombre = (form.servicio.value || "").trim().toLowerCase();
  if (nombre) {
    const s = (cj.servicios || []).find((x) => x.nombre.toLowerCase() === nombre);
    p.append("servicio_id", s ? s.id : -1);
  }
  return p.toString();
}

function consultaVentas(conPagina = true) {
  const p = new URLSearchParams(cj.ventas.filtros);
  p.set("orden", cj.ventas.orden);
  p.set("sentido", cj.ventas.sentido);
  if (conPagina) p.set("pagina", cj.ventas.pagina);
  return p.toString();
}

async function cargarVentasCaja() {
  const caja = $("#cj-tabla-ventas");
  if (!caja) return;
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const r = await api(`/caja/ventas?${consultaVentas()}`);
    $("#cj-ventas-total").textContent = `${r.total.toLocaleString("es-ES")} ventas · ${euros(r.importe)}`;
    const flecha = (c) => (cj.ventas.orden === c ? (cj.ventas.sentido === "asc" ? " ▲" : " ▼") : "");
    const th = (c, t, num = false) => `<th data-orden="${c}" class="${num ? "num " : ""}ordenable">${t}${flecha(c)}</th>`;
    const paginas = Math.max(1, Math.ceil(r.total / r.por_pagina));
    caja.innerHTML = r.ventas.length ? `<div class="cj-scroll"><table class="tabla cj-tabla"><thead><tr>${th("ticket", "Ticket")}<th>Cliente</th><th>Empleado</th>${th("fecha", "Fecha")}
      ${th("forma_pago", "Forma de pago")}<th>Pagado</th>${th("descuento", "Descuento", true)}${th("total", "Total", true)}<th></th></tr></thead>
      <tbody>${r.ventas.map((x) => `<tr data-id="${x.id}" data-clienta="${x.clienta_id || ""}" class="${x.devolucion ? "cj-devolucion" : ""}">
        <td>${esc(x.ticket)}${x.de_olivia ? ` <span class="marca-olivia">OlivIA · No es ticket</span>` : ""}</td><td>${esc(x.cliente)}</td><td>${esc(x.empleado)}</td>
        <td>${new Date(x.fecha).toLocaleString("es-ES", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })}</td>
        <td>${esc(x.forma_pago)}</td><td>${x.pagado ? "Sí" : "<b>No</b>"}</td><td class="num">${x.descuento ? euros(x.descuento) : ""}</td><td class="num">${euros(x.total)}</td>
        <td>${menuCaja([["ver", "👁 Ver venta"], ["ticket", "🖨 Imprimir ticket"], ...(x.clienta_id ? [["ficha", "👤 Ir a la ficha del cliente"]] : [])])}</td></tr>`).join("")}</tbody></table></div>
      <div class="cl-paginas"><button type="button" class="enlace" data-pag="-1" ${r.pagina === 1 ? "disabled" : ""}>‹</button>
        ${(r.pagina - 1) * r.por_pagina + 1}-${Math.min(r.pagina * r.por_pagina, r.total)} de ${r.total.toLocaleString("es-ES")}
        <button type="button" class="enlace" data-pag="1" ${r.pagina >= paginas ? "disabled" : ""}>›</button></div>`
      : `<p class="vacio">No hay ventas con estos filtros.</p>`;
    $$("th[data-orden]", caja).forEach((t) => t.addEventListener("click", () => {
      if (cj.ventas.orden === t.dataset.orden) cj.ventas.sentido = cj.ventas.sentido === "asc" ? "desc" : "asc";
      else { cj.ventas.orden = t.dataset.orden; cj.ventas.sentido = "asc"; }
      cj.ventas.pagina = 1;
      cargarVentasCaja();
    }));
    $$("[data-pag]", caja).forEach((b) => b.addEventListener("click", () => { cj.ventas.pagina += Number(b.dataset.pag); cargarVentasCaja(); }));
    activarMenus(caja, (accion, id) => {
      if (accion === "ver") verVentaCaja(id);
      if (accion === "ticket") verVentaCaja(id, true);
      if (accion === "ficha") { const c = $(`tr[data-id="${id}"]`, caja).dataset.clienta; irA("clientas"); abrirFichaClienta(Number(c)); }
    });
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

async function verVentaCaja(id, imprimir = false) {
  let v;
  try { v = await api(`/caja/ventas/${id}`); await tkEstado(); } catch (err) { alert(err.message); return; }
  const caja = ventanaCaja(`Venta ${esc(v.ticket)} ${v.de_olivia ? `<span class="marca-olivia">OlivIA · No es ticket</span>` : ""}`, `
    <div class="cj-venta-cabecera"><div><b>${esc(v.cliente)}</b><br><span class="nota">${new Date(v.fecha).toLocaleString("es-ES")} · cobró ${esc(v.empleado || "—")}</span></div>
      <div class="cj-total-venta">${euros(v.total)}</div></div>
    <table class="tabla"><thead><tr><th>Concepto</th><th>Hecho por</th><th class="num">Cant.</th><th class="num">IVA</th><th class="num">Total</th></tr></thead>
      <tbody>${v.lineas.map((l) => `<tr><td>${esc(l.concepto)}${l.categoria ? ` <small class="nota">${esc(l.categoria)}</small>` : ""}</td><td>${esc(l.empleado)}</td>
        <td class="num">${l.cantidad}</td><td class="num">${l.iva ? `${l.iva} %` : ""}</td><td class="num">${v.importes_estimados ? "≈ " : ""}${euros(l.total)}</td></tr>`).join("")}</tbody></table>
    ${v.importes_estimados ? `<p class="nota">≈ Koibox no da el importe de cada línea: se reparte el total del ticket (exacto) según el precio de catálogo.</p>` : ""}
    <table class="tabla cj-totales"><tr><td>Base imponible</td><td class="num">${euros(v.subtotal)}</td></tr><tr><td>Impuestos</td><td class="num">${euros(v.impuestos)}</td></tr>
      ${v.descuento ? `<tr><td>Descuento</td><td class="num">${euros(v.descuento)}</td></tr>` : ""}<tr class="cj-total"><td>Total</td><td class="num">${euros(v.total)}</td></tr>
      ${v.pagos.map((p) => `<tr><td>Pagado · ${esc(p.forma_pago)}</td><td class="num">${euros(p.importe)}</td></tr>`).join("") || `<tr><td>Forma de pago</td><td class="num">${esc(v.forma_pago)}</td></tr>`}
      ${v.deuda ? `<tr><td>Deuda</td><td class="num">${euros(v.deuda)}</td></tr>` : ""}</table>
    ${v.observaciones ? `<p><b>Observaciones:</b> ${esc(v.observaciones)}</p>` : ""}
    <p class="nota cj-solo-impresion">${v.ticket_propio ? "Ticket de OlivIA (factura simplificada)." : `Copia informativa de OlivIA. No es factura${v.de_olivia ? " ni ticket" : "; el ticket legal lo emite Koibox"}.`}</p>`,
    `${v.ticket_propio && !v.devolucion && tienePermiso("devolver") ? `<button type="button" class="secundario tk-dev">↩ Devolver</button>` : ""}${v.deuda > 0 && !v.de_olivia && tkCache?.activo ? `<button type="button" class="secundario tk-deuda">💶 Cobrar deuda</button>` : ""}${v.clienta_id ? `<button type="button" class="secundario cj-ficha">👤 Ficha del cliente</button>` : ""}<button type="button" class="cj-imprimir">🖨 Imprimir ticket</button>`, "cj-media");
  const ventana = $(".cj-ventana", caja);
  const imprimirPropio = async () => {
    const t = await api(`/tickets/venta/${v.id}`).catch(() => null);
    return t ? tkImprimir(t.id) : imprimirCaja(ventana, `Ticket ${v.ticket}`);
  };
  $(".cj-imprimir", caja).addEventListener("click", () => (v.ticket_propio ? imprimirPropio() : imprimirCaja(ventana, `Ticket ${v.ticket}`)));
  $(".cj-ficha", caja)?.addEventListener("click", () => { cerrarNueva(); irA("clientas"); abrirFichaClienta(v.clienta_id); });
  $(".tk-dev", caja)?.addEventListener("click", () => tkDevolver(v.id));
  $(".tk-deuda", caja)?.addEventListener("click", () => tkCobrarDeuda(v.id, v.deuda));
  if (imprimir) (v.ticket_propio ? imprimirPropio() : imprimirCaja(ventana, `Ticket ${v.ticket}`));
}

// --- Buscar movimientos ------------------------------------------------------------------

async function abrirBuscarMovimientos() {
  await opcionesCaja();
  const hoy = hoyISO();
  const caja = ventanaCaja("Movimientos de caja", `
    <details class="tarjeta cj-buscar" open><summary>🔍 Buscar</summary>
      <form id="cj-filtros-mov" class="cl-filtros">
        <fieldset class="cj-tipos"><legend>Tipo</legend>${["venta", "ingreso", "extraccion", "deuda", "apertura"].map((t) => `<label class="casilla"><input type="checkbox" name="tipo" value="${t}"> ${TIPO_MOV[t]}</label>`).join("")}</fieldset>
        <label>Inicio fecha <input type="date" name="desde" value="${hoy}"></label>
        <label>Fin fecha <input type="date" name="hasta" value="${hoy}"></label>
        <label>Importe mín. <input type="number" name="importe_min" step="0.01"></label>
        <label>Importe máx. <input type="number" name="importe_max" step="0.01"></label>
        <label>Forma de pago <select name="forma_pago"><option value="">Todas</option>${cj.opciones.formas_pago.map((f) => `<option>${esc(f)}</option>`).join("")}</select></label>
        <div class="cl-filtros-botones"><button type="submit">🔍 Buscar</button></div>
      </form></details>
    <div id="cj-tabla-mov"></div>`, "", "cj-ancha");
  let pagina = 1;
  const form = $("#cj-filtros-mov", caja);
  const cargar = async () => {
    const p = new URLSearchParams();
    for (const [k, val] of new FormData(form).entries()) if (val !== "") p.append(k, val);
    p.set("pagina", pagina);
    const t = $("#cj-tabla-mov", caja);
    t.innerHTML = `<p class="nota">Cargando…</p>`;
    try {
      const r = await api(`/caja/movimientos?${p}`);
      const paginas = Math.max(1, Math.ceil(r.total / r.por_pagina));
      t.innerHTML = r.movimientos.length ? `<div class="cj-scroll"><table class="tabla"><thead><tr><th>Fecha</th><th>Tipo</th><th>Descripción</th><th class="num">Importe</th><th class="num">Importe venta</th><th class="num">Impuestos venta</th><th>Forma de pago</th><th>Empleado</th><th></th></tr></thead>
        <tbody>${r.movimientos.map((m) => `<tr class="${m.tipo === "venta" ? "cj-venta" : ""}" ${m.venta_id ? `data-venta="${m.venta_id}"` : ""}>
          <td>${new Date(m.fecha + "T12:00:00").toLocaleDateString("es-ES")} ${esc(m.hora)}</td><td>${esc(TIPO_MOV[m.tipo] || m.tipo)}${m.de_olivia ? ` <span class="marca-olivia">OlivIA</span>` : ""}</td>
          <td>${esc(m.descripcion)}</td><td class="num">${euros(m.importe)}</td><td class="num">${m.importe_venta == null ? "" : euros(m.importe_venta)}</td>
          <td class="num">${m.impuestos_venta == null ? "" : euros(m.impuestos_venta)}</td><td>${esc(m.forma_pago)}</td><td>${esc(m.empleado)}</td>
          <td>${m.de_olivia ? `<button type="button" class="enlace" data-borrar="${m.id}" title="Borrar (solo los de OlivIA)">🗑</button>` : ""}</td></tr>`).join("")}</tbody></table></div>
        <div class="cl-paginas"><button type="button" class="enlace" data-pag="-1" ${pagina === 1 ? "disabled" : ""}>‹</button>${(pagina - 1) * r.por_pagina + 1}-${Math.min(pagina * r.por_pagina, r.total)} de ${r.total}<button type="button" class="enlace" data-pag="1" ${pagina >= paginas ? "disabled" : ""}>›</button></div>`
        : `<p class="vacio">Sin movimientos con estos filtros.</p>`;
      $$("[data-pag]", t).forEach((b) => b.addEventListener("click", () => { pagina += Number(b.dataset.pag); cargar(); }));
      $$("tr[data-venta]", t).forEach((tr) => tr.addEventListener("click", (e) => { if (!e.target.closest("button")) verVentaCaja(tr.dataset.venta); }));
      $$("[data-borrar]", t).forEach((b) => b.addEventListener("click", async () => {
        if (!confirm("¿Borrar este movimiento apuntado en OlivIA?")) return;
        try { await api(`/caja/movimientos/${b.dataset.borrar}`, { method: "DELETE" }); cargar(); } catch (err) { alert(err.message); }
      }));
    } catch (err) { t.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); pagina = 1; cargar(); });
  cargar();
}
