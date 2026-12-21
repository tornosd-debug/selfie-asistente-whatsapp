// Clientes (como la pantalla de Koibox): listado con filtros y la ficha con sus cifras y pestañas.
// No enseña la información clínica en ningún sitio; el DNI solo lo pide la ficha, aparte y con registro.

const cl = { pagina: 1, total: 0, porPagina: 50, filtros: {}, abierta: null, servicios: null, cargado: false,
  orden: "nombre", sentido: "asc" };
const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];

(function prepararClientas() {
  const mes = $("#cl-filtros [name=mes_cumple]");
  MESES.forEach((m, i) => mes.insertAdjacentHTML("beforeend", `<option value="${i + 1}">${m}</option>`));

  let espera;
  $("#buscar").addEventListener("input", () => {
    clearTimeout(espera);
    espera = setTimeout(() => { cl.pagina = 1; cargarListaClientas(); }, 300);
  });
  // Pulsar una cabecera ordena por esa columna; pulsarla otra vez, al revés (como Koibox)
  $$(".cl-tabla th[data-orden]").forEach((th) => th.addEventListener("click", () => {
    if (cl.orden === th.dataset.orden) cl.sentido = cl.sentido === "asc" ? "desc" : "asc";
    else { cl.orden = th.dataset.orden; cl.sentido = "asc"; }
    cl.pagina = 1;
    cargarListaClientas();
  }));
  $("#cl-activa").addEventListener("change", () => { cl.pagina = 1; cargarListaClientas(); });
  $("#cl-filtros-abrir").addEventListener("click", () => {
    const f = $("#cl-filtros");
    f.hidden = !f.hidden;
    if (!f.hidden) cargarServiciosFiltro();
  });
  $("#cl-filtros").addEventListener("submit", (e) => {
    e.preventDefault();
    cl.filtros = leerFiltrosClientas();
    cl.pagina = 1;
    cargarListaClientas();
  });
  $("#cl-limpiar").addEventListener("click", () => {
    $("#cl-filtros").reset();
    cl.filtros = {};
    cl.pagina = 1;
    cargarListaClientas();
  });
  $("#cl-ant").addEventListener("click", () => { if (cl.pagina > 1) { cl.pagina--; cargarListaClientas(); } });
  $("#cl-sig").addEventListener("click", () => {
    if (cl.pagina * cl.porPagina < cl.total) { cl.pagina++; cargarListaClientas(); }
  });
  $("#cl-exportar").addEventListener("click", exportarClientas);
  $("#cl-volver").addEventListener("click", cerrarFichaClienta);
  const laAbierta = () => ({ id: cl.abierta, nombre: $("#cl-cabecera h2")?.firstChild?.textContent || "" });
  $("#cl-nueva-cita").addEventListener("click", () => abrirNuevaCita({ clienta: laAbierta() }));
  $("#cl-nueva-venta").addEventListener("click", () => abrirNuevaVenta({ clienta: laAbierta() }));
  $$("#cl-pestanas button").forEach((b) => b.addEventListener("click", () => pestanaClienta(b.dataset.pestana)));
})();

CARGAR_VISTA.clientas = (izquierda) => {
  $("#cl-exportar").hidden = !tienePermiso("clientas_exportar");
  if (!cl.cargado) cargarListaClientas();
  if (izquierda && !cl.abierta) $("#buscar").focus();
};

function leerFiltrosClientas() {
  const datos = Object.fromEntries(new FormData($("#cl-filtros")).entries());
  // El servicio se elige por nombre de la lista; a la API va su número
  const nombre = (datos.servicio || "").trim().toLowerCase();
  delete datos.servicio;
  if (nombre) {
    const s = (cl.servicios || []).find((x) => x.nombre.toLowerCase() === nombre);
    datos.servicio_id = s ? s.id : -1;
  }
  return datos;
}

async function cargarServiciosFiltro() {
  if (cl.servicios) return;
  try {
    const cat = await api("/catalogo/servicios?activos=false");
    cl.servicios = cat.categorias.flatMap((c) => c.servicios.map((s) => ({ id: s.id, nombre: s.nombre })));
    $("#cl-servicios").innerHTML = cl.servicios.map((s) => `<option value="${esc(s.nombre)}">`).join("");
  } catch { cl.servicios = []; }
}

function consultaClientas(extra = {}) {
  const p = new URLSearchParams();
  const q = $("#buscar").value.trim();
  if (q) p.set("q", q);
  p.set("orden", cl.orden);
  p.set("sentido", cl.sentido);
  const filtros = { ...cl.filtros, activa: $("#cl-activa").value, ...extra };
  for (const [k, v] of Object.entries(filtros)) if (v !== "" && v != null) p.set(k, v);
  if (filtros.activa === "") p.set("activa", "todas");
  return p;
}

async function cargarListaClientas() {
  cl.cargado = true;
  const cuerpo = $("#cl-filas");
  const p = consultaClientas();
  p.set("pagina", cl.pagina);
  cuerpo.innerHTML = `<tr><td colspan="8" class="nota">Cargando…</td></tr>`;
  try {
    const r = await api(`/clientas-lista?${p}`);
    cl.total = r.total;
    $$(".cl-tabla th[data-orden]").forEach((th) => {
      th.classList.toggle("ordenada", th.dataset.orden === cl.orden);
      th.dataset.sentido = th.dataset.orden === cl.orden ? cl.sentido : "";
    });
    cl.porPagina = r.por_pagina;
    $("#cl-total").textContent = `${r.total.toLocaleString("es-ES")} ${r.total === 1 ? "cliente" : "clientes"}`;
    cuerpo.innerHTML = r.clientas.map((c) => `<tr data-id="${c.id}" class="${c.activa ? "" : "inactiva"} ${c.nueva ? "nueva" : ""} ${c.deuda > 0 ? "deuda" : ""}"
        ${c.deuda > 0 ? `title="Debe ${euros(c.deuda)}"` : c.nueva ? `title="Cliente nuevo${c.alta ? ": alta el " + fechaCorta(c.alta) : ""}"` : ""}>
        <td>${c.codigo ? `<b class="cl-codigo">${esc(c.codigo)}</b> · ` : ""}${esc(c.nombre)}</td><td>${esc(c.apellido1)}</td><td>${esc(c.apellido2)}</td>
        <td>${esc(c.movil)}</td><td>${esc(c.codigo)}</td><td class="cl-email" title="${esc(c.email)}">${esc(c.email)}</td>
        <td class="num">${euros(c.ingresos)}</td><td>${c.ultima_visita ? esc(fechaCorta(c.ultima_visita)) : ""}</td></tr>`).join("")
      || `<tr><td colspan="8" class="vacio">No hay clientes con esa búsqueda.</td></tr>`;
    $$("#cl-filas tr[data-id]").forEach((tr) => tr.addEventListener("click", () => abrirFichaClienta(Number(tr.dataset.id))));
    const paginas = Math.max(1, Math.ceil(r.total / r.por_pagina));
    $("#cl-pagina").textContent = `Página ${r.pagina} de ${paginas}`;
    $("#cl-ant").disabled = r.pagina <= 1;
    $("#cl-sig").disabled = r.pagina >= paginas;
  } catch (err) {
    cuerpo.innerHTML = `<tr><td colspan="8" class="error">${esc(err.message)}</td></tr>`;
  }
}

function fechaCorta(iso) {
  const [a, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${a}`;
}

async function exportarClientas() {
  const boton = $("#cl-exportar");
  boton.disabled = true;
  try {
    const r = await fetch(`${API}/clientas-lista/exportar?${consultaClientas()}`,
      { headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    if (!r.ok) throw new Error(r.status === 403 ? "Solo administración puede exportar." : `Error ${r.status}`);
    const enlace = document.createElement("a");
    enlace.href = URL.createObjectURL(await r.blob());
    enlace.download = `clientes-${hoyISO()}.csv`;
    enlace.click();
    URL.revokeObjectURL(enlace.href);
  } catch (err) { alert(err.message); } finally { boton.disabled = false; }
}

// --- Ficha -------------------------------------------------------------------------------

function abrirFichaClienta(id) {
  if (!id) return;
  if (estado.vista !== "clientas" && vistaDerecha() !== "clientas") irA("clientas");
  cl.abierta = id;
  $("#cl-lista").hidden = true;
  $("#cl-ficha").hidden = false;
  $("#cl-cabecera").innerHTML = `<p class="nota">Cargando…</p>`;
  $("#cl-cifras").innerHTML = "";
  pestanaClienta("datos");
  cargarFicha(id, $("#ficha-clientas"));
  cargarCabeceraClienta(id);
}

function cerrarFichaClienta() {
  cl.abierta = null;
  $("#cl-ficha").hidden = true;
  $("#cl-lista").hidden = false;
  if (!cl.cargado) cargarListaClientas();
}

const COLOR_ESTADO = { realizada: "#2e7d5b", pendiente: "#a2546f", perdida: "#b3261e", "anulada por centro": "#b26b00",
  "anulada por el usuario": "#e0a040", "sin confirmación": "#8a7f8f", bonificada: "#5b7fd6" };

async function cargarCabeceraClienta(id) {
  try {
    const [f, r] = await Promise.all([api(`/clientas/${id}`), api(`/clientas/${id}/resumen`)]);
    if (cl.abierta !== id) return;
    const c = f.clienta;
    const movil = c.movil ? c.movil.replace(/\D/g, "") : "";
    const wa = movil ? (movil.length === 9 ? "34" + movil : movil) : "";
    $("#cl-cabecera").innerHTML = `
      <h2>${esc(c.nombre)}${c.nueva ? ' <span class="clienta-nueva" title="Cliente nuevo: alta hace menos de 3 meses">N</span>' : ""}</h2>
      <div class="cl-contacto">
        ${c.movil ? `<a href="tel:${esc(c.movil)}">📞 ${esc(c.movil)}</a>` : ""}
        ${c.email ? `<a href="mailto:${esc(c.email)}">✉ ${esc(c.email)}</a>` : ""}
        ${wa ? botonWhatsApp(c.movil, f.proximas_citas?.length ? textoRecordatorio({ ...f.proximas_citas[0], clienta: c.nombre }) : "",
          f.proximas_citas?.length ? "Recordatorio de su próxima cita por WhatsApp" : "Escribir por WhatsApp") : ""}
        ${c.activa === false ? `<span class="etiqueta">No activa</span>` : ""}
        ${c.baja_manual ? `<button type="button" class="secundario" id="cl-reactivar">Volver a activar</button>` : ""}
      </div>`;
    const reactivar = $("#cl-reactivar");
    if (reactivar) reactivar.addEventListener("click", async () => {
      try { await api(`/clientas/${c.id}/activa`, { method: "POST" }); abrirFichaClienta(c.id); }
      catch (e) { alert(e.message); }
    });
    let acumulado = 0;
    const partes = r.citas_por_estado.map((e) => {
      const color = COLOR_ESTADO[e.estado.toLowerCase()] || "#c9c2cc";
      const ini = acumulado; acumulado += (e.n / (r.citas || 1)) * 360;
      return { ...e, color, tramo: `${color} ${ini}deg ${acumulado}deg` };
    });
    $("#cl-cifras").innerHTML = `
      <div class="cl-cifra"><span>Ventas</span><b>${euros(r.ventas)}</b><small>${r.tickets} ${r.tickets === 1 ? "ticket" : "tickets"}</small></div>
      <div class="cl-cifra"><span>Deuda</span><b class="${r.deuda > 0 ? "deuda" : ""}">${euros(r.deuda)}</b></div>
      <div class="cl-cifra"><span>Frecuencia entre citas</span><b>${r.frecuencia_dias ? r.frecuencia_dias + (r.frecuencia_dias === 1 ? " día" : " días") : "—"}</b>
        <small>${r.ultima_cita ? "Última: " + fechaCorta(r.ultima_cita) : ""}</small></div>
      <div class="cl-cifra cl-donut-caja">
        <div class="cl-donut" style="background:${partes.length ? `conic-gradient(${partes.map((p) => p.tramo).join(",")})` : "#eee"}"><span>${r.citas}<small>citas</small></span></div>
        <ul class="cl-leyenda">${partes.map((p) => `<li><i style="background:${p.color}"></i>${esc(p.estado)}: ${p.n}</li>`).join("")}</ul>
      </div>`;
  } catch (err) {
    $("#cl-cabecera").innerHTML = `<p class="error">${esc(err.message)}</p>`;
  }
}

function pestanaClienta(nombre) {
  $$("#cl-pestanas button").forEach((b) => b.classList.toggle("activa", b.dataset.pestana === nombre));
  $$("#cl-ficha .cl-panel").forEach((p) => { p.hidden = p.dataset.panel !== nombre; });
  if (nombre === "citas") cargarCitasClienta();
  if (nombre === "ventas") cargarVentasClienta();
  if (nombre === "vinculos") cargarVinculos();
}

async function cargarCitasClienta(pagina = 1) {
  const caja = $('#cl-ficha [data-panel="citas"]');
  const id = cl.abierta;
  const desde = $(".cl-desde", caja)?.value || "";
  const hasta = $(".cl-hasta", caja)?.value || "";
  if (!$(".cl-rango", caja)) {
    caja.innerHTML = `<div class="cl-rango">
        <label>Desde <input type="date" class="cl-desde"></label>
        <label>Hasta <input type="date" class="cl-hasta"></label>
        <button type="button" class="secundario cl-filtrar">Filtrar</button>
        <button type="button" class="secundario cl-pendientes">Imprimir citas pendientes</button>
      </div><div class="cl-citas"></div>`;
    $(".cl-filtrar", caja).addEventListener("click", () => cargarCitasClienta(1));
    $(".cl-pendientes", caja).addEventListener("click", imprimirPendientesClienta);
  }
  const lista = $(".cl-citas", caja);
  lista.innerHTML = `<p class="nota">Cargando…</p>`;
  const p = new URLSearchParams({ pagina });
  if (desde) p.set("desde", desde);
  if (hasta) p.set("hasta", hasta);
  try {
    const r = await api(`/clientas/${id}/citas?${p}`);
    if (cl.abierta !== id) return;
    lista.innerHTML = r.citas.length ? `<table class="tabla"><thead><tr><th>Fecha</th><th>Hora</th><th>Servicios</th><th>Profesional</th><th>Estado</th><th class="num">Precio</th></tr></thead><tbody>
        ${r.citas.map((x) => `<tr><td>${fechaCorta(x.fecha)}</td><td>${esc(x.hora_inicio || "")}</td><td>${esc(x.servicios.join(", ") || x.titulo || "")}</td>
          <td>${esc(x.profesional || "")}</td><td>${esc(x.estado || "")}</td><td class="num">${x.precio != null ? euros(x.precio) : ""}</td></tr>`).join("")}
      </tbody></table>${paginasFicha(r, "citas")}` : `<p class="vacio">No hay citas en esas fechas.</p>`;
    enlazarPaginas(lista, cargarCitasClienta);
  } catch (err) { lista.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

async function imprimirPendientesClienta() {
  const id = cl.abierta;
  try {
    const r = await api(`/clientas/${id}/citas?desde=${hoyISO()}`);
    const nombre = $("#cl-cabecera h2")?.firstChild?.textContent || "";
    const filas = r.citas.slice().reverse().map((x) => `<tr><td>${fechaCorta(x.fecha)}</td><td>${esc(x.hora_inicio || "")}</td>
      <td>${esc(x.servicios.join(", ") || x.titulo || "")}</td><td>${esc(x.profesional || "")}</td></tr>`).join("");
    const v = window.open("", "_blank");
    if (!v) return;
    v.document.write(`<!doctype html><meta charset="utf-8"><title>Citas pendientes</title>
      <style>body{font-family:system-ui;padding:1.5rem}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ccc;padding:.4rem;text-align:left}</style>
      <h2>Selfie Beauty · Próximas citas</h2><p>${esc(nombre)}</p>
      <table><tr><th>Fecha</th><th>Hora</th><th>Servicios</th><th>Profesional</th></tr>${filas || "<tr><td colspan=4>No tiene citas pendientes.</td></tr>"}</table>`);
    v.document.close();
    v.focus();
    v.print();
  } catch (err) { alert(err.message); }
}

async function cargarVentasClienta(pagina = 1) {
  const caja = $('#cl-ficha [data-panel="ventas"]');
  const id = cl.abierta;
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const r = await api(`/clientas/${id}/ventas?pagina=${pagina}`);
    if (cl.abierta !== id) return;
    const estimadas = r.ventas.some((v) => v.importes_estimados);
    caja.innerHTML = r.ventas.length ? `
      ${estimadas ? `<p class="nota">En las ventas traídas del archivo de Koibox (marcadas con *) el importe de cada línea es un reparto estimado; el total del ticket sí es exacto.</p>` : ""}
      <table class="tabla cl-ventas"><thead><tr><th>Fecha</th><th>Ticket</th><th>Conceptos</th><th>Cobró</th><th>Forma de pago</th><th class="num">Deuda</th><th class="num">Total</th></tr></thead><tbody>
      ${r.ventas.map((v) => `<tr><td>${new Date(v.fecha).toLocaleDateString("es-ES")}</td><td>${esc(v.ticket)}${v.importes_estimados ? " *" : ""}</td>
        <td>${v.lineas.map((l) => `<div>${l.cantidad !== 1 ? l.cantidad + " × " : ""}${esc(l.concepto)} <small>${esc(l.profesional)}${v.importes_estimados ? "" : " · " + euros(l.total)}</small></div>`).join("")}</td>
        <td>${esc(v.cobrada_por)}${v.de_olivia ? ' <span class="marca-olivia">OlivIA · No es ticket</span>' : ""}</td><td>${esc(v.forma_pago)}</td><td class="num">${v.deuda ? euros(v.deuda) : ""}</td><td class="num"><b>${euros(v.total)}</b></td></tr>`).join("")}
      </tbody></table>${paginasFicha(r, "ventas")}` : `<p class="vacio">No tiene ventas guardadas en OlivIA.</p>`;
    enlazarPaginas(caja, cargarVentasClienta);
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function paginasFicha(r) {
  const paginas = Math.ceil(r.total / r.por_pagina);
  if (paginas <= 1) return "";
  return `<div class="cl-paginas">
    <button type="button" class="secundario" data-ir="${r.pagina - 1}" ${r.pagina <= 1 ? "disabled" : ""}>‹ Anterior</button>
    Página ${r.pagina} de ${paginas} (${r.total})
    <button type="button" class="secundario" data-ir="${r.pagina + 1}" ${r.pagina >= paginas ? "disabled" : ""}>Siguiente ›</button></div>`;
}

function enlazarPaginas(caja, cargar) {
  $$("[data-ir]", caja).forEach((b) => b.addEventListener("click", () => cargar(Number(b.dataset.ir))));
}
