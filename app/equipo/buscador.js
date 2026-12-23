// Preguntar a OlivIA: ella (la mascota) espera medio escondida en el borde de la pantalla; al tocarla (o Ctrl+K o «/») se abre el cuadro.
// Mientras se escribe enseña clientes y servicios al momento (sin IA, gratis); con Intro pregunta a la IA,
// que contesta con datos de OlivIA y botones para ir a la pantalla (ficha, día de agenda…).
// Usa las utilidades de app.js (api, esc, euros, $, $$, estado, irA) y abrirFichaClienta de clientas.js.
"use strict";

const bus = { historial: [], pidiendo: false, espera: null, ultimo: "" };
const ABRIR = /^\s*(abre|abrir|abreme|ábreme|ve a|vete a|ir a|ll[eé]vame|lleva|ens[eé][ñn]ame|mu[eé]strame|muestra|pon)\b/i;

(function montarBuscador() {
  const caja = document.createElement("div");
  caja.className = "bus";
  caja.id = "bus";
  caja.innerHTML = `
    <button type="button" id="bus-lupa" class="bus-lupa" title="Preguntar a OlivIA (Ctrl K)" aria-label="Preguntar a OlivIA"></button>
    <input type="search" id="bus-texto" placeholder="✨ Pregunta o busca… (Ctrl K)" autocomplete="off"
      aria-label="Buscador con IA" enterkeyhint="search">
    <div id="bus-panel" class="bus-panel" hidden role="dialog" aria-label="Resultados del buscador"></div>
    <div id="bus-acc" class="bus-acc"><button type="button" id="bus-pregunta" class="bus-pregunta" title="Preguntar a OlivIA (Ctrl K)">✨ Preguntar</button></div>`;
  document.body.appendChild(caja);
  $("#bus-pregunta", caja).addEventListener("click", (e) => { e.stopPropagation(); caja.classList.remove("menu"); abrirBuscador(); });
  if (window.OliviaMascota) {
    OliviaMascota.crear({ host: $("#bus-lupa", caja), modo: "app", ancla: caja, claseJuego: "jugando",
      ocupada: () => caja.classList.contains("abierto") });
  }
})();

// Guía de uso: botón que sale junto a «Preguntar», encima de la mascota, al pulsarla; abre guia.html en una ventana dentro de la app
(function montarGuia() {
  const b = document.createElement("button");
  b.type = "button"; b.id = "guia-boton"; b.className = "guia-boton"; b.textContent = "📖 Guía"; b.title = "Guía de uso de OlivIA";
  ($("#bus-acc") || document.body).appendChild(b);
  const v = document.createElement("div");
  v.id = "guia-ventana"; v.className = "guia-ventana"; v.hidden = true;
  v.innerHTML = `<div class="guia-cabecera"><strong>Guía de OlivIA</strong><span><a href="guia.html" target="_blank" rel="noopener">Abrir aparte</a>
    <button type="button" class="secundario" id="guia-cerrar">Cerrar</button></span></div><iframe title="Guía de OlivIA"></iframe>`;
  document.body.appendChild(v);
  const cerrar = () => { v.hidden = true; };
  b.addEventListener("click", (e) => { e.stopPropagation(); $("#bus").classList.remove("menu"); const f = $("iframe", v); if (!f.src) f.src = "guia.html"; v.hidden = !v.hidden; });
  $("#guia-cerrar", v).addEventListener("click", cerrar);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !v.hidden) cerrar(); });
})();

const busTexto = $("#bus-texto");
const busPanel = $("#bus-panel");

function abrirPanel() { busPanel.hidden = false; }
function cerrarPanel() { busPanel.hidden = true; $("#bus").classList.remove("abierto", "menu"); }

// La lupa abre el buscador con el cursor ya dentro; si había conversación, se ve otra vez
function abrirBuscador() {
  $("#bus").classList.add("abierto");
  busTexto.focus();
  busTexto.select();
}
$("#bus-lupa").addEventListener("click", (e) => {
  e.stopPropagation();
  const c = $("#bus").classList; // al pulsarla salen «Preguntar» y «Guía»; el buscador se abre desde ahí (o con Ctrl K y «/»)
  if (c.contains("abierto")) cerrarPanel(); else c.toggle("menu");
});

// Texto de la IA: escapado, con **negrita** y saltos de línea
function textoIA(t) {
  return esc(t).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>");
}

function pintarConversacion(extra = "") {
  const turnos = bus.historial.map((t) => t.rol === "usuario"
    ? `<p class="bus-yo">${esc(t.texto)}</p>`
    : `<div class="bus-ia"><p>${textoIA(t.texto)}</p>${botonesAcciones(t.acciones || [])}</div>`).join("");
  busPanel.innerHTML = `<div class="bus-conversacion">${turnos}${extra}</div>
    <div class="bus-pie"><span class="nota">Pregunta otra cosa arriba · Esc para cerrar</span>
    <button type="button" class="enlace" data-bus="nueva">Empezar de nuevo</button></div>`;
  const c = $(".bus-conversacion", busPanel);
  c.scrollTop = c.scrollHeight;
  abrirPanel();
}

function botonesAcciones(acciones) {
  if (!acciones.length) return "";
  return `<div class="bus-acciones">${acciones.map((a) =>
    `<button type="button" class="secundario" data-accion='${esc(JSON.stringify(a))}'>${esc(a.etiqueta)} ›</button>`).join("")}</div>`;
}

function hacerAccion(a) {
  if (a.cliente_id) {
    abrirFichaClienta(a.cliente_id);
  } else if (a.pantalla === "agenda" && a.dia) {
    estado.dia = a.dia;
    if (typeof ag !== "undefined") { ag.modo = "dia"; localStorage.setItem("olivia-ag-modo", "dia"); }
    if (estado.vista === "agenda") cargarAgenda(); else irA("agenda");
  } else if (CARGAR_VISTA[a.pantalla] || $(`#vista-${a.pantalla}`)) {
    irA(a.pantalla);
  }
  cerrarPanel();
}

// --- Mientras se escribe: clientes y servicios al momento (sin IA) ---

async function sugerir(texto) {
  if (bus.pidiendo) return;
  if (texto.length < 2) {
    if (bus.historial.length) pintarConversacion(); else cerrarPanel();
    return;
  }
  let r = { clientes: [], servicios: [] };
  try { r = await api(`/buscador/rapido?texto=${encodeURIComponent(texto)}`); } catch { /* sin sugerencias */ }
  if (busTexto.value.trim() !== texto || bus.pidiendo) return;
  const clientes = r.clientes.map((c) => `<li><button type="button" data-cliente="${c.cliente_id}">
      <strong>${esc(c.nombre)}</strong>${c.nuevo ? ' <span class="bus-n">N</span>' : ""}
      <span class="nota">${esc(c.movil)}${c.ultima_visita ? ` · última ${esc(fechaLarga(String(c.ultima_visita).slice(0, 10)))}` : ""}</span>
    </button></li>`).join("");
  const servicios = r.servicios.map((s) => `<li class="bus-servicio"><span>${esc(s.nombre)}</span>
      <span class="nota">${euros(s.precio)}${s.duracion_min ? ` · ${s.duracion_min} min` : ""}</span></li>`).join("");
  busPanel.innerHTML = `
    <button type="button" class="bus-preguntar" data-bus="preguntar">✨ Preguntar a OlivIA: «${esc(texto)}» <kbd>Intro</kbd></button>
    ${clientes ? `<h4>Clientes</h4><ul class="bus-lista">${clientes}</ul>` : ""}
    ${servicios ? `<h4>Servicios</h4><ul class="bus-lista">${servicios}</ul>` : ""}`;
  abrirPanel();
}

// --- Con Intro: pregunta a la IA ---

async function preguntar() {
  const texto = busTexto.value.trim();
  if (texto.length < 2 || bus.pidiendo) return;
  bus.pidiendo = true;
  const historial = bus.historial.slice(-6).map(({ rol, texto: t }) => ({ rol, texto: t.slice(0, 2000) }));
  bus.historial.push({ rol: "usuario", texto });
  busTexto.value = "";
  pintarConversacion(`<p class="bus-pensando">Buscando…</p>`);
  try {
    const r = await api("/buscador", { method: "POST", body: JSON.stringify({ texto, vista: estado.vista, historial }) });
    bus.historial.push({ rol: "olivia", texto: r.texto, acciones: r.acciones });
    pintarConversacion();
    if (ABRIR.test(texto) && r.acciones.length === 1) hacerAccion(r.acciones[0]);
  } catch (err) {
    bus.historial.pop();
    pintarConversacion(`<p class="error">${esc(err.message)}</p>`);
  } finally {
    bus.pidiendo = false;
  }
}

busTexto.addEventListener("input", () => {
  clearTimeout(bus.espera);
  const texto = busTexto.value.trim();
  bus.espera = setTimeout(() => sugerir(texto), 220);
});
busTexto.addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); clearTimeout(bus.espera); preguntar(); }
  if (e.key === "Escape") { cerrarPanel(); busTexto.blur(); $("#bus-lupa").focus(); }
});
busTexto.addEventListener("focus", () => {
  if (busTexto.value.trim().length >= 2) sugerir(busTexto.value.trim());
  else if (bus.historial.length) pintarConversacion();
});

busPanel.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.cliente) { abrirFichaClienta(Number(b.dataset.cliente)); cerrarPanel(); busTexto.value = ""; return; }
  if (b.dataset.accion) { hacerAccion(JSON.parse(b.dataset.accion)); return; }
  if (b.dataset.bus === "preguntar") { preguntar(); return; }
  if (b.dataset.bus === "nueva") { bus.historial = []; cerrarPanel(); busTexto.value = ""; busTexto.focus(); }
});

document.addEventListener("click", (e) => {
  if ($("#bus").classList.contains("abierto") && !e.target.closest("#bus")) cerrarPanel();
  if (!e.target.closest("#bus")) $("#bus").classList.remove("menu");
});
document.addEventListener("keydown", (e) => {
  if ($("#app").hidden) return;
  const escribiendo = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
  if (((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") || (e.key === "/" && !escribiendo)) {
    e.preventDefault();
    abrirBuscador();
  }
});
