// Agenda de OlivIA, con los mismos menús que la de Koibox: Día / Semana / Mes, por profesional o por
// cabina, buscador, ingresos del día (administración), línea de la hora actual, colores por familia y
// las pestañas Clientes en el centro, Lista de espera, Alarmas y Notas.
// Las citas se siguen creando, cambiando, anulando y cobrando en Koibox: aquí solo se ven.
// Usa las utilidades de app.js (api, esc, euros, $, $$, estado, cambiarVista, hoyISO, cargarFicha).
"use strict";

const PX_HORA_BASE = 80;
// Zoom de altura (1 = tamaño de siempre, hasta 3 veces más alto); se recuerda en este aparato
let ZOOM = Math.min(3, Math.max(1, parseFloat(localStorage.getItem("olivia-ag-zoom")) || 1));
let PX_HORA = PX_HORA_BASE * ZOOM;
// Horas que se ven: se recortan a los turnos del día (de la primera que entra a la última que sale),
// y se amplían si alguna cita cae fuera, para que ninguna se quede sin ver. Sin turnos: 9 a 21.
let HORA_INICIO = 9, HORA_FIN = 21;
const DIAS_CORTOS = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"];
const ag = {
  modo: localStorage.getItem("olivia-ag-modo") || "dia",
  pestana: "agenda",
  buscar: "",
  filtros: null,           // ver «Filtros del buscador»
  categorias: null,
  ancho: localStorage.getItem("olivia-ag-ancho") === "si",
  citas: [],
  horarios: {},          // lunes ISO -> respuesta de /horarios/semana
  citaAbierta: null,
  verOtras: false,
  verSinTurno: false,      // enseñar también a las empleadas que no trabajan ese día
  soloHuecos: false,       // contador «huecos libres» pulsado: resalta los huecos y apaga las citas
};
// Ya no hay vistas «Mes» ni «Cabinas»: se descarta lo que quedara guardado de antes
if (ag.modo === "mes") ag.modo = "dia";
estado.agrupar = "profesional";
const HUECO_MIN = 15;      // minutos: lo que sea menos no se cuenta como hueco

const esAdminAg = () => tienePermiso("cifras");
const ANULADA = /anulad|perdid|eliminad/i;

// --- Fechas -----------------------------------------------------------------------------

function isoDe(d) {
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
function fechaDe(iso) { return new Date(iso + "T12:00:00"); }
function sumarDias(iso, n) { const d = fechaDe(iso); d.setDate(d.getDate() + n); return isoDe(d); }
function lunesDe(iso) { const d = fechaDe(iso); return sumarDias(iso, -((d.getDay() + 6) % 7)); }
function minutos(hhmm) { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; }

function rango() {
  if (ag.modo === "semana") { const l = lunesDe(estado.dia); return [l, sumarDias(l, 6)]; }
  if (ag.modo === "mes") {
    const d = fechaDe(estado.dia);
    const primero = isoDe(new Date(d.getFullYear(), d.getMonth(), 1, 12));
    const ultimo = isoDe(new Date(d.getFullYear(), d.getMonth() + 1, 0, 12));
    return [lunesDe(primero), sumarDias(lunesDe(ultimo), 6)];
  }
  return [estado.dia, estado.dia];
}

function tituloRango() {
  const d = fechaDe(estado.dia);
  if (ag.modo === "mes") return d.toLocaleDateString("es-ES", { month: "long", year: "numeric" });
  if (ag.modo === "semana") {
    const [a, b] = rango();
    return `${fechaDe(a).toLocaleDateString("es-ES", { day: "numeric", month: "short" })} – ${fechaDe(b).toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" })}`;
  }
  return d.toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });
}

// --- Eventos de la cabecera -------------------------------------------------------------

$("#dia").addEventListener("change", (e) => { estado.dia = e.target.value || hoyISO(); cargarAgenda(); });
$("#dia-anterior").addEventListener("click", () => moverRango(-1));
$("#dia-siguiente").addEventListener("click", () => moverRango(1));
$("#hoy").addEventListener("click", () => { estado.dia = hoyISO(); cargarAgenda(); });
// «+ Nueva venta» de la barra de la agenda: cobro sin cita (con o sin ficha, se elige dentro)
$("#ag-nueva-venta")?.addEventListener("click", () => abrirNuevaVenta({}));
$$("[data-ag-modo]").forEach((b) => b.addEventListener("click", () => {
  ag.modo = b.dataset.agModo;
  localStorage.setItem("olivia-ag-modo", ag.modo);
  cargarAgenda();
}));
$$("[data-ag-agrupar]").forEach((b) => b.addEventListener("click", () => {
  estado.agrupar = b.dataset.agAgrupar;
  localStorage.setItem("olivia-agrupar", estado.agrupar);
  if (ag.modo !== "dia") ag.modo = "dia";
  cargarAgenda();
}));
$("#ag-filtros-abrir").addEventListener("click", () => {
  const caja = $("#ag-filtros");
  caja.hidden = !caja.hidden;
  $("#ag-filtros-abrir").setAttribute("aria-expanded", String(!caja.hidden));
  $("#ag-filtros-abrir").textContent = caja.hidden ? "▾" : "▴";
  if (!caja.hidden) pintarFiltros();
});
$("#ag-filtros-limpiar").addEventListener("click", () => {
  ag.filtros = filtrosPorDefecto();
  guardarFiltros();
  pintarFiltros();
  pintarAgenda();
});
$("#ag-ancho").addEventListener("click", () => {
  ag.ancho = !ag.ancho;
  localStorage.setItem("olivia-ag-ancho", ag.ancho ? "si" : "no");
  pintarAgenda();
});
{
  const reg = $("#ag-zoom"), eti = $("#ag-zoom-valor");
  reg.value = String(ZOOM);
  eti.textContent = `×${ZOOM}`;
  reg.addEventListener("input", () => {
    ZOOM = Math.min(3, Math.max(1, parseFloat(reg.value) || 1));
    PX_HORA = PX_HORA_BASE * ZOOM;
    eti.textContent = `×${ZOOM}`;
    localStorage.setItem("olivia-ag-zoom", String(ZOOM));
    pintarAgenda();
  });
}
// Minúsculas y sin tildes (la ñ se conserva), para buscar «lucia» y encontrar «Lucía»
const sinTildes = (t) => String(t || "").toLowerCase().replace(/ñ/g, "\0").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\0/g, "ñ");
let esperaBuscarAg, pidiendoClientasAg = 0;
$("#ag-buscar").addEventListener("input", (e) => {
  clearTimeout(esperaBuscarAg);
  esperaBuscarAg = setTimeout(() => {
    ag.buscar = sinTildes(e.target.value.trim());
    pintarAgenda();
    buscarClientasAgenda(e.target.value.trim());
  }, 150);
});
// Además de filtrar las citas, el buscador lista clientas (número, móvil, nombre y apellidos); al pulsar una se abre su ficha
async function buscarClientasAgenda(texto) {
  const caja = $("#ag-clientas-res");
  const n = ++pidiendoClientasAg;
  if (texto.length < 2) { caja.hidden = true; return; }
  let r = { clientes: [] };
  try { r = await api(`/buscador/clientas?texto=${encodeURIComponent(texto)}`); } catch { /* sin sugerencias */ }
  if (n !== pidiendoClientasAg) return;
  caja.innerHTML = r.clientes.length
    ? r.clientes.map((c) => `<button type="button" data-cliente="${c.cliente_id}"><strong>${esc(c.nombre)}</strong>
        <span class="nota">${esc(c.movil)}</span></button>`).join("")
    : `<p class="nota">Ninguna clienta con esa búsqueda.</p>`;
  caja.hidden = false;
}
$("#ag-clientas-res").addEventListener("click", (e) => {
  const b = e.target.closest("[data-cliente]");
  if (!b) return;
  $("#ag-clientas-res").hidden = true;
  abrirFichaClienta(Number(b.dataset.cliente));
});
document.addEventListener("click", (e) => { if (!e.target.closest("#ag-buscador")) $("#ag-clientas-res").hidden = true; });
$("#ag-buscar").addEventListener("keydown", (e) => { if (e.key === "Escape") $("#ag-clientas-res").hidden = true; });
$$("[data-ag-pestana]").forEach((b) => b.addEventListener("click", () => abrirPestanaAgenda(b.dataset.agPestana)));
document.addEventListener("click", (e) => { const d = $("#ag-secciones"); if (d?.open && !d.contains(e.target)) d.open = false; });

function moverRango(n) {
  if (ag.modo === "mes") {
    const d = fechaDe(estado.dia);
    estado.dia = isoDe(new Date(d.getFullYear(), d.getMonth() + n, 1, 12));
  } else {
    estado.dia = sumarDias(estado.dia, n * (ag.modo === "semana" ? 7 : 1));
  }
  cargarAgenda();
}

// --- Carga ------------------------------------------------------------------------------

async function cargarAgenda() {
  if (ag.pestana !== "agenda") return abrirPestanaAgenda(ag.pestana);
  $("#dia").value = estado.dia;
  $("#ag-titulo").textContent = tituloRango();
  $$("[data-ag-modo]").forEach((b) => b.classList.toggle("activa", b.dataset.agModo === ag.modo));
  $$("[data-ag-agrupar]").forEach((b) => b.classList.toggle("activa", ag.modo === "dia" && b.dataset.agAgrupar === estado.agrupar));
  const rejilla = $("#agenda");
  const [desde, hasta] = rango();
  const pedidos = [api(`/citas?desde=${desde}&hasta=${hasta}`)];
  if (ag.modo !== "mes") pedidos.push(horariosDe(desde));
  if (estado.agrupar === "recurso" && !estado.recursos) pedidos.push(api("/recursos").then((r) => { estado.recursos = r; }).catch(() => { estado.recursos = []; }));
  try {
    [ag.citas] = await Promise.all(pedidos);
  } catch (err) {
    rejilla.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  pintarAgenda();
  pintarIngresos(desde, hasta);
  pintarObjetivos();
  pintarAlarmasDeHoy();
}

async function horariosDe(iso) {
  const lunes = lunesDe(iso);
  if (!ag.horarios[lunes]) {
    try { ag.horarios[lunes] = await api(`/horarios/semana?fecha=${lunes}`); } catch { ag.horarios[lunes] = null; }
  }
  return ag.horarios[lunes];
}

async function pintarIngresos(desde, hasta) {
  const caja = $("#ag-ingresos");
  caja.hidden = !esAdminAg();
  if (caja.hidden) return;
  try {
    const r = await api(`/agenda/ingresos?desde=${desde}&hasta=${hasta}`);
    caja.innerHTML = `<span class="ingreso hecho">Realizados <b>${euros(r.realizados)}</b></span>
      <span class="ingreso pendiente">Pendientes <b>${euros(r.pendientes)}</b></span>`;
  } catch { caja.hidden = true; }
}

// Objetivo del día y del mes junto a «Configuración»: el de quien está en la app (destacado) y el del centro
function bloqueObjetivo(titulo, o, claseExtra = "") {
  const parte = (etq, vendido, objetivo) => {
    const pct = objetivo ? Math.round((vendido / objetivo) * 100) : null;
    return `<span class="obj-parte">${etq} <b>${euros(vendido)}</b>${objetivo ? ` / ${euros(objetivo)}` : ""}
      ${objetivo ? `<span class="obj-barra" title="${pct} %"><i style="width:${Math.min(100, pct)}%"></i></span>` : ""}</span>`;
  };
  return `<span class="obj-bloque ${claseExtra}"><strong>${esc(titulo)}</strong>
    ${parte("Día", o.vendido_dia, o.objetivo_dia)}${parte("Mes", o.vendido_mes, o.objetivo_mes)}</span>`;
}
async function pintarObjetivos() {
  const caja = $("#ag-objetivos");
  if (!caja) return;
  try {
    const r = await api(`/agenda/objetivos?fecha=${estado.dia || hoyISO()}`);
    const partes = [];
    if (r.personal) partes.push(bloqueObjetivo(r.personal.nombre, r.personal, "yo"));
    if (r.centro) partes.push(bloqueObjetivo("Centro", r.centro));
    caja.innerHTML = partes.join("");
    caja.hidden = !partes.length;
  } catch { caja.hidden = true; }
}
setInterval(() => { if (!$("#app").hidden) pintarObjetivos(); }, 300000);

// --- Pintar -----------------------------------------------------------------------------

// Citas de quien ya no está en activo (Equipo/Horarios → «Quién trabaja en el centro»): ocultas, como en Koibox
function esDeOtra(c) {
  if (!c.profesional_id) return false;
  const p = estado.profesionales.find((x) => x.id === c.profesional_id);
  return Boolean(p && !p.activa);
}

// --- Filtros del buscador (como el desplegable «Buscar» de Koibox): familias, empleadas, cabinas, estados ---
// Una lista vacía = todas. Estados por defecto como Koibox: sin anuladas ni perdidas.

const ESTADOS = ["Realizada", "Pendiente", "Anulada por centro", "Perdida", "Anulada por el usuario"];
const ESTADOS_POR_DEFECTO = ["Realizada", "Pendiente"];
// Estados retirados (david 2026-12-23): ya no se ofrecen; las citas antiguas que los tengan se siguen viendo.
const ESTADOS_RETIRADOS = /sin confirm|bonificad|en proceso/i;

function filtrosPorDefecto() {
  return { categorias: [], profesionales: [], recursos: [], estados: [...ESTADOS_POR_DEFECTO] };
}
function leerFiltros() {
  try {
    const f = { ...filtrosPorDefecto(), ...JSON.parse(localStorage.getItem("olivia-ag-filtros") || "{}") };
    f.estados = (f.estados || []).filter((e) => !ESTADOS_RETIRADOS.test(e));
    return f;
  } catch { return filtrosPorDefecto(); }
}
ag.filtros = leerFiltros();
function guardarFiltros() { localStorage.setItem("olivia-ag-filtros", JSON.stringify(ag.filtros)); }

async function pintarFiltros() {
  if (!ag.categorias) { try { ag.categorias = await api("/categorias"); } catch { ag.categorias = []; } }
  if (!estado.recursos) { try { estado.recursos = await api("/recursos"); } catch { estado.recursos = []; } }
  const estadosVistos = [...new Set(ag.citas.map((c) => c.estado).filter(Boolean))];
  const opciones = {
    categorias: { titulo: "Familias", lista: ag.categorias.filter((c) => c.servicios).map((c) => [String(c.id), c.nombre, c.color]) },
    profesionales: { titulo: "Empleadas", lista: estado.profesionales.filter((p) => p.activa).map((p) => [String(p.id), p.nombre]) },
    recursos: { titulo: "Cabinas y equipos", lista: estado.recursos.filter((r) => r.activo).map((r) => [String(r.id), r.nombre]) },
    estados: { titulo: "Estados", lista: [...new Set([...ESTADOS, ...estadosVistos.filter((e) => !ESTADOS_RETIRADOS.test(e))])].map((e) => [e, e]) },
  };
  for (const caja of $$("#ag-filtros .ag-filtro")) {
    const clave = caja.dataset.filtro;
    const { titulo, lista } = opciones[clave];
    const marcados = new Set(ag.filtros[clave]);
    const resumen = !marcados.size ? "Todas" : marcados.size === 1 ? (lista.find(([v]) => marcados.has(v))?.[1] || "1") : `${marcados.size} seleccionadas`;
    caja.innerHTML = `<details><summary><span class="nota">${titulo}</span> <b>${esc(resumen)}</b></summary>
      <div class="menu">
        <div class="menu-botones"><button class="enlace" data-todos="1">Marcar todos</button><button class="enlace" data-todos="0">Desmarcar todos</button></div>
        ${lista.map(([v, n, color]) => `<label class="casilla"><input type="checkbox" value="${esc(v)}" ${marcados.has(v) ? "checked" : ""}>
          ${color ? `<span class="muestra" style="background:${esc(color)}"></span>` : ""}${esc(n)}</label>`).join("") || `<p class="nota">Nada que elegir.</p>`}
      </div></details>`;
    const aplicar = () => {
      ag.filtros[clave] = $$("input:checked", caja).map((i) => i.value);
      guardarFiltros();
      const abierto = $("details", caja).open;
      pintarFiltros().then(() => { $("details", caja).open = abierto; });
      pintarAgenda();
    };
    $$("input", caja).forEach((i) => i.addEventListener("change", aplicar));
    $$("[data-todos]", caja).forEach((b) => b.addEventListener("click", () => {
      $$("input", caja).forEach((i) => { i.checked = b.dataset.todos === "1"; });
      aplicar();
    }));
  }
  const activos = ["categorias", "profesionales", "recursos"].some((k) => ag.filtros[k].length) ||
    ag.filtros.estados.join() !== ESTADOS_POR_DEFECTO.join();
  $("#ag-filtros-abrir").classList.toggle("activa", activos);
}

function pasaFiltros(c) {
  const f = ag.filtros;
  if (f.categorias.length && !c.categoria_ids?.some((id) => f.categorias.includes(String(id)))) return false;
  if (f.profesionales.length && !f.profesionales.includes(String(c.profesional_id))) return false;
  if (f.recursos.length && !c.recurso_ids?.some((id) => f.recursos.includes(String(id)))) return false;
  if (f.estados.length && !ESTADOS_RETIRADOS.test(c.estado || "") && !f.estados.includes(c.estado || "")) return false;
  return true;
}

function citasVisibles() {
  return ag.citas.filter((c) => (ag.verOtras || !esDeOtra(c)) && pasaFiltros(c) &&
    (!ag.buscar || sinTildes(`${c.clienta_codigo || ""} ${c.clienta || ""} ${c.clienta_movil || ""} ${c.titulo || ""} ${c.servicios.join(" ")} ${c.profesional || ""} ${c.recursos.join(" ")}`).includes(ag.buscar)));
}

// Avisos flotantes: no empujan la agenda y se quitan con una X (los de un día vuelven a salir otro día)
const avisosCerrados = new Set();
const botonX = (clave) => `<button class="ag-x" data-cerrar-aviso="${esc(clave)}" aria-label="Quitar aviso" title="Quitar aviso">✕</button>`;
function enlazarX(caja, repintar) {
  $$("[data-cerrar-aviso]", caja).forEach((b) => b.addEventListener("click", () => { avisosCerrados.add(b.dataset.cerrarAviso); repintar(); }));
}

// Ajusta HORA_INICIO/HORA_FIN a los turnos y citas de los días que se ven
function ajustarHoras(dias, citas) {
  let ini = Infinity, fin = -Infinity;
  for (const iso of dias) {
    const sem = ag.horarios[lunesDe(iso)];
    for (const fila of sem?.profesionales || []) {
      for (const [a, b] of fila.dias.find((d) => d.fecha === iso)?.tramos || []) {
        ini = Math.min(ini, minutos(a));
        fin = Math.max(fin, minutos(b));
      }
    }
  }
  for (const c of citas) {
    if (!c.hora_inicio || !dias.includes(c.fecha)) continue;
    const a = minutos(c.hora_inicio);
    ini = Math.min(ini, a);
    fin = Math.max(fin, c.hora_fin ? minutos(c.hora_fin) : a + 30);
  }
  if (!Number.isFinite(ini) || fin <= ini) { HORA_INICIO = 9; HORA_FIN = 21; return; }
  HORA_INICIO = Math.max(0, Math.floor(ini / 60));
  HORA_FIN = Math.min(24, Math.ceil(fin / 60));
}

// ¿Trabaja ese día? null = no tiene horario puesto en Configuración › Horarios
// El código de clienta siempre delante del nombre
function conCodigo(c) {
  return c.clienta_codigo ? `${c.clienta_codigo} · ${c.clienta}` : c.clienta;
}

function trabajaEseDia(nombre, iso) {
  const tramos = tramosDe(nombre, iso);
  return tramos === null ? null : tramos.length > 0;
}

function pintarAgenda() {
  const otras = ag.citas.filter(esDeOtra).length;
  $("#ag-ancho").classList.toggle("activa", ag.ancho);
  $("#agenda").classList.toggle("ancha", ag.ancho);
  $("#agenda").classList.toggle("mes", ag.modo === "mes");
  $("#agenda").classList.toggle("solo-huecos", ag.soloHuecos && ag.modo === "dia");
  if (ag.modo === "mes") pintarMes();
  else if (ag.modo === "semana") pintarSemana();
  else pintarDia();
  pintarContadores();
}

// --- Huecos libres ----------------------------------------------------------------------
// Un hueco es un rato dentro del turno de la empleada sin citas ni bloqueos, de HUECO_MIN minutos o más.
// Se calcula con todas sus citas del día (no solo las que dejan ver los filtros), sin contar anuladas ni perdidas.
// Hoy, lo que ya ha pasado no cuenta.

function huecosDe(prof, iso) {
  const tramos = tramosDe(prof.nombre, iso);
  if (!tramos || !tramos.length) return [];
  const ocupado = ag.citas.filter((c) => c.profesional_id === prof.id && c.fecha === iso && c.hora_inicio && !ANULADA.test(c.estado || ""))
    .map((c) => { const a = minutos(c.hora_inicio); return [a, c.hora_fin ? minutos(c.hora_fin) : a + 30]; });
  const sem = ag.horarios[lunesDe(iso)];
  const dia = sem?.profesionales?.find((x) => x.profesional_id === prof.id)?.dias.find((d) => d.fecha === iso);
  for (const b of dia?.bloqueos || []) if (b.inicio && b.fin) ocupado.push([minutos(b.inicio), minutos(b.fin)]);
  ocupado.sort((x, y) => x[0] - y[0]);
  let corte = 0;
  if (iso === hoyISO()) { const d = new Date(); corte = Math.ceil((d.getHours() * 60 + d.getMinutes()) / 5) * 5; }
  if (iso < hoyISO()) return [];
  const huecos = [];
  for (const [a, b] of [...tramos].sort()) {
    let desde = Math.max(minutos(a), corte);
    const fin = minutos(b);
    for (const [oi, of] of ocupado) {
      if (of <= desde || oi >= fin) continue;
      if (oi - desde >= HUECO_MIN) huecos.push([desde, oi]);
      desde = Math.max(desde, of);
    }
    if (fin - desde >= HUECO_MIN) huecos.push([desde, fin]);
  }
  return huecos;
}

function hhmm(m) { return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; }
function duracion(m) { const h = Math.floor(m / 60), r = m % 60; return h ? `${h} h${r ? ` ${r}` : ""}` : `${r} min`; }

function cajasHueco(huecos) {
  return huecos.map(([a, b]) => `<div class="hueco" data-ini="${a}" data-fin="${b}" style="top:${((a - HORA_INICIO * 60) / 60) * PX_HORA + 1}px;height:${((b - a) / 60) * PX_HORA - 2}px"
      title="Libre de ${hhmm(a)} a ${hhmm(b)}: pulsa para dar una cita"><span class="hueco-texto">＋ Libre ${duracion(b - a)}</span><span class="hueco-hora" hidden></span></div>`).join("");
}

// Bajo el nombre: cuándo vuelve a estar libre (hoy) o su primer hueco (otro día)
function libreDesde(prof, iso, huecos) {
  const tramos = tramosDe(prof.nombre, iso);
  if (!tramos) return "";
  if (!tramos.length) return `<small class="libre-desde nada">no trabaja</small>`;
  if (!huecos.length) return `<small class="libre-desde nada">${iso < hoyISO() ? "" : "completa"}</small>`;
  const [a] = huecos[0];
  if (iso === hoyISO()) {
    const d = new Date(), ahora = d.getHours() * 60 + d.getMinutes();
    return `<small class="libre-desde">${a <= ahora + 5 ? "libre ahora" : `libre ${hhmm(a)}`}</small>`;
  }
  return `<small class="libre-desde">primer hueco ${hhmm(a)}</small>`;
}

// Al pasar el ratón por un hueco se ve la hora a la que caería la cita (redondeada a 5 minutos)
function enlazarHuecos(rejilla) {
  $$(".hueco", rejilla).forEach((h) => {
    const etiqueta = $(".hueco-hora", h);
    h.addEventListener("mousemove", (e) => {
      const y = e.clientY - h.closest(".columna-cuerpo").getBoundingClientRect().top;
      let m = Math.floor((HORA_INICIO * 60 + (y / PX_HORA) * 60) / 5) * 5;
      m = Math.min(Math.max(m, Number(h.dataset.ini)), Number(h.dataset.fin) - 5);
      etiqueta.hidden = false;
      etiqueta.textContent = `+${hhmm(m)}`;
      etiqueta.style.top = `${e.clientY - h.getBoundingClientRect().top - 10}px`;
    });
    h.addEventListener("mouseleave", () => { etiqueta.hidden = true; });
  });
}

// Contador de arriba: huecos libres (vista Día por empleadas)
function pintarContadores() {
  const caja = $("#ag-contadores");
  if (!caja) return;
  const conHuecos = ag.modo === "dia" && estado.agrupar !== "recurso";
  const n = conHuecos ? $$("#agenda .hueco").length : 0;
  caja.innerHTML = conHuecos ? `<button class="contador-ag huecos ${ag.soloHuecos ? "activa" : ""}" data-contador="huecos" title="Resaltar los huecos libres">Libres <b>${n}</b></button>` : "";
  $("[data-contador=huecos]", caja)?.addEventListener("click", () => { ag.soloHuecos = !ag.soloHuecos; pintarAgenda(); });
}

// Reparte las citas que se pisan en carriles, para que no se tapen unas a otras
function carriles(lista) {
  const orden = lista.filter((c) => c.hora_inicio).map((c) => {
    const ini = Math.max(minutos(c.hora_inicio), HORA_INICIO * 60);
    return { c, ini, fin: Math.max(c.hora_fin ? minutos(c.hora_fin) : ini + 30, ini + 5) };
  }).sort((a, b) => a.ini - b.ini || b.fin - a.fin);
  let grupo = [], finGrupo = -1;
  const cerrar = () => { const n = Math.max(...grupo.map((x) => x.carril)) + 1; grupo.forEach((x) => { x.de = n; }); };
  for (const x of orden) {
    if (x.ini >= finGrupo && grupo.length) { cerrar(); grupo = []; }
    const ocupados = new Set(grupo.filter((y) => y.fin > x.ini).map((y) => y.carril));
    let k = 0;
    while (ocupados.has(k)) k++;
    x.carril = k;
    grupo.push(x);
    finGrupo = Math.max(finGrupo, x.fin);
  }
  if (grupo.length) cerrar();
  return orden;
}

// Las citas realizadas salen en un tono más oscuro de su color, como en Koibox
function oscurecer(hex) {
  const n = parseInt(hex.slice(1), 16);
  const f = (v) => Math.round(v * 0.8).toString(16).padStart(2, "0");
  return `#${f(n >> 16)}${f((n >> 8) & 255)}${f(n & 255)}`;
}

function iconos(c) {
  const a = c.avisos;
  return (c.profesional_pedida ? "📌 " : "") + (/realizad/i.test(c.estado || "") ? "✓ " : "") + (a?.recursos_ocupados?.length ? "⛔ " : "") + (a?.consentimientos_pendientes?.length ? "✍ " : "") +
    (c.observaciones ? "≡ " : "") + (/online|web|widget|app/i.test(c.origen || "") ? "@ " : "");
}

function bloqueCita(x, otra) {
  const c = x.c;
  const top = ((x.ini - HORA_INICIO * 60) / 60) * PX_HORA;
  const h = Math.max(((x.fin - x.ini) / 60) * PX_HORA - 2, 18);
  const anulada = ANULADA.test(c.estado || "");
  const a = c.avisos;
  const clase = a?.recursos_ocupados?.length ? "recurso-ocupado" : a?.consentimientos_pendientes?.length ? "sin-firma" : "";
  const avisoTexto = a ? [a.recursos_ocupados?.length ? "Ocupado a la vez por otra cita: " + a.recursos_ocupados.join(", ") : "",
    a.consentimientos_pendientes?.length ? "Sin firmar: " + a.consentimientos_pendientes.join(", ") : ""].filter(Boolean).join(" · ") : "";
  // Color de la familia del servicio, como en Koibox; los avisos ⛔/✍ mandan sobre el color
  const realizada = /realizad/i.test(c.estado || "");
  const color = clase !== "recurso-ocupado" && /^#[0-9a-f]{6}$/i.test(c.color || "") ? `;background:${realizada ? oscurecer(c.color) : c.color}` : "";
  const ancho = 100 / (x.de || 1);
  const quien = c.clienta ? `[${conCodigo(c)}${c.clienta_movil ? ` - ${c.clienta_movil}` : ""}]` : "";
  // N roja: cliente nuevo (alta hace menos de 3 meses) y también la cita sin ficha («Anónimo» en Koibox)
  const anonima = !c.clienta_id || /an[oó]nim/i.test(c.clienta || "");
  const nueva = c.clienta_nueva || anonima
    ? `<span class="clienta-nueva" title="${anonima ? "Cliente sin ficha (anónimo)" : "Cliente nuevo: alta hace menos de 3 meses"}">N</span> ` : "";
  // Tramos de espera (la clienta espera y la profesional está libre): rayados dentro del bloque
  const bandas = (c.esperas || []).map(([e1, e2]) => {
    const a = Math.max(minutos(e1), x.ini), b = Math.min(minutos(e2), x.fin);
    return b > a ? `<i class="espera" title="Espera: ${e1} – ${e2}" style="top:${((a - x.ini) / 60) * PX_HORA}px;height:${((b - a) / 60) * PX_HORA}px"></i>` : "";
  }).join("");
  if (c.bloqueo) {
    return `<div class="cita-bloque es-bloqueo ${c.origen === "olivia" ? "de-olivia" : ""}" data-cita="${c.id}"
      style="top:${top}px;height:${h}px;left:calc(${x.carril * ancho}% + 3px);width:calc(${ancho}% - 6px);right:auto"
      title="${esc(`${c.hora_inicio}–${c.hora_fin || ""} · ${c.titulo || "Bloqueo"} · ${c.profesional || ""}`)}"><b>⛔ ${c.hora_inicio} - ${c.hora_fin || ""}</b>${esc(c.titulo || "Bloqueo")}</div>`;
  }
  return `<div class="cita-bloque ${anulada ? "anulada" : ""} ${clase} ${c.origen === "olivia" ? "de-olivia" : ""}" data-cita="${c.id}"
      style="top:${top}px;height:${h}px;left:calc(${x.carril * ancho}% + 3px);width:calc(${ancho}% - 6px);right:auto${color}"
      title="${esc(`${c.hora_inicio}–${c.hora_fin || ""} ${c.clienta || ""} · ${c.servicios.join(", ")}${c.recursos.length ? " · " + c.recursos.join(", ") : ""} · ${c.profesional || ""} · ${c.estado || ""}${avisoTexto ? " · " + avisoTexto : ""}`)}">
      <b>${c.origen === "olivia" ? '<span class="marca-olivia">OlivIA</span> ' : ""}${nueva}${iconos(c)}${c.hora_inicio} - ${c.hora_fin || ""}</b>${esc(quien)}${quien ? ": " : ""}${esc(c.servicios.join(", ") || c.titulo || "")}${otra ? `<small>${esc(otra)}</small>` : ""}${bandas}</div>`;
}

function reglaHoras(alto) {
  return Array.from({ length: HORA_FIN - HORA_INICIO }, (_, i) =>
    `<div class="hora-linea" style="top:${i * PX_HORA}px">${String(HORA_INICIO + i).padStart(2, "0")}:00</div>`).join("") +
    `<div class="hora-cuarto" style="height:${alto}px;background-size:100% ${PX_HORA / 4}px"></div>`;
}

function lineaAhora(iso) {
  if (iso !== hoyISO()) return "";
  const d = new Date();
  const m = d.getHours() * 60 + d.getMinutes();
  if (m < HORA_INICIO * 60 || m > HORA_FIN * 60) return "";
  return `<div class="linea-ahora" style="top:${((m - HORA_INICIO * 60) / 60) * PX_HORA}px"></div>`;
}

// Fuera de turno en gris, como en Koibox
function sombraTurno(tramos) {
  if (!tramos) return "";
  const partes = [];
  let desde = HORA_INICIO * 60;
  for (const [a, b] of [...tramos].sort()) {
    const ini = minutos(a), fin = minutos(b);
    if (ini > desde) partes.push([desde, ini]);
    desde = Math.max(desde, fin);
  }
  if (desde < HORA_FIN * 60) partes.push([desde, HORA_FIN * 60]);
  return partes.map(([a, b]) => `<div class="fuera-turno" style="top:${((a - HORA_INICIO * 60) / 60) * PX_HORA}px;height:${((b - a) / 60) * PX_HORA}px"></div>`).join("");
}

// Bloqueos de Koibox (comida, médico…) que no son citas de OlivIA: franja gris con su título, solo para ver
function bloqueosKoibox(prof, iso) {
  const sem = ag.horarios[lunesDe(iso)];
  const dia = sem?.profesionales?.find((x) => x.profesional_id === prof.id)?.dias.find((d) => d.fecha === iso);
  return (dia?.bloqueos || []).filter((b) => !b.cita_id && b.inicio && b.fin).map((b) => {
    const ini = minutos(b.inicio), fin = minutos(b.fin);
    return `<div class="bloqueo-koibox" style="top:${((ini - HORA_INICIO * 60) / 60) * PX_HORA}px;height:${((fin - ini) / 60) * PX_HORA}px"
      title="${esc(`${b.inicio}–${b.fin} · ${b.titulo || "Bloqueo"} (Koibox)`)}"><b>⛔ ${esc(b.inicio)} - ${esc(b.fin)}</b>${esc(b.titulo || "Bloqueo")}</div>`;
  }).join("");
}

function tramosDe(nombre, iso) {
  const sem = ag.horarios[lunesDe(iso)];
  const fila = sem?.profesionales?.find((p) => p.profesional === nombre);
  if (!fila || fila.sin_horario) return null;
  return fila.dias.find((d) => d.fecha === iso)?.tramos || [];
}

function pintarDia() {
  const rejilla = $("#agenda");
  const citas = citasVisibles();
  const columnas = new Map();
  if (estado.agrupar === "recurso") {
    const elegidos = ag.filtros.recursos;
    for (const r of (estado.recursos || []).filter((x) => x.activo && (!elegidos.length || elegidos.includes(String(x.id))))) columnas.set(r.nombre, []);
    for (const c of citas) {
      for (const clave of (c.recursos.length ? c.recursos : ["Sin cabina"])) {
        if (!columnas.has(clave)) columnas.set(clave, []);
        columnas.get(clave).push(c);
      }
    }
  } else {
    const elegidas = ag.filtros.profesionales;
    const conCitas = new Set(citas.map((c) => c.profesional_id));
    const ocultas = [];
    for (const p of estado.profesionales.filter((x) => x.activa && (!elegidas.length || elegidas.includes(String(x.id))))) {
      // No trabaja ese día (o no tiene horario) y no tiene citas: fuera, salvo que se pida verlas
      if (trabajaEseDia(p.nombre, estado.dia) !== true && !conCitas.has(p.id) && !ag.verSinTurno) { ocultas.push(p.nombre); continue; }
      columnas.set(p.nombre, []);
    }
    for (const c of citas) {
      const clave = c.profesional || "Sin asignar";
      if (!columnas.has(clave)) columnas.set(clave, []);
      columnas.get(clave).push(c);
    }
  }
  ajustarHoras([estado.dia], citas);
  const lista = [...columnas.entries()].filter(([, l]) => l.length || estado.agrupar !== "recurso");
  if (!lista.length || !citas.length && ag.buscar) {
    rejilla.innerHTML = `<p class="vacio">${ag.buscar ? "Ninguna cita con esa búsqueda." : "No hay citas este día."}</p>`;
    return;
  }
  const alto = (HORA_FIN - HORA_INICIO) * PX_HORA;
  rejilla.innerHTML = lista.map(([nombre, l]) => {
    const prof = estado.agrupar === "recurso" ? null : (estado.profesionales || []).find((x) => x.nombre === nombre);
    const huecos = prof ? huecosDe(prof, estado.dia) : [];
    return `
    <div class="columna" ${datosColumna(nombre)}><h3>${prof ? cabeceraProfesional(nombre) + libreDesde(prof, estado.dia, huecos) : esc(nombre)}</h3>
      <div class="columna-cuerpo" style="height:${alto}px">${reglaHoras(alto)}
        ${estado.agrupar === "recurso" ? "" : sombraTurno(tramosDe(nombre, estado.dia))}
        ${cajasHueco(huecos)}
        ${prof ? bloqueosKoibox(prof, estado.dia) : ""}
        ${carriles(l).map((x) => bloqueCita(x, estado.agrupar === "recurso" ? (x.c.profesional || "") : x.c.recursos.join(", "))).join("")}
        ${lineaAhora(estado.dia)}
      </div></div>`;
  }).join("");
  enlazarHuecos(rejilla);
  $$("[data-foto-de]", rejilla).forEach((b) => b.addEventListener("click", () => cambiarFotoPerfil(Number(b.dataset.fotoDe))));
  if (estado.agrupar !== "recurso") enlazarOrdenColumnas(rejilla);
  // Pulsar un hueco libre abre «Nueva cita» con esa empleada (o cabina) y esa hora, redondeada a 5 minutos
  $$(".columna", rejilla).forEach((col) => $(".columna-cuerpo", col).addEventListener("click", (e) => {
    if (e.target.closest(".cita-bloque")) return;
    const y = e.clientY - e.currentTarget.getBoundingClientRect().top;
    let minutos = Math.round((HORA_INICIO * 60 + (y / PX_HORA) * 60) / 5) * 5;
    const hueco = e.target.closest(".hueco");
    if (hueco) {  // la misma hora que enseña la etiqueta del hueco
      minutos = Math.floor((HORA_INICIO * 60 + (y / PX_HORA) * 60) / 5) * 5;
      minutos = Math.min(Math.max(minutos, Number(hueco.dataset.ini)), Number(hueco.dataset.fin) - 5);
    }
    const hora = `${String(Math.floor(minutos / 60)).padStart(2, "0")}:${String(minutos % 60).padStart(2, "0")}`;
    abrirNuevaCita({ fecha: estado.dia, hora, profesional_id: Number(col.dataset.prof) || null, recurso_id: Number(col.dataset.recurso) || null });
  }));
  enlazarCitas();
  enlazarArrastreCitas(rejilla);
}

// Arrastrar una cita con el ratón a otra empleada (o cabina) y/u otra hora. Solo las citas creadas en OlivIA:
// las de Koibox se vuelven a copiar de allí y no se pueden cambiar desde aquí.
let arrastreCita = null;
let ultimoArrastre = 0;

function avisoAgenda(texto, error = false) {
  let t = $("#ag-aviso-mover");
  if (!t) {
    t = document.createElement("div");
    t.id = "ag-aviso-mover";
    t.setAttribute("role", "status");
    ($("#ag-flotantes") || document.body).appendChild(t);
  }
  t.className = "ag-alarma " + (error ? "error" : "");
  t.innerHTML = `<span></span>${botonX("toast")}`;
  t.firstChild.textContent = texto;
  $(".ag-x", t).addEventListener("click", () => { t.hidden = true; });
  t.hidden = false;
  clearTimeout(t._t);
  t._t = setTimeout(() => { t.hidden = true; }, 6000);
}

function enlazarArrastreCitas(rejilla) {
  $$(".cita-bloque[data-cita]", rejilla).forEach((b) => b.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "mouse" || e.button !== 0) return;
    const c = ag.citas.find((x) => x.id === Number(b.dataset.cita));
    if (!c) return;
    c._colRecurso = b.closest(".columna")?.dataset.recurso || "";
    arrastreCita = { b, c, x0: e.clientX, y0: e.clientY, activo: false, destino: null, dmin: 0 };
  }));
}

function destinoArrastre(e) {
  const col = document.elementsFromPoint(e.clientX, e.clientY).map((el) => el.closest?.(".columna")).find(Boolean);
  return col && (col.dataset.prof || col.dataset.recurso) ? col : null;
}

document.addEventListener("pointermove", (e) => {
  const a = arrastreCita;
  if (!a) return;
  const dx = e.clientX - a.x0, dy = e.clientY - a.y0;
  if (!a.activo) {
    if (Math.hypot(dx, dy) < 6) return;
    a.activo = true;
    a.b.classList.add("arrastrando");
    document.body.classList.add("arrastrando-cita");
  }
  a.dmin = Math.abs(dy) < 8 ? 0 : Math.round(((dy / PX_HORA) * 60) / 5) * 5;
  a.b.style.transform = `translate(${dx}px, ${(a.dmin / 60) * PX_HORA}px)`;
  const col = destinoArrastre(e);
  if (a.destino !== col) {
    a.destino?.classList.remove("soltar-cita");
    col?.classList.add("soltar-cita");
    a.destino = col;
  }
});

document.addEventListener("pointerup", async () => {
  const a = arrastreCita;
  arrastreCita = null;
  if (!a || !a.activo) return;
  ultimoArrastre = Date.now();
  document.body.classList.remove("arrastrando-cita");
  a.destino?.classList.remove("soltar-cita");
  a.b.classList.remove("arrastrando");
  a.b.style.transform = "";
  await soltarCita(a.c, a.destino, a.dmin);
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !arrastreCita?.activo) return;
  arrastreCita.b.style.transform = "";
  arrastreCita.b.classList.remove("arrastrando");
  arrastreCita.destino?.classList.remove("soltar-cita");
  document.body.classList.remove("arrastrando-cita");
  arrastreCita = null;
  ultimoArrastre = Date.now();
});

async function soltarCita(c, col, dmin) {
  if (c.origen !== "olivia" || c.koibox_id != null) {
    return avisoAgenda("Esta cita es de Koibox: para moverla, en Koibox.", true);
  }
  if (!col) return;
  if (c.profesional_pedida && !window.confirm("📌 La clienta pidió expresamente a esta profesional: la cita no se tendría que mover.\n\n¿Moverla igualmente?")) return;
  const cambio = {};
  if (estado.agrupar === "recurso") {
    const nuevo = Number(col.dataset.recurso), viejo = Number(c._colRecurso) || null;
    if (!nuevo) return;
    if (nuevo !== viejo) cambio.recurso_ids = [...new Set([...c.recurso_ids.filter((i) => i !== viejo), nuevo])];
  } else {
    const nueva = Number(col.dataset.prof);
    if (nueva && nueva !== c.profesional_id) cambio.profesional_id = nueva;
  }
  if (dmin) {
    cambio.hora_inicio = hhmm(minutos(c.hora_inicio) + dmin);
    if (c.hora_fin) cambio.hora_fin = hhmm(minutos(c.hora_fin) + dmin);
  }
  if (!Object.keys(cambio).length) return;
  const lanzar = (forzar) => api(`/citas-olivia/${c.id}`, { method: "PATCH", body: JSON.stringify({ ...cambio, forzar }) });
  try {
    try {
      await lanzar(false);
    } catch (err) {
      if (err.status !== 409 || !err.datos?.choques) throw err;
      const quien = err.datos.choques.map((x) => `${x.hora_inicio}–${x.hora_fin || ""} ${x.clienta || x.titulo || ""}`).join("\n");
      if (!window.confirm(`Ese hueco ya está ocupado:\n${quien}\n\n¿Mover la cita igualmente?`)) return;
      await lanzar(true);
    }
    avisoAgenda("Cita movida.");
  } catch (err) {
    avisoAgenda(err.message, true);
  }
  cargarAgenda();
}

// Botón verde de WhatsApp (como Koibox): abre WhatsApp con el recordatorio de la cita ya escrito.
// Lo envía la persona a mano desde su WhatsApp; OlivIA no manda nada ni gasta mensajes de pago.
function numeroWhatsApp(movil) {
  const d = String(movil || "").replace(/\D/g, "");
  if (!d) return "";
  return d.length === 9 ? "34" + d : d.replace(/^00/, "");
}

function textoRecordatorio(c) {
  const nombre = (c.clienta || "").trim().split(/\s+/)[0] || "";
  const servicios = (c.servicios || []).join(", ") || c.titulo || "";
  return `Hola ${nombre} 👋 Te recordamos tu cita en Selfie Beauty el ${new Date(c.fecha + "T12:00").toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" }).replace(",", "")} a las ${(c.hora_inicio || "").slice(0, 5)}`
    + `${servicios ? ` (${servicios})` : ""}${c.profesional ? ` con ${c.profesional}` : ""}. Si no puedes venir, avísanos, por favor. ¡Te esperamos!`;
}

function botonWhatsApp(movil, texto, titulo = "Enviar recordatorio por WhatsApp") {
  const n = numeroWhatsApp(movil);
  if (!n) return "";
  return `<a class="boton-whatsapp" href="https://wa.me/${n}${texto ? "?text=" + encodeURIComponent(texto) : ""}" target="_blank" rel="noopener" title="${esc(titulo)}" aria-label="${esc(titulo)}">`
    + `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm0 18.2c-1.5 0-3-.4-4.3-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.3-.4.3-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.7 11.8 11.8 0 0 0 4.5 4c1.7.7 2.3.8 3.2.6.5-.1 1.5-.6 1.7-1.2.2-.6.2-1.1.1-1.2l-.4-.3z"/></svg></a>`;
}

function datosColumna(nombre) {
  if (estado.agrupar === "recurso") {
    const r = (estado.recursos || []).find((x) => x.nombre === nombre);
    return r ? `data-recurso="${r.id}"` : "";
  }
  const p = (estado.profesionales || []).find((x) => x.nombre === nombre);
  return p ? `data-prof="${p.id}"` : "";
}

// Administración arrastra la cabecera de una empleada para cambiar el orden de las columnas.
// El orden se guarda en el servidor: es el mismo en todos los ordenadores y tablets del centro.
function enlazarOrdenColumnas(rejilla) {
  if (estado.yo?.rol !== "admin") return;
  let arrastrada = null;
  const limpiar = () => $$(".columna", rejilla).forEach((x) => x.classList.toggle("moviendo", false) || x.classList.toggle("soltar-antes", false) || x.classList.toggle("soltar-despues", false));
  $$(".columna[data-prof]", rejilla).forEach((col) => {
    const cab = $("h3", col);
    cab.draggable = true;
    cab.classList.add("arrastrable");
    cab.title = "Arrastra para cambiar el orden de las columnas";
    cab.addEventListener("dragstart", (e) => {
      arrastrada = Number(col.dataset.prof);
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", String(arrastrada));
      col.classList.add("moviendo");
    });
    cab.addEventListener("dragend", () => { arrastrada = null; limpiar(); });
    col.addEventListener("dragover", (e) => {
      if (arrastrada === null || arrastrada === Number(col.dataset.prof)) return;
      e.preventDefault();
      const r = col.getBoundingClientRect();
      const despues = e.clientX > r.left + r.width / 2;
      col.classList.toggle("soltar-despues", despues);
      col.classList.toggle("soltar-antes", !despues);
    });
    col.addEventListener("dragleave", () => { col.classList.toggle("soltar-antes", false); col.classList.toggle("soltar-despues", false); });
    col.addEventListener("drop", (e) => {
      if (arrastrada === null) return;
      e.preventDefault();
      moverColumna(arrastrada, Number(col.dataset.prof), col.classList.contains("soltar-despues"));
    });
  });
}

async function moverColumna(id, destino, despues) {
  if (id === destino) return;
  const antes = [...estado.profesionales];
  const lista = estado.profesionales.filter((p) => p.id !== id);
  const movida = estado.profesionales.find((p) => p.id === id);
  const i = lista.findIndex((p) => p.id === destino);
  if (!movida || i < 0) return;
  lista.splice(despues ? i + 1 : i, 0, movida);
  estado.profesionales = lista;
  pintarDia();
  try {
    await api("/profesionales/orden", { method: "PUT", body: JSON.stringify({ ids: lista.filter((p) => p.activa).map((p) => p.id) }) });
  } catch (err) {
    estado.profesionales = antes;
    pintarDia();
    alert(`No se pudo guardar el orden: ${err.message}`);
  }
}

// Recuadro con la foto del perfil (o la inicial mientras no la tenga); ella o administración la cambian pulsándolo
function cabeceraProfesional(nombre) {
  const p = (estado.profesionales || []).find((x) => x.nombre === nombre);
  const puede = p && (estado.yo?.rol === "admin" || estado.yo?.profesional_id === p.id);
  const foto = p?.foto ? `<img src="${esc(p.foto)}" alt="">` : `<span>${esc((nombre || "?").trim().charAt(0).toUpperCase())}</span>`;
  return `<span class="foto-perfil ${puede ? "editable" : ""}" ${puede ? `data-foto-de="${p.id}" title="Cambiar la foto"` : ""}>${foto}</span>${esc(nombre)}`;
}

async function cambiarFotoPerfil(id) {
  const entrada = document.createElement("input");
  entrada.type = "file";
  entrada.accept = "image/*";
  entrada.addEventListener("change", async () => {
    const archivo = entrada.files[0];
    if (!archivo) return;
    try {
      const img = await createImageBitmap(archivo);
      const lado = Math.min(img.width, img.height);
      const lienzo = document.createElement("canvas");
      lienzo.width = lienzo.height = 160;
      lienzo.getContext("2d").drawImage(img, (img.width - lado) / 2, (img.height - lado) / 2, lado, lado, 0, 0, 160, 160);
      const foto = lienzo.toDataURL("image/jpeg", 0.85);
      await api(`/profesionales/${id}/foto`, { method: "PUT", body: JSON.stringify({ foto }) });
      const p = estado.profesionales.find((x) => x.id === id);
      if (p) p.foto = foto;
      pintarAgenda();
    } catch (err) { alert(`No se pudo poner la foto: ${err.message}`); }
  });
  entrada.click();
}

function pintarSemana() {
  const rejilla = $("#agenda");
  const citas = citasVisibles();
  ajustarHoras(Array.from({ length: 7 }, (_, i) => sumarDias(rango()[0], i)), citas);
  const [desde] = rango();
  const alto = (HORA_FIN - HORA_INICIO) * PX_HORA;
  rejilla.innerHTML = Array.from({ length: 7 }, (_, i) => {
    const iso = sumarDias(desde, i);
    const l = citas.filter((c) => c.fecha === iso);
    return `<div class="columna ${iso === hoyISO() ? "es-hoy" : ""}"><h3><button class="enlace" data-ir-dia="${iso}">${esc(fechaLarga(iso))}</button> <small class="nota">${l.length}</small></h3>
      <div class="columna-cuerpo" style="height:${alto}px">${reglaHoras(alto)}
        ${carriles(l).map((x) => bloqueCita(x, x.c.profesional || "")).join("")}
        ${lineaAhora(iso)}
      </div></div>`;
  }).join("");
  enlazarCitas();
}

function pintarMes() {
  const rejilla = $("#agenda");
  const citas = citasVisibles();
  const [desde, hasta] = rango();
  const mes = fechaDe(estado.dia).getMonth();
  const dias = [];
  for (let iso = desde; iso <= hasta; iso = sumarDias(iso, 1)) dias.push(iso);
  rejilla.innerHTML = DIAS_CORTOS.map((d) => `<div class="mes-cabecera">${d}</div>`).join("") + dias.map((iso) => {
    const l = citas.filter((c) => c.fecha === iso);
    const fuera = fechaDe(iso).getMonth() !== mes;
    return `<div class="mes-dia ${fuera ? "fuera" : ""} ${iso === hoyISO() ? "es-hoy" : ""}">
      <button class="enlace mes-numero" data-ir-dia="${iso}">${fechaDe(iso).getDate()}</button>
      ${l.slice(0, 10).map((c) => `<div class="mes-cita ${ANULADA.test(c.estado || "") ? "anulada" : ""}" data-cita="${c.id}"
          style="${/^#[0-9a-f]{6}$/i.test(c.color || "") ? `background:${c.color}` : ""}">${c.hora_inicio || ""} ${esc(c.clienta ? conCodigo(c) : c.titulo || "")}</div>`).join("")}
      ${l.length > 10 ? `<button class="enlace" data-ir-dia="${iso}">Ver todas (${l.length})</button>` : ""}
    </div>`;
  }).join("");
  enlazarCitas();
}

function enlazarCitas() {
  $$("#agenda [data-cita]").forEach((b) => b.addEventListener("click", () => {
    if (Date.now() - ultimoArrastre < 300) return;  // al soltar una cita arrastrada no se abre la ficha
    abrirCita(Number(b.dataset.cita));
  }));
  $$("#agenda [data-ir-dia]").forEach((b) => b.addEventListener("click", () => {
    estado.dia = b.dataset.irDia;
    ag.modo = "dia";
    localStorage.setItem("olivia-ag-modo", ag.modo);
    cargarAgenda();
  }));
}

// --- Ventana de la cita (solo ver; cambiar, anular y cobrar siguen en Koibox) ----------------

function abrirCita(id) {
  const c = ag.citas.find((x) => x.id === id);
  if (!c) return;
  if (c.bloqueo && c.origen === "olivia" && !c.koibox_id) { abrirBloqueo({ cita: c }); return; }
  ag.citaAbierta = c;
  const caja = $("#ag-cita");
  const fila = (t, v) => v ? `<div><span class="nota">${t}</span><div>${v}</div></div>` : "";
  const a = c.avisos;
  caja.innerHTML = `
    <div class="ag-cita-tarjeta tarjeta" role="dialog" aria-label="Cita">
      <header><h3>Cita</h3><button class="enlace" id="ag-cerrar-cita" aria-label="Cerrar">✕</button></header>
      <div class="ag-cita-datos">
        ${fila("Cliente", (c.clienta_movil && !ANULADA.test(c.estado || "") ? botonWhatsApp(c.clienta_movil, textoRecordatorio(c)) + " " : "") + esc(c.clienta ? conCodigo(c) : "—") + (c.clienta_movil ? ` · ${esc(c.clienta_movil)}` : "") + (c.clienta_nueva ? ' <span class="clienta-nueva">N</span> cliente nuevo' : ""))}
        ${fila("Profesional", esc(c.profesional || "Sin asignar") + (c.profesional_pedida ? ' <span class="fijada" title="La clienta la pidió expresamente: no se mueve">📌 Pedida por la clienta · no mover</span>' : ""))}
        ${fila("Servicios", c.servicios.map((s) => `<span class="chip" ${/^#[0-9a-f]{6}$/i.test(c.color || "") ? `style="background:${c.color}"` : ""}>${esc(s)}</span>`).join(" "))}
        ${fila("Cabina o equipo", esc(c.recursos.join(", ")))}
        ${fila("Fecha", `${esc(fechaLarga(c.fecha))} · ${esc(c.hora_inicio || "")} – ${esc(c.hora_fin || "")}`)}
        ${fila("Título", esc(c.titulo))}
        ${fila("Observaciones", esc(c.observaciones))}
        ${fila("Estado", esc(c.estado || ""))}
        ${fila("Importe", c.precio != null ? euros(c.precio) : "")}
        ${fila("Avisos", a ? esc([a.recursos_ocupados?.length ? "⛔ Ocupado a la vez: " + a.recursos_ocupados.join(", ") : "",
          a.consentimientos_pendientes?.length ? "✍ Sin firmar: " + a.consentimientos_pendientes.join(", ") : ""].filter(Boolean).join(" · ")) : "")}
      </div>
      ${c.origen === "olivia" ? `<p class="nota"><span class="marca-olivia">OlivIA</span> Creada en OlivIA: Koibox no la ve. ${esc(c.notas || "")}</p>`
        : `<p class="nota">Cita de Koibox: para cambiarla, anularla o cobrarla, en Koibox.</p>`}
      <footer>
        <details class="ag-acciones"><summary class="boton secundario">··· Acciones</summary>
          <div class="menu">
            ${c.clienta_id ? `<button class="enlace" id="ag-ficha">Ficha del cliente</button>` : ""}
            ${c.origen === "olivia" && !c.bloqueo ? `<button class="enlace" id="ag-fijar-prof">${c.profesional_pedida ? "Quitar la fijación de la profesional" : "📌 Fijar profesional (la pidió la clienta)"}</button>` : ""}
            ${c.origen === "olivia" && !c.bloqueo && c.clienta_id && tienePermiso("cobrar") ? `<button class="enlace" id="ag-enlace-senal">💳 Enlace de pago de la señal</button>` : ""}
            <button class="enlace" id="ag-imprimir-cita">Imprimir</button>
            <button class="enlace" id="ag-a-espera">Apuntar en lista de espera</button>
          </div>
        </details>
        <span class="nv-botones">${c.origen === "olivia" ? `<button id="ag-editar-olivia" class="secundario">Cambiar</button>${tienePermiso("cobrar") ? `<button id="ag-cobrar-olivia">Registrar venta</button>` : ""}` : ""}
        <button id="ag-cerrar-cita-2" class="secundario">Cerrar</button></span>
      </footer>
    </div>`;
  caja.hidden = false;
  const cerrar = () => { caja.hidden = true; ag.citaAbierta = null; };
  $("#ag-cerrar-cita").addEventListener("click", cerrar);
  $("#ag-cerrar-cita-2").addEventListener("click", cerrar);
  caja.onclick = (e) => { if (e.target === caja) cerrar(); };
  $("#ag-ficha")?.addEventListener("click", () => {
    cerrar();
    abrirFichaClienta(c.clienta_id);
  });
  $("#ag-fijar-prof")?.addEventListener("click", async () => {
    try {
      await api(`/citas-olivia/${c.id}`, { method: "PATCH", body: JSON.stringify({ profesional_pedida: !c.profesional_pedida }) });
      avisoAgenda(c.profesional_pedida ? "Profesional desfijada." : "Profesional fijada: la cita no se moverá.");
    } catch (err) { avisoAgenda(err.message, true); }
    cerrar();
    cargarAgenda();
  });
  $("#ag-enlace-senal")?.addEventListener("click", async () => {
    const retener = confirm("¿Guardar el hueco mientras la clienta paga? (Si no paga a tiempo, la cita se libera sola.)\n\nAceptar = guardar el hueco · Cancelar = solo crear el enlace");
    try {
      let p;
      try { p = await api("/pagos/senal-cita", { method: "POST", body: JSON.stringify({ cita_id: c.id, retener }) }); }
      catch (err) {
        const importe = Number(String(prompt(`${err.message}\n\nImporte de la señal en euros (vacío = cancelar):`) || "").replace(",", "."));
        if (!(importe > 0)) return;
        p = await api("/pagos/senal-cita", { method: "POST", body: JSON.stringify({ cita_id: c.id, retener, importe }) });
      }
      if (c.clienta_movil && confirm(`Enlace de ${euros(p.importe)} creado. ¿Mandarlo ahora por WhatsApp a ${c.clienta || "la clienta"}?`)) {
        await api(`/pagos/${p.id}/enviar-whatsapp`, { method: "POST" });
        avisoAgenda("Enlace de pago enviado por WhatsApp.");
      } else {
        try { await navigator.clipboard.writeText(p.enlace); avisoAgenda("Enlace copiado: pégalo en su chat."); } catch { prompt("Enlace de pago:", p.enlace); }
      }
    } catch (err) { avisoAgenda(err.message, true); }
    cerrar();
    cargarAgenda();
  });
  $("#ag-editar-olivia")?.addEventListener("click", () => { cerrar(); abrirNuevaCita({ cita: c }); });
  $("#ag-cobrar-olivia")?.addEventListener("click", () => { cerrar(); abrirNuevaVenta({ cita: c }); });
  $("#ag-imprimir-cita").addEventListener("click", () => {
    document.body.classList.add("imprime-cita");
    window.print();
    document.body.classList.remove("imprime-cita");
  });
  $("#ag-a-espera").addEventListener("click", () => {
    cerrar();
    abrirPestanaAgenda("espera", { clienta_id: c.clienta_id, nombre: c.clienta || "", telefono: c.clienta_movil || "",
      servicios: c.servicios.join(", "), profesional_id: c.profesional_id });
  });
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#ag-cita").hidden) $("#ag-cerrar-cita")?.click(); });

// --- Pestañas: Clientes en el centro, Lista de espera, Alarmas, Notas -----------------------

function abrirPestanaAgenda(p, relleno = null) {
  ag.pestana = p;
  $$("[data-ag-pestana]").forEach((b) => b.classList.toggle("activa", b.dataset.agPestana === p));
  // Desplegable junto a Exportar: enseña la sección abierta y se cierra al elegir
  const elegido = $(`[data-ag-pestana="${p}"]`);
  if (elegido) $("#ag-seccion-actual").textContent = elegido.textContent.trim();
  $("#ag-secciones").open = false;
  for (const id of ["#ag-buscador", "#ag-contadores"]) $(id).hidden = p !== "agenda";
  if (p !== "agenda") $("#ag-ingresos").hidden = true;
  $$(".ag-panel").forEach((x) => { x.hidden = x.id !== `ag-panel-${p}`; });
  if (p === "agenda") return cargarAgenda();
  if (p === "centro") return cargarCentro();
  if (p === "espera") return cargarEspera(relleno);
  if (p === "alarmas") return cargarAlarmas();
  if (p === "notas") return cargarNotas();
}

async function cargarCentro() {
  const caja = $("#ag-panel-centro");
  caja.innerHTML = `<p class="nota">Clientes con la cita de hoy en curso ahora mismo (hasta que fichemos la llegada en OlivIA).</p><div class="tabla-caja">Cargando…</div>`;
  try {
    const l = await api("/agenda/en-el-centro");
    $(".tabla-caja", caja).innerHTML = l.length ? `<table class="tabla"><thead><tr><th>Cliente</th><th>Cita</th><th>Tiempo en el centro</th><th>Profesional</th><th>Servicios</th><th>Cabina o equipo</th></tr></thead><tbody>
      ${l.map((c) => `<tr data-cita-centro="${c.clienta_id ?? ""}"><td>${esc(c.clienta || c.titulo || "")}</td><td>${esc(c.hora_inicio)} – ${esc(c.hora_fin || "")}</td>
        <td>${c.minutos_en_centro} min</td><td>${esc(c.profesional || "")}</td><td>${esc(c.servicios.join(", "))}</td><td>${esc(c.recursos.join(", "))}</td></tr>`).join("")}
      </tbody></table>` : `<p class="vacio">No hay datos: ahora mismo no hay ninguna cita en curso.</p>`;
    $$("[data-cita-centro]", caja).forEach((f) => f.addEventListener("click", () => {
      if (!f.dataset.citaCentro) return;
      abrirFichaClienta(Number(f.dataset.citaCentro));
    }));
  } catch (err) { $(".tabla-caja", caja).innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function opcionesProfesionales(sel) {
  return `<option value="">Cualquiera</option>` + estado.profesionales.filter((p) => p.activa)
    .map((p) => `<option value="${p.id}" ${String(p.id) === String(sel ?? "") ? "selected" : ""}>${esc(p.nombre)}</option>`).join("");
}

async function cargarEspera(relleno = null) {
  const caja = $("#ag-panel-espera");
  const r = relleno || {};
  caja.innerHTML = `
    <form class="tarjeta form-modulo ag-form" id="form-espera">
      <h3>Añadir cliente a la lista de espera</h3>
      <input type="hidden" name="clienta_id" value="${esc(r.clienta_id ?? "")}">
      <label>Cliente <input name="nombre" maxlength="200" value="${esc(r.nombre || "")}" required></label>
      <label>Teléfono <input name="telefono" maxlength="30" value="${esc(r.telefono || "")}"></label>
      <label>Servicios <input name="servicios" maxlength="300" value="${esc(r.servicios || "")}"></label>
      <label>Profesional <select name="profesional_id">${opcionesProfesionales(r.profesional_id)}</select></label>
      <label>Día <input name="fecha" type="date"></label>
      <label>Franja <select name="franja"><option value="">Cualquiera</option><option value="mañana">Mañana</option><option value="mediodía">Mediodía</option><option value="tarde">Tarde</option></select></label>
      <label>Duración (min) <input name="duracion_min" type="number" min="0" max="600"></label>
      <label class="ancho">Notas <input name="notas" maxlength="2000"></label>
      <button type="submit">Añadir</button> <span class="error" role="alert"></span>
    </form>
    <label class="casilla nota"><input type="checkbox" id="espera-todas"> Ver también las ya atendidas</label>
    <div class="tabla-caja">Cargando…</div>`;
  $("#form-espera").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const cuerpo = Object.fromEntries([...f.entries()].filter(([, v]) => v !== ""));
    for (const k of ["clienta_id", "profesional_id", "duracion_min"]) if (cuerpo[k]) cuerpo[k] = Number(cuerpo[k]);
    try {
      await api("/agenda/espera", { method: "POST", body: JSON.stringify(cuerpo) });
      cargarEspera();
    } catch (err) { $(".error", e.target).textContent = err.message; }
  });
  $("#espera-todas").addEventListener("change", pintarListaEspera);
  pintarListaEspera();
}

async function pintarListaEspera() {
  const caja = $("#ag-panel-espera .tabla-caja");
  try {
    const l = await api(`/agenda/espera${$("#espera-todas").checked ? "?todas=true" : ""}`);
    caja.innerHTML = l.length ? `<table class="tabla"><thead><tr><th>Día</th><th>Franja</th><th>Profesional</th><th>Servicios</th><th>Duración</th><th>Cliente</th><th>Contacto</th><th>Notas</th><th></th></tr></thead><tbody>
      ${l.map((e) => `<tr class="${e.atendida ? "atendida" : ""}"><td>${e.fecha ? esc(fechaLarga(e.fecha)) : "Cualquiera"}</td><td>${esc(e.franja || "Cualquiera")}</td>
        <td>${esc(e.profesional || "Cualquiera")}</td><td>${esc(e.servicios)}</td><td>${e.duracion_min ? e.duracion_min + " min" : ""}</td>
        <td>${esc(e.nombre)}</td><td>${esc(e.telefono)}</td><td>${esc(e.notas)}<br><small class="nota">${esc(e.creada_por)}</small></td>
        <td class="acciones-fila">${e.atendida ? "" : `<button class="secundario" data-espera-ok="${e.id}">Atendida</button>`}
          <button class="enlace" data-espera-quitar="${e.id}">Quitar</button></td></tr>`).join("")}
      </tbody></table>` : `<p class="vacio">No hay nadie en la lista de espera.</p>`;
    $$("[data-espera-ok]", caja).forEach((b) => b.addEventListener("click", async () => {
      await api(`/agenda/espera/${b.dataset.esperaOk}`, { method: "PATCH", body: JSON.stringify({ atendida: true }) });
      pintarListaEspera();
    }));
    $$("[data-espera-quitar]", caja).forEach((b) => b.addEventListener("click", async () => {
      await api(`/agenda/espera/${b.dataset.esperaQuitar}`, { method: "DELETE" });
      pintarListaEspera();
    }));
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

const REPETIR = { no: "No", dia: "Cada día", semana: "Cada semana", mes: "Cada mes" };

async function cargarAlarmas() {
  const caja = $("#ag-panel-alarmas");
  caja.innerHTML = `
    <form class="tarjeta form-modulo ag-form" id="form-alarma">
      <h3>Crear alarma</h3>
      <label>Título <input name="titulo" maxlength="200" required></label>
      <label>Día <input name="fecha" type="date" value="${esc(estado.dia)}" required></label>
      <label>Hora <input name="hora" type="time"></label>
      <label>Repetir <select name="repetir">${Object.entries(REPETIR).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
      <label>Para <input name="para" maxlength="300" placeholder="Todo el equipo" list="ag-nombres"></label>
      <label class="ancho">Detalle <input name="detalle" maxlength="2000"></label>
      <datalist id="ag-nombres">${estado.profesionales.filter((p) => p.activa).map((p) => `<option value="${esc(p.nombre)}">`).join("")}</datalist>
      <button type="submit">Crear alarma</button> <span class="error" role="alert"></span>
    </form>
    <div class="tabla-caja">Cargando…</div>`;
  $("#form-alarma").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cuerpo = Object.fromEntries([...new FormData(e.target).entries()].filter(([, v]) => v !== ""));
    try {
      await api("/agenda/alarmas", { method: "POST", body: JSON.stringify(cuerpo) });
      cargarAlarmas();
      pintarAlarmasDeHoy();
    } catch (err) { $(".error", e.target).textContent = err.message; }
  });
  const tabla = $(".tabla-caja", caja);
  try {
    const l = await api("/agenda/alarmas");
    tabla.innerHTML = l.length ? `<table class="tabla"><thead><tr><th>Título</th><th>Detalle</th><th>Para</th><th>Creada por</th><th>Fecha</th><th>Repetir</th><th>Confirmada</th><th></th></tr></thead><tbody>
      ${l.map((a) => `<tr><td>${esc(a.titulo)}</td><td>${esc(a.detalle)}</td><td>${esc(a.para || "Todo el equipo")}</td><td>${esc(a.creada_por)}</td>
        <td>${esc(fechaLarga(a.fecha))}${a.hora ? " · " + esc(a.hora) : ""}</td><td>${REPETIR[a.repetir] || ""}</td><td>${a.confirmada ? "Sí" : "No"}</td>
        <td class="acciones-fila"><button class="secundario" data-alarma-ok="${a.id}" data-valor="${a.confirmada ? "0" : "1"}">${a.confirmada ? "Reabrir" : "Confirmar"}</button>
          <button class="enlace" data-alarma-borrar="${a.id}">Borrar</button></td></tr>`).join("")}
      </tbody></table>` : `<p class="vacio">No hay alarmas.</p>`;
    $$("[data-alarma-ok]", tabla).forEach((b) => b.addEventListener("click", async () => {
      await api(`/agenda/alarmas/${b.dataset.alarmaOk}`, { method: "PATCH", body: JSON.stringify({ confirmada: b.dataset.valor === "1" }) });
      cargarAlarmas();
      pintarAlarmasDeHoy();
    }));
    $$("[data-alarma-borrar]", tabla).forEach((b) => b.addEventListener("click", async () => {
      await api(`/agenda/alarmas/${b.dataset.alarmaBorrar}`, { method: "DELETE" });
      cargarAlarmas();
      pintarAlarmasDeHoy();
    }));
  } catch (err) { tabla.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

// Las alarmas de hoy salen encima de la agenda hasta que alguien las confirma
async function pintarAlarmasDeHoy() {
  const caja = $("#ag-avisos");
  let l = [];
  try { l = await api(`/agenda/alarmas?dia=${hoyISO()}`); } catch { /* sin alarmas */ }
  const n = $("#ag-n-alarmas");
  n.hidden = !l.length;
  n.textContent = l.length;
  l = l.filter((a) => !avisosCerrados.has(`alarma:${a.id}`));
  caja.innerHTML = l.map((a) => `<div class="ag-alarma">${botonX(`alarma:${a.id}`)}⏰ <b>${a.hora ? esc(a.hora) + " · " : ""}${esc(a.titulo)}</b>
    ${a.detalle ? ` · ${esc(a.detalle)}` : ""} <small class="nota">${esc(a.para || "Todo el equipo")}</small>
    ${a.repetir === "no" ? `<button class="enlace" data-alarma-hecha="${a.id}">Hecho</button>` : ""}</div>`).join("");
  enlazarX(caja, pintarAlarmasDeHoy);
  $$("[data-alarma-hecha]", caja).forEach((b) => b.addEventListener("click", async () => {
    await api(`/agenda/alarmas/${b.dataset.alarmaHecha}`, { method: "PATCH", body: JSON.stringify({ confirmada: true }) });
    pintarAlarmasDeHoy();
  }));
}

async function cargarNotas() {
  const caja = $("#ag-panel-notas");
  caja.innerHTML = `
    <form class="tarjeta form-modulo ag-form" id="form-nota">
      <h3>Crear una nota</h3>
      <input type="hidden" name="id">
      <label>Título <input name="titulo" maxlength="200" required></label>
      <label class="ancho">Observaciones <textarea name="observaciones" maxlength="5000" rows="3"></textarea></label>
      <button type="submit">Guardar nota</button> <span class="error" role="alert"></span>
    </form>
    <div class="tabla-caja">Cargando…</div>`;
  const form = $("#form-nota");
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(form);
    const id = f.get("id");
    try {
      await api(id ? `/agenda/notas/${id}` : "/agenda/notas", { method: id ? "PATCH" : "POST",
        body: JSON.stringify({ titulo: f.get("titulo"), observaciones: f.get("observaciones") }) });
      cargarNotas();
    } catch (err) { $(".error", form).textContent = err.message; }
  });
  const tabla = $(".tabla-caja", caja);
  try {
    const l = await api("/agenda/notas");
    tabla.innerHTML = l.length ? `<table class="tabla"><thead><tr><th>Título</th><th>Observaciones</th><th>Propietaria</th><th>Fecha de creación</th><th></th></tr></thead><tbody>
      ${l.map((x) => `<tr><td>${esc(x.titulo)}</td><td class="pre">${esc(x.observaciones)}</td><td>${esc(x.propietaria)}</td>
        <td>${new Date(x.creada_en).toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" })}</td>
        <td class="acciones-fila"><button class="secundario" data-nota-editar="${x.id}">Editar</button> <button class="enlace" data-nota-borrar="${x.id}">Borrar</button></td></tr>`).join("")}
      </tbody></table>` : `<p class="vacio">No hay notas.</p>`;
    $$("[data-nota-editar]", tabla).forEach((b) => b.addEventListener("click", () => {
      const x = l.find((y) => String(y.id) === b.dataset.notaEditar);
      form.id.value = x.id;
      form.titulo.value = x.titulo;
      form.observaciones.value = x.observaciones;
      form.querySelector("h3").textContent = "Editar nota";
      form.titulo.focus();
    }));
    $$("[data-nota-borrar]", tabla).forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/agenda/notas/${b.dataset.notaBorrar}`, { method: "DELETE" }); cargarNotas(); } catch (err) { alert(err.message); }
    }));
  } catch (err) { tabla.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

// La línea de la hora actual se mueve sola
setInterval(() => {
  if (!$("#vista-agenda").hidden && ag.pestana === "agenda" && ag.modo !== "mes" && !document.hidden) pintarAgenda();
}, 60000);

// Solo un desplegable de filtros abierto a la vez; se cierra al pulsar fuera
document.addEventListener("click", (e) => {
  for (const d of $$("#ag-filtros details[open]")) if (!d.contains(e.target)) d.open = false;
});
