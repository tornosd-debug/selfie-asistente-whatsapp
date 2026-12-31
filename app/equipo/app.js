// OlivIA, la app del equipo de Selfie Beauty: bandeja unificada, agenda del día, fichas y cuentas.
// Sin dependencias: habla con /api/v1 con el pase guardado en este dispositivo.
"use strict";

const API = "/api/v1";
const $ = (sel, raiz = document) => raiz.querySelector(sel);
const $$ = (sel, raiz = document) => [...raiz.querySelectorAll(sel)];
// Qué puede hacer cada perfil lo decide el servidor (permisos.py); aquí solo se oculta lo que rechazaría
const tienePermiso = (area) => estado.yo?.rol === "admin" || (estado.yo?.permisos || []).includes(area);
const PERFIL_NOMBRE = { admin: "Propietaria", encargada: "Encargada", recepcion: "Recepción", empleada: "Empleada", fiscal: "Fiscal (gestoría)", marketing: "Marketing" };

const estado = {
  yo: null, vista: "bandeja", conversacion: null, conversaciones: [], profesionales: [],
  dia: hoyISO(), temporizador: null, agrupar: localStorage.getItem("olivia-agrupar") || "profesional",
  recursos: null,
};

// --- Utilidades ------------------------------------------------------------

function hoyISO() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
// Llamada atendida por la IA de voz: «· Audio: <enlace>» se muestra como reproductor, no como enlace
function textoMensaje(texto) {
  // Duración de las llamadas de OlivIA: «(84 s)» → «(1 min 24 s)» (también en las ya guardadas)
  texto = (texto || "").replace(/^(Llamada atendida por OlivIA \()(\d+) s\)/, (_, a, n) => (+n >= 60 ? `${a}${Math.floor(n / 60)} min ${n % 60} s)` : `${a}${n} s)`));
  const r = / · Audio: (https:\/\/\S+)/.exec(texto || "");
  if (!r) return `<span class="texto">${esc(texto)}</span>`;
  return `<span class="texto">${esc(texto.replace(r[0], ""))}</span><audio class="audio-llamada" controls preload="none" src="${esc(r[1])}"></audio>`;
}

function esc(texto) {
  return String(texto ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// Ticks de entrega como en WhatsApp: ✓ enviado, ✓✓ entregado, ✓✓ azul leído, ⚠ fallido
function ticks(m) {
  if (m.sentido !== "saliente" || !m.estado) return "";
  const t = { enviado: ["✓", "Enviado"], entregado: ["✓✓", "Entregado"], leido: ["✓✓", "Leído"], fallido: ["⚠", "No se pudo entregar"] }[m.estado];
  return t ? ` <span class="tick ${m.estado}" title="${t[1]}" aria-label="${t[1]}">${t[0]}</span>` : "";
}

function hora(iso) {
  const d = new Date(iso);
  const hoy = new Date();
  if (d.toDateString() === hoy.toDateString()) return d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleDateString("es-ES", { day: "numeric", month: "short" });
}
function fechaLarga(iso) {
  return new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "short" });
}
function euros(n) {
  return n == null ? "" : n.toLocaleString("es-ES", { style: "currency", currency: "EUR" });
}
const NOMBRE_CANAL = { whatsapp: "WhatsApp", instagram: "Instagram", web: "Web", telefono: "Teléfono" };

class ErrorApi extends Error {
  constructor(status, mensaje) { super(mensaje); this.status = status; }
}

async function api(ruta, opciones = {}) {
  const pase = localStorage.getItem("pase");
  const r = await fetch(API + ruta, {
    ...opciones,
    headers: { "Content-Type": "application/json", ...(pase ? { Authorization: `Bearer ${pase}` } : {}), ...(opciones.headers || {}) },
  });
  if (r.status === 401 && ruta !== "/acceso") { salir(); throw new ErrorApi(401, "Sesión caducada"); }
  const datos = r.headers.get("content-type")?.includes("json") ? await r.json() : null;
  if (!r.ok) {
    const d = datos?.detail;
    const error = new ErrorApi(r.status, d ? (typeof d === "string" ? d : d.mensaje || "Datos no válidos") : `Error ${r.status}`);
    error.datos = d;
    throw error;
  }
  return datos;
}

// --- Entrar y salir ---------------------------------------------------------

async function arrancar() {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  if (!localStorage.getItem("pase")) return mostrarAcceso();
  try {
    estado.yo = await api("/yo");
  } catch {
    return mostrarAcceso();
  }
  mostrarApp();
}

function mostrarAcceso(mensaje = "") {
  $("#app").hidden = true;
  $("#pantalla-acceso").hidden = false;
  $("#error-acceso").textContent = mensaje;
}

function salir() {
  localStorage.removeItem("pase");
  localStorage.removeItem("pase_usuario");
  desbloquear();
  clearInterval(estado.temporizador);
  Object.assign(estado, { yo: null, vista: "bandeja", conversacion: null, conversaciones: [] });
  mostrarAcceso();
}

$("#form-acceso").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    const r = await api("/acceso", { method: "POST", body: JSON.stringify({ usuario: f.get("usuario"), clave: f.get("clave") }) });
    localStorage.setItem("pase", r.pase);
    localStorage.setItem("pase_usuario", f.get("usuario"));
    e.target.reset();
    arrancar();
  } catch (err) {
    $("#error-acceso").textContent = err.message;
  }
});

// Primera clave o clave olvidada: código por SMS al móvil de la cuenta y la persona pone su propia clave.
const usuarioClave = () => ($("#form-acceso").elements.usuario.value || "").trim().toLowerCase();
$("#pedir-codigo-clave").addEventListener("click", async () => {
  const aviso = $("#aviso-clave");
  if (!usuarioClave()) { aviso.textContent = "Escribe primero tu usuario en el cuadro de arriba."; return; }
  const b = $("#pedir-codigo-clave");
  b.disabled = true; aviso.textContent = "Enviando…";
  try {
    await api("/acceso/codigo", { method: "POST", body: JSON.stringify({ usuario: usuarioClave() }) });
    $("#bloque-codigo-clave").hidden = false;
    aviso.textContent = "Si ese usuario tiene un móvil registrado, te llega ahora un SMS con el código (vale 10 minutos). Si no llega en un minuto, avisa a administración.";
    setTimeout(() => { b.disabled = false; b.textContent = "Enviar otro código"; }, 45000);
  } catch (err) { aviso.textContent = err.message; b.disabled = false; }
});
$("#guardar-clave").addEventListener("click", async () => {
  const aviso = $("#aviso-clave");
  try {
    const r = await api("/acceso/clave", { method: "POST", body: JSON.stringify({
      usuario: usuarioClave(), codigo: $("#codigo-clave").value.trim(), clave: $("#nueva-clave").value }) });
    localStorage.setItem("pase", r.pase);
    localStorage.setItem("pase_usuario", usuarioClave());
    $("#form-acceso").reset();
    $("#codigo-clave").value = ""; $("#nueva-clave").value = ""; aviso.textContent = "";
    arrancar();
  } catch (err) { aviso.textContent = err.message; }
});

$("#entrar-admin").addEventListener("click", async () => {
  const token = $("#token-admin").value.trim();
  if (!token) return;
  localStorage.setItem("pase", token);
  localStorage.removeItem("pase_usuario");
  $("#token-admin").value = "";
  try {
    estado.yo = await api("/yo");
    estado.vista = "equipo";
    await mostrarApp();
  } catch {
    localStorage.removeItem("pase");
    mostrarAcceso("Esa clave de administración no es correcta.");
  }
});

$("#salir").addEventListener("click", salir);

// --- Bloqueo por inactividad (2 min) ---------------------------------------
// Tapa la app con una pantalla de bloqueo; se desbloquea volviendo a escribir la clave.
const MINUTOS_BLOQUEO = 2;
// La propietaria (perfil admin) no se bloquea nunca por inactividad (decisión de david, 28-dic-2026)
const sinBloqueo = () => estado.yo?.rol === "admin";
let ultimaActividad = Date.now();

function bloquear() {
  // Por inactividad se cierra la sesión y se vuelve a la pantalla de acceso, donde cada persona mete su usuario y su clave.
  if (!estado.yo) return;
  salir();
}

function desbloquear() { ultimaActividad = Date.now(); }

for (const ev of ["pointerdown", "keydown", "scroll", "touchstart", "wheel"]) {
  document.addEventListener(ev, () => { ultimaActividad = Date.now(); }, { passive: true, capture: true });
}
setInterval(() => {
  if (estado.yo && !sinBloqueo() && Date.now() - ultimaActividad >= MINUTOS_BLOQUEO * 60000) bloquear();
}, 5000);
// Al volver a la pestaña tras estar en segundo plano (móvil), se comprueba enseguida
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && estado.yo && !sinBloqueo() && Date.now() - ultimaActividad >= MINUTOS_BLOQUEO * 60000) bloquear();
});

async function mostrarApp() {
  $("#pantalla-acceso").hidden = true;
  $("#app").hidden = false;
  $("#quien").textContent = estado.yo.nombre;
  aplicarPermisos();
  await cargarProfesionales();
  if (!vistaPermitida(estado.vista)) estado.vista = primeraVista();
  cambiarVista(estado.vista);
  clearInterval(estado.temporizador);
  estado.temporizador = setInterval(refrescar, 15000);
}

// Apartados del menú → permiso que piden ("@admin" = solo propietaria). Los que no salen son de todo el equipo.
const VISTA_PERMISO = { bandeja: "bandeja", caja: "caja_ver", marketing: "marketing", cifras: "cifras", buzon: "documentos_ver",
  facturas: "documentos_ver", banco: "banco_ver", equipo: "@admin", importacion: "@admin", consentimientos: "@admin", gestoria: "@admin", sincro: "@admin", claves: "@admin", pruebas: "@admin", control: "@admin", asistencia: "@admin", cuentas: "@admin", llamadas: "@admin", tareas: "@admin", tickets: "tickets_ver", agenda: "operativa", clientas: "operativa",
  catalogo: "operativa", bonos: "operativa", horarios: "operativa", personal: "operativa" };

function vistaPermitida(vista) {
  const p = VISTA_PERMISO[vista];
  if (!p) return true;
  return p === "@admin" ? estado.yo?.rol === "admin" : tienePermiso(p);
}

function primeraVista() {
  return ["bandeja", "agenda", "clientas", "caja", "cifras", "buzon", "marketing"].find(vistaPermitida) || "agenda";
}

function aplicarPermisos() {
  // «Configuración»: la propietaria entra a todo; la encargada solo a catálogo, horarios y bonos
  const config = estado.yo.rol === "admin" || tienePermiso("catalogo_editar") || tienePermiso("horarios_editar");
  $("#nav-equipo").hidden = !config;
  // «Vinculados» en la ficha de la clienta: solo quien puede unir fichas (el servidor rechaza al resto)
  const vinc = $("#cl-pestanas [data-pestana=vinculos]");
  if (vinc) vinc.hidden = !tienePermiso("duplicados");
  // Lo que escribe y el perfil no puede (p. ej. la gestoría solo lee): los botones se ocultan, el servidor ya lo rechaza
  for (const [area, clase] of [["documentos", "sin-documentos"], ["caja", "sin-caja"], ["cobrar", "sin-cobrar"]]) {
    document.body.classList.toggle(clase, !tienePermiso(area));
  }
  $$("[data-solo-admin]").forEach((b) => { b.hidden = !vistaPermitida(b.dataset.vista); });
  $$(".barra nav button[data-vista], [data-config]").forEach((b) => {
    const v = b.dataset.vista || b.dataset.config;
    b.toggleAttribute("data-bloqueado", !vistaPermitida(v));
  });
}

function refrescar() {
  if (document.hidden) return;
  if (!tienePermiso("bandeja")) return;
  if (estado.vista === "bandeja" || vistaDerecha() === "bandeja") cargarBandeja(true);
  else actualizarContador();
}

// --- Navegación -------------------------------------------------------------

// Lo que carga cada apartado al abrirlo (modulos.js añade los suyos)
const CARGAR_VISTA = {
  bandeja: () => cargarBandeja(),
  agenda: () => cargarAgenda(),
  equipo: () => cargarEquipo(),
  importacion: () => cargarEquipo(),
  consentimientos: () => cargarConsentimientosAdmin(),
  cuentas: () => cargarEquipo(),
};

$$(".barra nav button").forEach((b) => b.addEventListener("click", () => irA(b.dataset.vista)));

// Pulsar en el menú el apartado que está a la derecha los intercambia de lado
function irA(vista) {
  if (vista === "equipo" && !vistaPermitida("equipo")) vista = "catalogo";  // Configuración sin lo del propietario
  if (vista === vistaDerecha()) estado.vista2 = estado.vista;
  cambiarVista(vista);
}

// --- Pantalla partida: en pantallas anchas, otro apartado a la derecha (p. ej. bandeja + agenda) ---

const ANCHO_PARTIR = 1500;
estado.vista2 = localStorage.getItem("olivia-vista2") || "";

function vistaDerecha() {
  const v = estado.vista2;
  const boton = $(`.barra nav button[data-vista="${v}"]`);
  return v && v !== estado.vista && window.innerWidth >= ANCHO_PARTIR && boton && !boton.hidden && $(`#vista-${v}`) ? v : "";
}

function opcionesPartir() {
  const sel = $("#vista2");
  sel.innerHTML = `<option value="">— nada —</option>` + $$(".barra nav button").filter((b) => !b.hidden)
    .map((b) => `<option value="${b.dataset.vista}">${esc(b.firstChild.textContent.trim())}</option>`).join("");
  sel.value = estado.vista2;
}

$("#vista2").addEventListener("focus", opcionesPartir);
$("#vista2").addEventListener("change", (e) => {
  estado.vista2 = e.target.value === estado.vista ? "" : e.target.value;
  localStorage.setItem("olivia-vista2", estado.vista2);
  cambiarVista(estado.vista);
});
let esperaAncho;
window.addEventListener("resize", () => {
  clearTimeout(esperaAncho);
  esperaAncho = setTimeout(() => {
    const antes = $("#app").classList.contains("partida");
    $("#partir").hidden = window.innerWidth < ANCHO_PARTIR;
    if (antes !== Boolean(vistaDerecha())) cambiarVista(estado.vista);
  }, 200);
});

function cambiarVista(vista) {
  estado.vista = vista;
  const derecha = vistaDerecha();
  $("#partir").hidden = window.innerWidth < ANCHO_PARTIR;
  if (!$("#partir").hidden) opcionesPartir();
  $("#app").classList.toggle("partida", Boolean(derecha));
  $$(".barra nav button").forEach((b) => {
    b.classList.toggle("activa", b.dataset.vista === vista || (b.dataset.tambien || "").split(" ").includes(vista));
    b.classList.toggle("a-la-derecha", b.dataset.vista === derecha);
  });
  $$(".vista").forEach((v) => {
    const id = v.id.slice("vista-".length);
    v.hidden = id !== vista && id !== derecha;
    v.classList.toggle("lado-derecho", id === derecha);
  });
  CARGAR_VISTA[vista]?.(true);
  if (derecha) CARGAR_VISTA[derecha]?.(false);
}

async function cargarProfesionales() {
  try {
    estado.profesionales = await api("/profesionales");
  } catch { estado.profesionales = []; }
}

// --- Bandeja ----------------------------------------------------------------

$("#filtro-estado").addEventListener("change", () => cargarBandeja());
$("#filtro-canal").addEventListener("change", () => cargarBandeja());
$("#filtro-no-leidos").addEventListener("click", () => {
  const b = $("#filtro-no-leidos");
  const on = b.getAttribute("aria-pressed") !== "true";
  b.setAttribute("aria-pressed", String(on));
  b.classList.toggle("activo", on);
  pintarConversaciones();
});

async function cargarBandeja(silencioso = false) {
  const params = new URLSearchParams({ estado: $("#filtro-estado").value });
  if ($("#filtro-canal").value) params.set("canal", $("#filtro-canal").value);
  let datos;
  try {
    datos = await api(`/bandeja?${params}`);
  } catch (err) {
    if (!silencioso) $("#conversaciones").innerHTML = `<li class="vacio">${esc(err.message)}</li>`;
    return;
  }
  estado.conversaciones = datos.conversaciones;
  estado.tareas = datos.tareas;
  pintarTareas(datos.tareas);
  pintarConversaciones();
  pintarContador(datos.conversaciones);
  if (estado.conversacion && silencioso) cargarMensajes(estado.conversacion, true);
}

async function actualizarContador() {
  try { pintarContador((await api("/bandeja")).conversaciones); } catch { /* sin conexión */ }
}

function pintarContador(conversaciones) {
  const n = conversaciones.reduce((t, c) => t + (c.no_leidos > 0 ? 1 : 0), 0);
  $("#contador").hidden = n === 0;
  $("#contador").textContent = n;
  document.title = n ? `(${n}) OlivIA` : "OlivIA · Selfie Beauty";
}

function pintarTareas(tareas) {
  $("#tareas").innerHTML = tareas.map((t) => `
    <div class="tarea"><span>${esc(t.titulo)}</span>
      <button class="secundario" data-tarea="${t.id}">Hecha</button></div>`).join("");
  $$("#tareas [data-tarea]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/tareas/${b.dataset.tarea}/hecha`, { method: "POST" });
    cargarBandeja();
  }));
}

function pintarConversaciones() {
  const ul = $("#conversaciones");
  const nNo = estado.conversaciones.filter((c) => c.no_leidos > 0).length;
  $("#no-leidos-n").hidden = nNo === 0;
  $("#no-leidos-n").textContent = nNo;
  const soloNoLeidos = $("#filtro-no-leidos").getAttribute("aria-pressed") === "true";
  // Con el filtro puesto se sigue viendo el chat abierto, aunque ya esté leído.
  const lista = soloNoLeidos ? estado.conversaciones.filter((c) => c.no_leidos > 0 || c.id === estado.conversacion) : estado.conversaciones;
  if (!lista.length) {
    ul.innerHTML = `<li class="vacio">${soloNoLeidos ? "No hay chats sin leer." : "No hay conversaciones."}</li>`;
    return;
  }
  ul.innerHTML = lista.map((c) => `
    <li data-id="${c.id}" class="${c.id === estado.conversacion ? "elegida" : ""} ${c.pasada_al_equipo ? "pasada" : ""} ${c.parpadea ? "parpadea" : ""} ${c.olivia_atiende ? "olivia" : ""}"
        title="${c.pasada_al_equipo ? "OlivIA ha pasado este chat al equipo" : c.olivia_atiende ? "OlivIA está atendiendo este chat" : ""}">
      <div class="fila"><span class="nombre ${c.no_leidos ? "no-leidos" : ""}"><span class="asterisco ${c.clienta_id ? "es-clienta" : "no-clienta"}"
          title="${c.clienta_id ? "Cliente del centro" : "No es cliente (o no se sabe cuál de la ficha)"}">*</span> ${esc(c.nombre || "+" + c.contacto)}</span>
        <span class="hora">${hora(c.ultimo_mensaje_en)}</span></div>
      <div class="fila"><span class="extracto">${c.ultimo_mensaje ? esc((c.ultimo_mensaje.sentido === "saliente" ? "Tú: " : "") + c.ultimo_mensaje.texto) : ""}</span>
        <span>${(c.hermanas || [{ canal: c.canal }]).map((h) => `<span class="canal ${h.canal}">${NOMBRE_CANAL[h.canal] || h.canal}</span>`).join(" ")}${c.no_leidos ? ` <span class="contador">${c.no_leidos}</span>` : ""}</span></div>
    </li>`).join("");
  $$("#conversaciones li[data-id]").forEach((li) => li.addEventListener("click", () => abrirConversacion(Number(li.dataset.id))));
}

async function abrirConversacion(id) {
  estado.conversacion = id;
  $("#vista-bandeja").classList.add("con-chat");
  pintarConversaciones();
  await cargarMensajes(id);
  const c = estado.conversaciones.find((x) => x.id === id);
  if (c?.no_leidos || c?.parpadea) {
    await api(`/conversaciones/${id}/leida`, { method: "POST" });
    c.no_leidos = 0;
    c.parpadea = false;
    pintarConversaciones();
    pintarContador(estado.conversaciones);
  }
  const aside = $("#ficha-bandeja");
  aside.innerHTML = `<div class="quien-es"></div><div class="ficha-datos"></div>`;
  pintarFichaChat(c);
}

// Ficha del chat. Si el número está en varias fichas, el equipo (o la clienta, preguntada por OlivIA) dice quién es.
async function pintarFichaChat(c) {
  const aside = $("#ficha-bandeja");
  const caja = $(".quien-es", aside), datos = $(".ficha-datos", aside);
  if (!c || !caja) return;
  let f = { clienta_id: c.clienta_id, confirmada: c.clienta_confirmada, posibles: [] };
  if (c.canal === "whatsapp" || c.canal === "telefono") {
    try { f = await api(`/conversaciones/${c.id}/fichas`); } catch { /* se queda con lo que hay */ }
  }
  if (estado.conversacion !== c.id) return;
  const opciones = f.posibles.map((p) => `<option value="${p.id}" ${p.id === f.clienta_id ? "selected" : ""}>${esc(p.nombre)}${p.fecha_ultima_cita ? " · última cita " + esc(p.fecha_ultima_cita) : ""}</option>`).join("");
  if (f.posibles.length > 1) {
    caja.innerHTML = `<label class="aviso-firma">Este número está en ${f.posibles.length} fichas. ¿Quién es?
        <select class="elegir-ficha"><option value="">${f.clienta_id ? "Volver a no saberlo" : "Sin elegir (OlivIA se lo pregunta)"}</option>${opciones}</select></label>`;
  } else if (f.confirmada) {
    caja.innerHTML = `<p class="nota">Ficha elegida a mano. <button class="enlace quitar-ficha">Quitar</button></p>`;
  } else if (c.canal === "instagram" && f.clienta_id) {
    caja.innerHTML = `<p class="nota">Unida por el móvil que dio por Instagram (sin verificar). <button class="enlace confirmar-ficha">Es ella</button> · <button class="enlace quitar-ficha">Quitar</button></p>`;
    $(".confirmar-ficha", caja)?.addEventListener("click", () => unir(f.clienta_id));
  } else if (!f.clienta_id) {
    caja.innerHTML = `<h3>${esc(c.nombre || "+" + c.contacto)}</h3>
      <p class="nota">${c.canal === "instagram" ? "Este chat de Instagram no está unido a ninguna ficha. Si es clienta del centro, búscala y únela:" : "Este número no está en ninguna ficha. Si es un cliente que escribe desde otro número, únela a su ficha:"}</p>
      <input class="buscar-ficha" placeholder="Nombre, apellido, móvil o email" autocomplete="off"><ul class="resultados opciones-ficha"></ul>`;
  } else {
    caja.innerHTML = "";
  }
  const unir = async (id) => {
    try {
      const r = await api(`/conversaciones/${c.id}/clienta`, { method: "PUT", body: JSON.stringify({ clienta_id: id }) });
      c.clienta_id = r.clienta_id;
      c.clienta_confirmada = r.confirmada;
      pintarFichaChat(c);
      cargarBandeja(true);
    } catch (err) { alert(err.message); }
  };
  $(".elegir-ficha", caja)?.addEventListener("change", (e) => unir(e.target.value ? Number(e.target.value) : null));
  $(".quitar-ficha", caja)?.addEventListener("click", () => unir(null));
  const buscador = $(".buscar-ficha", caja);
  if (buscador) {
    let espera;
    buscador.addEventListener("input", () => {
      clearTimeout(espera);
      const q = buscador.value.trim();
      if (q.length < 2) { $(".opciones-ficha", caja).innerHTML = ""; return; }
      espera = setTimeout(async () => {
        const lista = await api(`/clientas?q=${encodeURIComponent(q)}`).catch(() => []);
        $(".opciones-ficha", caja).innerHTML = lista.slice(0, 10).map((x) => `<li data-id="${x.id}">${esc(x.nombre)} <small>${esc(x.movil || "")}</small></li>`).join("")
          || `<li class="vacio">Sin resultados.</li>`;
        $$(".opciones-ficha li[data-id]", caja).forEach((li) => li.addEventListener("click", () => unir(Number(li.dataset.id))));
      }, 250);
    });
  }
  if (f.clienta_id) cargarFicha(f.clienta_id, datos);
  else datos.innerHTML = "";
}

async function cargarMensajes(id, silencioso = false) {
  const c = estado.conversaciones.find((x) => x.id === id);
  if (!c) return;
  const mensajes = await api(`/conversaciones/${id}/mensajes?junto=true`);
  const chat = $("#chat");
  if (silencioso) {
    // El refresco automático repinta todo el chat y cortaría el audio de una llamada que se está oyendo:
    // si no ha cambiado nada, o hay un audio sonando, no se toca.
    const firma = id + JSON.stringify(mensajes) + JSON.stringify(c) + JSON.stringify(estado.tareas);
    const sonando = [...chat.querySelectorAll("audio")].some((a) => !a.paused && !a.ended);
    if (firma === estado.firmaChat || sonando) return;
    estado.firmaChat = firma;
  } else {
    estado.firmaChat = id + JSON.stringify(mensajes) + JSON.stringify(c) + JSON.stringify(estado.tareas);
  }
  const abajo = silencioso ? $(".mensajes", chat) : null;
  const estabaAbajo = !abajo || abajo.scrollHeight - abajo.scrollTop - abajo.clientHeight < 40;
  const borrador = $("#texto-respuesta")?.value || "";
  let dia = "";
  const varios = (c.hermanas || []).length > 1;
  const burbujas = mensajes.map((m) => {
    const d = m.creado.slice(0, 10);
    const separador = d !== dia ? `<div class="dia-separador">${fechaLarga(d)}</div>` : "";
    dia = d;
    const autor = m.sentido === "entrante" ? "" : m.autor === "asistente" ? "OlivIA" : m.autor === "sistema" ? (m.usuaria || "Aviso") : (m.usuaria || "Equipo");
    const deLlamada = m.canal === "telefono" || /^(📞|Llamada )/.test(m.texto || "");
    const canalVis = deLlamada ? "telefono" : m.canal || "whatsapp";
    const canalMsg = ` · <span class="canal ${canalVis}">${NOMBRE_CANAL[canalVis]}</span>`;
    const cita = m.citado ? `<div class="cita-msg" data-ir="${m.citado.id}"><b>${esc(m.citado.sentido === "entrante" ? (c.nombre || "Clienta") : (m.citado.usuaria || "Equipo"))}</b><span>${esc(m.citado.texto || "Mensaje borrado")}</span></div>` : "";
    const marcas = `${m.destacado ? ' <span class="estrella" title="Destacado">⭐</span>' : ""}${m.editado ? ' · <i title="Editado solo en OlivIA: la clienta ve el original">editado</i>' : ""}`;
    return `${separador}<div class="mensaje ${m.sentido} ${m.autor} v-${deLlamada ? "telefono" : m.canal || "whatsapp"} ${m.reaccion ? "con-reaccion" : ""}" data-mid="${m.id}"><button type="button" class="mmenu" aria-label="Opciones del mensaje" title="Opciones (también botón derecho o pulsación larga)">⌄</button>${cita}${textoMensaje(m.texto)}<span class="pie">${autor ? esc(autor) + " · " : ""}${new Date(m.creado).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}${ticks(m)}${marcas}${canalMsg}</span>${m.reaccion ? `<span class="reaccion-msg" title="Tu reacción">${esc(m.reaccion)}</span>` : ""}</div>`;
  }).join("");
  // Se contesta por el canal en que ella escribió por última vez (WhatsApp o Instagram); si hay varios, se puede elegir
  const contestables = (c.hermanas || [{ id: c.id, canal: c.canal }]).filter((h) => h.canal === "whatsapp" || h.canal === "instagram");
  const ultimaEntrante = [...mensajes].reverse().find((m) => m.sentido === "entrante" && contestables.some((h) => h.id === (m.conversacion_id || c.id)));
  const elegido = estado.canalRespuesta?.[c.id];
  const destino = contestables.find((h) => h.id === elegido) || contestables.find((h) => h.id === (ultimaEntrante?.conversacion_id || c.id)) || contestables[0];
  const idDestino = destino ? destino.id : c.id;
  const ig = destino?.canal === "instagram";
  const mensajesDestino = mensajes.filter((m) => (m.conversacion_id || c.id) === idDestino);
  const ultimaDestino = [...mensajesDestino].reverse().find((m) => m.sentido === "entrante");
  const dentro24h = ultimaDestino && Date.now() - new Date(ultimaDestino.creado).getTime() < 24 * 3600 * 1000;
  const selector = contestables.length > 1
    ? `<label class="responder-por">Contestar por <select id="canal-respuesta">${contestables.map((h) => `<option value="${h.id}" ${h.id === idDestino ? "selected" : ""}>${NOMBRE_CANAL[h.canal]}</option>`).join("")}</select></label>` : "";
  let pie;
  if (!destino) pie = `<div class="responder-aviso">Desde la app todavía solo se contesta por WhatsApp e Instagram.</div>`;
  else if (!(ig ? estado.yo.instagram_listo : estado.yo.whatsapp_listo)) pie = `<div class="responder-aviso">Contestar desde aquí se activa cuando ${ig ? "Instagram" : "WhatsApp"} esté conectado. Mientras, contesta desde el móvil del salón: se verá aquí.</div>`;
  else if (!dentro24h) pie = `${selector}<div class="responder-aviso">Han pasado más de 24 h desde su último mensaje. ${ig ? "Instagram solo deja contestar dentro de ese plazo." : "WhatsApp solo deja escribirle con una plantilla aprobada."}</div>`;
  else pie = `${selector}${citaBarra(c, mensajes)}<form class="responder" id="form-respuesta">
      <textarea id="texto-respuesta" rows="1" placeholder="Escribe la respuesta…" required></textarea>
      ${c.clienta_id && tienePermiso("cobrar") ? `<button type="button" class="secundario" id="enlace-pago" title="Crea un enlace de pago y lo pone en el mensaje">💳</button>` : ""}
      <button type="submit">Enviar</button></form>
      <p class="error" id="error-respuesta" role="alert" style="padding:0 1rem"></p>`;
  const idsChat = new Set((c.hermanas || [{ id: c.id }]).map((h) => h.id));
  const tareasDelChat = (estado.tareas || []).filter((x) => idsChat.has(x.conversacion_id)).map((x) =>
    `<div class="tarea-chat"><span>📞 ${esc(x.titulo)}</span><button class="secundario" data-tarea-chat="${x.id}">Hecha</button></div>`).join("");
  chat.innerHTML = `
    <div class="chat-cabecera">
      <button class="enlace volver" id="volver" aria-label="Volver">‹</button>
      <h2>${esc(c.nombre || "+" + c.contacto)} ${(c.hermanas || [{ canal: c.canal }]).map((h) => `<span class="canal ${h.canal}">${NOMBRE_CANAL[h.canal] || h.canal}</span>`).join(" ")}</h2>
      <button class="enlace" id="ver-ficha">Ficha</button>
      <button class="secundario" id="cerrar-conv">${c.estado === "cerrada" ? "Cerrada" : "Cerrar"}</button>
      ${estado.yo.rol === "admin" ? `<button class="secundario peligro" id="borrar-conv" title="Solo administración">Borrar</button>` : ""}
    </div>
    <div class="olivia-estado" id="olivia-estado" hidden></div>${tareasDelChat}
    <div class="mensajes">${burbujas || `<p class="vacio">${c.canal === "telefono" ? "Las llamadas de este número están en su ficha." : "Sin mensajes."}</p>`}</div>${pie}`;
  const lista = $(".mensajes", chat);
  if (estabaAbajo) lista.scrollTop = lista.scrollHeight;
  else lista.scrollTop = abajo.scrollTop;
  prepararMenuMensajes(chat, { chatId: id, c, mensajes, puedeResponder: !!$("#texto-respuesta"), idDestino });
  const texto = $("#texto-respuesta");
  if (texto) {
    texto.value = borrador;
    ajustarAlto(texto);
    texto.addEventListener("input", () => ajustarAlto(texto));
    texto.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#form-respuesta").requestSubmit(); }
    });
    $("#form-respuesta").addEventListener("submit", (e) => { e.preventDefault(); enviarRespuesta(id, idDestino); });
    $("#enlace-pago")?.addEventListener("click", async () => {
      const importe = Number(String(prompt("Importe del enlace de pago, en euros (ej. 35):") || "").replace(",", "."));
      if (!(importe > 0)) return;
      const concepto = prompt("Concepto (lo ve la clienta al pagar):", "Señal de reserva");
      if (!concepto || concepto.trim().length < 3) return;
      try {
        const p = await api("/pagos", { method: "POST", body: JSON.stringify({ importe, concepto: concepto.trim(), tipo: "senal", clienta_id: c.clienta_id }) });
        texto.value = (texto.value ? texto.value + "\n" : "") + `Te dejo el enlace para pagar ${concepto.trim()} (${euros(importe)}): ${p.enlace}`;
        ajustarAlto(texto);
        texto.focus();
      } catch (err) { $("#error-respuesta").textContent = err.message; }
    });
  }
  $$("[data-tarea-chat]", chat).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    await api(`/tareas/${b.dataset.tareaChat}/hecha`, { method: "POST" });
    cargarBandeja();
  }));
  $("#canal-respuesta")?.addEventListener("change", (e) => {
    (estado.canalRespuesta ||= {})[c.id] = Number(e.target.value);
    estado.firmaChat = "";
    cargarMensajes(id);
  });
  $("#volver").addEventListener("click", () => {
    $("#vista-bandeja").classList.remove("con-chat", "con-ficha");
    estado.conversacion = null;
    pintarConversaciones();
  });
  $("#ver-ficha").addEventListener("click", () => $("#vista-bandeja").classList.toggle("con-ficha"));
  if (destino) pintarOlivia(idDestino, null, true, id);
  const borrar = $("#borrar-conv");
  if (borrar) borrar.addEventListener("click", async () => {
    const nombre = c.nombre || "+" + c.contacto;
    const aviso = `¿Borrar la conversación con ${nombre}?\n\nSe borran sus mensajes en esta app` +
      (c.canal === "whatsapp" || c.canal === "instagram" ? " y lo que OlivIA recuerda de ella: volverá a empezar de cero." : ".") +
      `\n\nEn el móvil de la clienta los mensajes siguen estando: WhatsApp no deja borrarlos allí.\nNo se puede deshacer.`;
    if (!confirm(aviso)) return;
    borrar.disabled = true;
    try {
      await api(`/conversaciones/${id}`, { method: "DELETE" });
      $("#vista-bandeja").classList.remove("con-chat", "con-ficha");
      estado.conversacion = null;
      cargarBandeja();
    } catch (err) {
      alert(err.message);
      borrar.disabled = false;
    }
  });
  $("#cerrar-conv").addEventListener("click", async () => {
    await api(`/conversaciones/${id}/leida?cerrar=true`, { method: "POST" });
    cargarBandeja();
  });
}

// OlivIA en este chat: si está contestando o en pausa, y el botón para cambiarlo
async function pintarOlivia(id, datos = null, _ = true, chat = id) {
  const caja = $("#olivia-estado");
  if (!caja) return;
  if (!datos && estado.olivia?.id === id) pintarOlivia(id, estado.olivia.datos, false, chat); // sin parpadeo al refrescar
  if (!datos) { try { datos = await api(`/conversaciones/${id}/asistente`); } catch { return; } }
  estado.olivia = { id, datos };
  if (estado.conversacion !== chat || !datos.disponible) { caja.hidden = true; return; }
  const hasta = datos.hasta ? new Date(datos.hasta) : null;
  const cuando = hasta ? (hasta.toDateString() === new Date().toDateString() ? "hasta las " : "hasta mañana a las ")
    + hasta.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) : "";
  const texto = datos.pausa === "equipo" ? `OlivIA en pausa ${cuando}: lleváis vosotras este chat.`
    : datos.pausa === "asistente" ? `OlivIA pasó este chat al equipo ${cuando}.`
    : "OlivIA está contestando este chat.";
  caja.hidden = false;
  caja.className = `olivia-estado ${datos.pausa ? "en-pausa" : "activa"}`;
  caja.innerHTML = `<span>${esc(texto)}</span>
    <button class="secundario" id="cambiar-olivia">${datos.pausa ? "Devolver a OlivIA" : "Pausar OlivIA"}</button>`;
  $("#cambiar-olivia").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try {
      const r = await api(`/conversaciones/${id}/asistente`, { method: "POST", body: JSON.stringify({ activo: !!datos.pausa }) });
      pintarOlivia(id, r, true, chat);
    } catch (err) {
      alert(err.message);
      e.target.disabled = false;
    }
  });
}

// La caja de respuesta crece con el texto (hasta el máximo del CSS) para ver completo lo que se escribe
function ajustarAlto(t) {
  t.style.height = "auto";
  t.style.height = t.scrollHeight + 2 + "px";
}

async function enviarRespuesta(id, idDestino = id) {
  const texto = $("#texto-respuesta");
  const boton = $("#form-respuesta button");
  if (!texto.value.trim()) return;
  boton.disabled = true;
  try {
    const citado = estado.citando?.[id];
    await api(`/conversaciones/${idDestino}/responder`, { method: "POST", body: JSON.stringify({ texto: texto.value, citado_id: citado?.id ?? null }) });
    if (estado.citando) delete estado.citando[id];
    texto.value = "";
    ajustarAlto(texto);
    await cargarMensajes(id);
  } catch (err) {
    const msg = $("#error-respuesta");
    msg.textContent = err.message;
    if (/24 h/.test(err.message) && /plantilla/.test(err.message)) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Reabrir conversación";
      b.addEventListener("click", async () => {
        b.disabled = true;
        try {
          await api(`/conversaciones/${idDestino}/reabrir`, { method: "POST" });
          msg.textContent = "Mensaje de reapertura enviado. Cuando conteste podrás escribirle.";
          await cargarMensajes(id);
        } catch (e2) {
          msg.textContent = e2.message;
        }
      });
      msg.append(" ", b);
    }
  } finally {
    boton.disabled = false;
  }
}

// --- Ficha ------------------------------------------------------------------

async function cargarFicha(clientaId, destino) {
  destino.innerHTML = `<p class="nota">Cargando…</p>`;
  let f;
  try {
    f = await api(`/clientas/${clientaId}`);
  } catch (err) {
    destino.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  const c = f.clienta;
  const linea = (x) => `<div class="cita-linea"><b>${fechaLarga(x.fecha)} ${x.hora_inicio || ""}</b> · ${esc(x.servicios.join(", ") || x.titulo)}
      <div class="estado">${esc(x.profesional || "")}${x.estado ? " · " + esc(x.estado) : ""}${x.precio != null ? " · " + euros(x.precio) : ""}</div>${textoAvisos(x.avisos)}</div>`;
  destino.innerHTML = `
    <h3>${esc(c.nombre)}</h3>
    ${c.ficha_completa ? "" : '<p class="nota">Ficha incompleta: aún no se ha leído entera de Koibox.</p>'}
    <dl>
      <dt>Móvil</dt><dd>${c.movil ? `<a href="tel:${esc(c.movil)}">${esc(c.movil)}</a>` : "—"}</dd>
      <dt>Email</dt><dd>${esc(c.email || "—")}</dd>
      <dt>DNI</dt><dd class="dni">…</dd>
      <dt>Citas hechas</dt><dd>${c.total_citas_realizadas}</dd>
      <dt>Gastado</dt><dd>${euros(c.importe_ventas)}</dd>
      <dt>Última cita</dt><dd>${esc(c.fecha_ultima_cita || "—")}</dd>
      <dt>Avisos SMS</dt><dd>${c.acepta_sms ? "Sí" : "No"}</dd>
    </dl>
    ${c.notas ? `<h4>Notas</h4><div class="notas">${esc(c.notas)}</div>` : ""}
    <h4>Consentimientos</h4><div class="consentimientos"><p class="nota">Cargando…</p></div>
    <div class="bloque-salud" hidden><h4>Casillas de salud</h4><div class="condiciones"></div></div>
    ${f.tareas_pendientes.length ? `<h4>Pendiente</h4>${f.tareas_pendientes.map((t) => `<div class="cita-linea">${esc(t.titulo)}</div>`).join("")}` : ""}
    <h4>Próximas citas</h4>${f.proximas_citas.map(linea).join("") || '<p class="nota">Ninguna.</p>'}
    <h4>Últimas citas</h4>${f.ultimas_citas.map(linea).join("") || '<p class="nota">Ninguna.</p>'}
    ${f.ventas?.length ? `<h4>Últimas ventas</h4>${f.ventas.map((v) => `<div class="cita-linea"><b>${new Date(v.fecha).toLocaleDateString("es-ES")}</b> · ${euros(v.total)}
      <div class="estado">${esc(v.conceptos.join(", "))}</div></div>`).join("")}` : ""}
    ${f.llamadas.length ? `<h4>Llamadas</h4>${f.llamadas.map((l) => `<div class="cita-linea">${hora(l.inicio)} · ${l.sentido} · ${l.estado}</div>`).join("")}` : ""}`;
  cargarSalud(clientaId, c, destino);
  if (typeof pintarBonosFicha === "function") pintarBonosFicha(clientaId, destino);  // modulos.js
  const celdaDni = destino.querySelector(".dni");
  api(`/clientas/${clientaId}/dni`)
    .then((p) => { celdaDni.textContent = p.dni || "—"; })
    .catch(() => { celdaDni.textContent = "—"; });
}

// --- Consentimientos y salud en la ficha -------------------------------------

function textoAvisos(a) {
  if (!a) return "";
  const partes = [];
  if (a.recursos_ocupados?.length) partes.push(`<span class="aviso-contra">⛔ Cabina o equipo ocupado a la vez: ${esc(a.recursos_ocupados.join(", "))}</span>`);
  if (a.consentimientos_pendientes?.length) partes.push(`<span class="aviso-firma">✍ Sin firmar: ${esc(a.consentimientos_pendientes.join(", "))}</span>`);
  return `<div class="avisos">${partes.join("")}</div>`;
}

async function cargarSalud(clientaId, clienta, destino) {
  const cajaC = $(".consentimientos", destino);
  const cajaS = $(".condiciones", destino);
  let datos, plantillas;
  try {
    [datos, plantillas] = await Promise.all([api(`/clientas/${clientaId}/salud`), api("/consentimientos")]);
  } catch (err) {
    cajaC.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    if (cajaS) cajaS.innerHTML = "";
    return;
  }
  const listadas = new Set(datos.consentimientos.map((x) => x.plantilla_id));
  const otras = plantillas.filter((p) => p.activa && !listadas.has(p.id));
  cajaC.innerHTML = datos.consentimientos.map((x) => `
    <div class="consentimiento ${x.firmado ? "firmado" : "pendiente"}" data-plantilla="${x.plantilla_id}">
      <div><b>${esc(x.nombre)}</b> <small class="nota">v${x.version}</small><br>
        ${x.firmado ? `<span class="ok">Firmado el ${new Date(x.firma.firmada).toLocaleDateString("es-ES")}</span>
          <button class="enlace pdf" data-firma="${x.firma.id}">Ver PDF</button>`
          : `<span class="falta">Falta firmarlo${x.necesario ? " antes de su próxima cita" : ""}</span>`}</div>
      ${x.firmado ? "" : botonesFirma()}
    </div>`).join("") || `<p class="nota">Sus próximas citas no piden ninguno.</p>`;
  if (otras.length) cajaC.insertAdjacentHTML("beforeend", `
    <details class="otro-consentimiento"><summary>Pedir otro consentimiento</summary>
      <select>${otras.map((p) => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("")}</select>
      <div class="consentimiento" data-plantilla="">${botonesFirma()}</div></details>`);
  const sel = $(".otro-consentimiento select", cajaC);
  if (sel) { const fila = $(".otro-consentimiento .consentimiento", cajaC); fila.dataset.plantilla = sel.value; sel.addEventListener("change", () => { fila.dataset.plantilla = sel.value; }); }
  $$("button[data-accion]", cajaC).forEach((b) => b.addEventListener("click", () => pedirFirma(clientaId, b)));
  $$("button.pdf", cajaC).forEach((b) => b.addEventListener("click", () => abrirPdf(b.dataset.firma)));

  // Solo si una próxima cita lleva un servicio que pide las casillas de salud
  if (!cajaS || !datos.salud_necesaria || !estado.yo.ve_salud) return;
  $(".bloque-salud", destino).hidden = false;
  const marcadas = new Set(datos.condiciones || []);
  const todas = await api("/salud/condiciones").catch(() => ({}));
  cajaS.innerHTML = `<div class="casillas">${Object.entries(todas).map(([k, v]) =>
      `<label class="casilla"><input type="checkbox" value="${esc(k)}" ${marcadas.has(k) ? "checked" : ""}> ${esc(v)}</label>`).join("")}</div>
    <p class="nota">${datos.condiciones_actualizadas ? "Actualizado el " + new Date(datos.condiciones_actualizadas).toLocaleDateString("es-ES") + ". " : "Sin rellenar. "}El cliente las marca al firmar un consentimiento. Queda registrado quién las ve o cambia.</p>
    <button class="secundario guardar-condiciones">Guardar casillas</button> <span class="nota resultado"></span>`;
  $(".guardar-condiciones", cajaS).addEventListener("click", async () => {
    const claves = $$("input:checked", cajaS).map((x) => x.value);
    try {
      await api(`/clientas/${clientaId}/condiciones`, { method: "PUT", body: JSON.stringify({ claves }) });
      $(".resultado", cajaS).textContent = "Guardado.";
    } catch (err) {
      $(".resultado", cajaS).textContent = err.message;
    }
  });
}

function botonesFirma() {
  return `<div class="botones-firma">
    <button class="secundario" data-accion="whatsapp">Mandar por WhatsApp</button>
    <button class="secundario" data-accion="copiar">Copiar enlace</button>
    <button class="secundario" data-accion="tablet">Firmar aquí (tablet)</button></div>
    <p class="nota resultado-firma"></p>`;
}

async function pedirFirma(clientaId, boton) {
  const fila = boton.closest(".consentimiento");
  const salida = $(".resultado-firma", fila);
  const accion = boton.dataset.accion;
  // La pestaña se abre antes de esperar a la red: si no, el navegador la bloquea
  const ventana = accion === "tablet" ? window.open("about:blank", "_blank") : null;
  boton.disabled = true;
  try {
    const r = await api(`/clientas/${clientaId}/firmas/solicitud`, { method: "POST", body: JSON.stringify({
      plantilla_id: Number(fila.dataset.plantilla), metodo: accion === "tablet" ? "tablet" : "enlace", enviar_whatsapp: accion === "whatsapp" }) });
    if (accion === "tablet") {
      if (ventana) ventana.location = r.url; else location.href = r.url;
      salida.textContent = "Abierto para firmar. Al terminar, vuelve a abrir la ficha.";
    } else if (accion === "copiar") {
      await navigator.clipboard?.writeText(r.url).catch(() => {});
      salida.innerHTML = `Enlace (vale 14 días, un solo uso): <input readonly value="${esc(r.url)}" onclick="this.select()">`;
    } else {
      salida.textContent = "Enviado por WhatsApp.";
    }
  } catch (err) {
    if (ventana) ventana.close();
    salida.textContent = err.message;
  } finally {
    boton.disabled = false;
  }
}

async function abrirPdf(firmaId) {
  const ventana = window.open("about:blank", "_blank");
  try {
    const r = await fetch(`${API}/firmas/${firmaId}/pdf`, { headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    if (!r.ok) throw new Error(`Error ${r.status}`);
    const url = URL.createObjectURL(await r.blob());
    if (ventana) ventana.location = url; else location.href = url;
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (err) {
    if (ventana) ventana.close();
    alert(err.message);
  }
}

// --- Agenda: en agenda.js -----------------------------------------------------

// --- Clientas: en clientas.js ------------------------------------------------

// --- Equipo (administración) -----------------------------------------------

async function cargarEquipo() {
  pintarFlowww();
  const select = $("#sel-profesional");
  select.innerHTML = `<option value="">Ninguna</option>` +
    estado.profesionales.filter((p) => p.activa).map((p) => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("");
  let lista;
  try {
    lista = await api("/usuarias");
  } catch (err) {
    $("#usuarias").innerHTML = `<tr><td colspan="7" class="error">${esc(err.message)}</td></tr>`;
    return;
  }
  const nombreProf = (id) => estado.profesionales.find((p) => p.id === id)?.nombre || "—";
  $("#usuarias").innerHTML = lista.map((u) => `
    <tr class="${u.activa ? "" : "inactiva"}">
      <td>${esc(u.nombre)}</td><td>${esc(u.usuario)}</td><td><select data-rol="${u.id}">${Object.entries(PERFIL_NOMBRE).map(([r, t]) => `<option value="${r}" ${u.rol === r ? "selected" : ""}>${t}</option>`).join("")}</select></td>
      <td>${esc(nombreProf(u.profesional_id))}</td>
      <td><button class="secundario" data-salud="${u.id}" data-valor="${!u.ve_datos_salud}">${u.ve_datos_salud ? "Sí, quitar" : "No, dar"}</button></td>
      <td>${u.ultimo_acceso ? hora(u.ultimo_acceso) : "Nunca"}</td>
      <td><button class="secundario" data-clave="${u.id}">Nueva clave</button>
          <button class="secundario" data-movil="${u.id}" data-valor="${esc(u.movil)}">${u.movil ? "Móvil: " + esc(u.movil.slice(2)) : "Poner móvil"}</button>
          <button class="secundario" data-activa="${u.id}" data-valor="${!u.activa}">${u.activa ? "Dar de baja" : "Reactivar"}</button></td>
    </tr>`).join("") || `<tr><td colspan="7" class="nota">Aún no hay cuentas. Crea la tuya primero, como administración.</td></tr>`;
  $$("[data-rol]").forEach((s) => s.addEventListener("change", async () => {
    try { await api(`/usuarias/${s.dataset.rol}`, { method: "PATCH", body: JSON.stringify({ rol: s.value }) }); cargarEquipo(); }
    catch (err) { alert(err.message); cargarEquipo(); }
  }));
  try {
    const p = await api("/perfiles");
    $("#perfiles-ayuda").innerHTML = p.perfiles.map((x) => `<li><b>${esc(x.nombre)}</b>: ${x.rol === "admin" ? "todo" : (x.areas.map((a) => esc(p.areas[a])).join("; ") || "agenda, fichas de clientas, su perfil y la información clínica solo si tiene el permiso")}</li>`).join("");
  } catch { /* sin conexión */ }
  $$("[data-movil]").forEach((b) => b.addEventListener("click", async () => {
    const movil = prompt("Móvil de la persona (le llegará por SMS el código para crear su clave). Vacío para quitarlo.", b.dataset.valor.slice(2));
    if (movil === null) return;
    try { await api(`/usuarias/${b.dataset.movil}`, { method: "PATCH", body: JSON.stringify({ movil }) }); cargarEquipo(); }
    catch (err) { alert(err.message); }
  }));
  $$("[data-clave]").forEach((b) => b.addEventListener("click", async () => {
    const clave = prompt("Nueva clave (mínimo 8 caracteres). Díctasela a la persona en persona, no por WhatsApp.");
    if (!clave) return;
    try { await api(`/usuarias/${b.dataset.clave}`, { method: "PATCH", body: JSON.stringify({ clave }) }); cargarEquipo(); }
    catch (err) { alert(err.message); }
  }));
  $$("[data-salud]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/usuarias/${b.dataset.salud}`, { method: "PATCH", body: JSON.stringify({ ve_datos_salud: b.dataset.valor === "true" }) }); cargarEquipo(); }
    catch (err) { alert(err.message); }
  }));
  $$("[data-activa]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/usuarias/${b.dataset.activa}`, { method: "PATCH", body: JSON.stringify({ activa: b.dataset.valor === "true" }) }); cargarEquipo(); }
    catch (err) { alert(err.message); }
  }));
}

// --- Consentimientos (administración) -----------------------------------------

let servicios = null;
let equiposConsentimiento = [];
async function cargarServicios() {
  if (!servicios) servicios = await api("/servicios");
  return servicios;
}

async function cargarConsentimientosAdmin() {
  const caja = $("#plantillas");
  let lista;
  try {
    [lista, equiposConsentimiento] = (await Promise.all([api("/consentimientos"), api("/recursos"), cargarServicios()])).slice(0, 2);
  } catch (err) {
    caja.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  const resumen = (p) => {
    const partes = [];
    if (p.recursos.length) partes.push(`Equipos: ${esc(p.recursos.map((r) => r.nombre).join(", "))} (${p.servicios_de_equipos.length + p.servicios.length} servicios)`);
    if (p.servicios.length) partes.push(`Servicios: ${esc(p.servicios.map((s) => s.nombre).join(", "))}`);
    return partes.join(" · ") || "Sin servicios ni equipos asignados";
  };
  caja.innerHTML = lista.map((p) => `
    <div class="plantilla ${p.activa ? "" : "inactiva"}">
      <div><b>${esc(p.nombre)}</b> <small class="nota">v${p.version}${p.activa ? "" : " · desactivado"}</small><br>
        <small class="nota">${resumen(p)}</small></div>
      <button class="secundario" data-editar="${p.id}">Editar</button>
    </div>`).join("") || `<p class="nota">Aún no hay consentimientos. Crea el primero con el texto que usáis en papel.</p>`;
  $$("[data-editar]", caja).forEach((b) => b.addEventListener("click", () => editarPlantilla(lista.find((p) => p.id === Number(b.dataset.editar)))));
}

function selectorServicios(raiz, elegidos) {
  const marcados = new Set(elegidos);
  const lista = $(".lista-servicios", raiz);
  const pintar = (filtro = "") => {
    const f = filtro.toLowerCase();
    lista.innerHTML = servicios.filter((s) => marcados.has(s.id) || (f.length >= 2 && s.nombre.toLowerCase().includes(f))).slice(0, 60)
      .map((s) => `<label class="casilla"><input type="checkbox" value="${s.id}" ${marcados.has(s.id) ? "checked" : ""}> ${esc(s.nombre)}</label>`).join("")
      || `<p class="nota">Escribe al menos dos letras para buscar servicios.</p>`;
    $$("input", lista).forEach((x) => x.addEventListener("change", () => { x.checked ? marcados.add(Number(x.value)) : marcados.delete(Number(x.value)); }));
  };
  $(".buscar-servicio", raiz).oninput = (e) => pintar(e.target.value);
  pintar();
  return () => [...marcados];
}

let elegidosPlantilla = () => [];
let elegidosEquipos = () => [];
function selectorEquipos(raiz, elegidos) {
  const lista = $(".lista-equipos", raiz);
  const marcados = new Set(elegidos);
  lista.innerHTML = equiposConsentimiento.filter((r) => r.activo || marcados.has(r.id)).map((r) =>
    `<label class="casilla"><input type="checkbox" value="${r.id}" ${marcados.has(r.id) ? "checked" : ""}> ${esc(r.nombre)} <small class="nota">(${r.servicios.length} servicios)</small></label>`).join("")
    || `<p class="nota">Aún no hay equipos. Llegan con la copia de Koibox o se crean en Catálogo › Cabinas y equipos.</p>`;
  $$("input", lista).forEach((x) => x.addEventListener("change", () => { x.checked ? marcados.add(Number(x.value)) : marcados.delete(Number(x.value)); }));
  return () => [...marcados];
}
function editarPlantilla(p) {
  const f = $("#form-plantilla");
  f.hidden = false;
  f.dataset.id = p ? p.id : "";
  $("h3", f).textContent = p ? `Editar: ${p.nombre}` : "Nuevo consentimiento";
  f.nombre.value = p?.nombre || "";
  f.texto.value = p?.texto || "";
  f.pide_cuestionario.checked = p ? p.pide_cuestionario : true;
  f.activa.checked = p ? p.activa : true;
  $(".fila-activa", f).hidden = !p;
  $(".buscar-servicio", f).value = "";
  $("#error-plantilla").textContent = "";
  elegidosPlantilla = selectorServicios(f, p ? p.servicios.map((s) => s.id) : []);
  elegidosEquipos = selectorEquipos(f, p ? p.recursos.map((r) => r.id) : []);
  f.scrollIntoView({ behavior: "smooth" });
}

$("#nueva-plantilla").addEventListener("click", () => editarPlantilla(null));
$("#cancelar-plantilla").addEventListener("click", () => { $("#form-plantilla").hidden = true; });
$("#form-plantilla").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const datos = { nombre: f.nombre.value.trim(), texto: f.texto.value, pide_cuestionario: f.pide_cuestionario.checked, servicio_ids: elegidosPlantilla(), recurso_ids: elegidosEquipos() };
  try {
    if (f.dataset.id) {
      datos.activa = f.activa.checked;
      await api(`/consentimientos/${f.dataset.id}`, { method: "PUT", body: JSON.stringify(datos) });
    } else {
      await api("/consentimientos", { method: "POST", body: JSON.stringify(datos) });
    }
    f.hidden = true;
    cargarConsentimientosAdmin();
  } catch (err) {
    $("#error-plantilla").textContent = err.message;
  }
});

// --- Cabinas y equipos (administración) --------------------------------------

let elegidosRecurso = () => [];
async function cargarRecursosAdmin() {
  const caja = $("#recursos");
  let lista;
  try {
    [lista] = await Promise.all([api("/recursos"), cargarServicios()]);
  } catch (err) {
    caja.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  estado.recursos = lista;
  caja.innerHTML = lista.map((r) => `
    <div class="plantilla ${r.activo ? "" : "inactiva"}">
      <div><span class="muestra" style="background:${/^#[0-9a-f]{3,8}$/i.test(r.color) ? r.color : "transparent"}"></span>
        <b>${esc(r.nombre)}</b> <small class="nota">capacidad ${r.capacidad}${r.activo ? "" : " · desactivado"}${r.de_koibox ? " · de Koibox" : ""}</small><br>
        <small class="nota">${r.servicios.length ? esc(r.servicios.map((s) => s.nombre).join(", ")) : "Sin servicios asignados"}</small></div>
      <button class="secundario" data-recurso="${r.id}">Editar</button>
    </div>`).join("") || `<p class="nota">Aún no hay cabinas ni equipos. Llegan solos con la copia de Koibox, o créalos aquí.</p>`;
  $$("[data-recurso]", caja).forEach((b) => b.addEventListener("click", () => editarRecurso(lista.find((r) => r.id === Number(b.dataset.recurso)))));
}

function editarRecurso(r) {
  const f = $("#form-recurso");
  f.hidden = false;
  f.dataset.id = r ? r.id : "";
  $("h3", f).textContent = r ? `Editar: ${r.nombre}` : "Nueva cabina o equipo";
  f.nombre.value = r?.nombre || "";
  f.capacidad.value = r?.capacidad || 1;
  f.color.value = /^#[0-9a-f]{6}$/i.test(r?.color || "") ? r.color : "#8a6d5a";
  f.activo.checked = r ? r.activo : true;
  $(".fila-activa", f).hidden = !r;
  $("#borrar-recurso").hidden = !r;
  $(".buscar-servicio", f).value = "";
  $("#error-recurso").textContent = "";
  elegidosRecurso = selectorServicios(f, r ? r.servicios.map((s) => s.id) : []);
  f.scrollIntoView({ behavior: "smooth" });
}

$("#nuevo-recurso").addEventListener("click", () => editarRecurso(null));
$("#cancelar-recurso").addEventListener("click", () => { $("#form-recurso").hidden = true; });
$("#borrar-recurso").addEventListener("click", async () => {
  const f = $("#form-recurso");
  const error = $("#error-recurso");
  try {
    const uso = await api(`/recursos/${f.dataset.id}/uso`);
    const avisos = [];
    if (uso.consentimientos.length) avisos.push(`Tiene asignados estos consentimientos, que dejarán de pedirse por este equipo: ${uso.consentimientos.join(", ")}.`);
    if (uso.citas_futuras) avisos.push(`Hay ${uso.citas_futuras} citas de hoy en adelante que lo usan (las citas se quedan, sin el equipo en los avisos de ocupación).`);
    if (uso.servicios) avisos.push(`Dejará de estar asignado a ${uso.servicios} servicios.`);
    if (!window.confirm(`¿Borrar «${f.nombre.value}»?\n\n${avisos.join("\n") || "No tiene consentimientos ni citas próximas."}`)) return;
    await api(`/recursos/${f.dataset.id}?confirmar=true`, { method: "DELETE" });
    f.hidden = true;
    servicios = null;
    cargarRecursosAdmin();
  } catch (err) {
    error.textContent = err.message;
  }
});
$("#form-recurso").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const datos = { nombre: f.nombre.value.trim(), capacidad: Number(f.capacidad.value), color: f.color.value, servicio_ids: elegidosRecurso() };
  try {
    if (f.dataset.id) {
      datos.activo = f.activo.checked;
      await api(`/recursos/${f.dataset.id}`, { method: "PATCH", body: JSON.stringify(datos) });
    } else {
      await api("/recursos", { method: "POST", body: JSON.stringify(datos) });
    }
    f.hidden = true;
    servicios = null;
    cargarRecursosAdmin();
  } catch (err) {
    $("#error-recurso").textContent = err.message;
  }
});

$("#form-importar").addEventListener("submit", async (e) => {
  e.preventDefault();
  const salida = $("#resultado-importar");
  const boton = $("button", e.target);
  boton.disabled = true;
  salida.textContent = "Importando… (puede tardar un minuto)";
  try {
    const r = await fetch(`${API}/importar/clientas`, { method: "POST", body: new FormData(e.target),
      headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Error ${r.status}`);
    salida.innerHTML = `<b>Hecho.</b> ${d.filas} filas: ${d.creadas} nuevas, ${d.actualizadas} completadas, ${d.sin_cambios} sin cambios, ${d.omitidas} sin nombre o sin contacto.
      ${d.dni_descartados ? `<br>${d.dni_descartados} DNI no guardados: falta la clave de cifrado.` : ""}
      ${d.columnas_ignoradas.length ? `<br>Columnas no usadas: ${esc(d.columnas_ignoradas.join(", "))}.` : ""}`;
    e.target.reset();
  } catch (err) {
    salida.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  } finally {
    boton.disabled = false;
  }
});

$("#form-importar-citas").addEventListener("submit", async (e) => {
  e.preventDefault();
  const salida = $(".resultado", e.target);
  const boton = $("button", e.target);
  boton.disabled = true;
  salida.textContent = "Importando… (con muchos años puede tardar unos minutos; no cierres la página)";
  try {
    const r = await fetch(`${API}/importar/citas`, { method: "POST", body: new FormData(e.target),
      headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Error ${r.status}`);
    salida.innerHTML = `<b>Hecho.</b> ${d.filas} filas: ${d.importadas} citas importadas, ${d.ya_estaban} ya estaban,
      ${d.recientes_omitidas} recientes o futuras (llegan solas), ${d.omitidas} sin fecha o sin cliente.
      ${d.clientas_nuevas ? `<br>${d.clientas_nuevas} clientes que no estaban se han creado.` : ""}
      ${d.servicios_sin_catalogo_distintos ? `<br>${d.servicios_sin_catalogo_distintos} servicios antiguos no están en el catálogo actual (se guardan en el título).` : ""}`;
    e.target.reset();
  } catch (err) {
    salida.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  } finally {
    boton.disabled = false;
  }
});

$("#form-importar-ventas").addEventListener("submit", async (e) => {
  e.preventDefault();
  const salida = $(".resultado", e.target);
  const boton = $("button", e.target);
  boton.disabled = true;
  salida.textContent = "Importando… (con muchos meses puede tardar; no cierres la página)";
  try {
    const r = await fetch(`${API}/importar/ventas`, { method: "POST", body: new FormData(e.target),
      headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Error ${r.status}`);
    salida.innerHTML = `<b>Hecho.</b> ${d.importados} tickets nuevos (${d.lineas} líneas, ${euros(d.importe)})${d.desde ? ` del ${d.desde} al ${d.hasta}` : ""}.
      ${d.ya_estaban} ya estaban. ${d.devoluciones} devoluciones. ${d.sin_clienta ? `${d.sin_clienta} tickets sin cliente reconocido (se guarda el nombre).` : ""}`;
    e.target.reset();
  } catch (err) {
    salida.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  } finally {
    boton.disabled = false;
  }
});

// Copia completa de Koibox en JSON: se sube y se importa en segundo plano
const NOMBRES_JSON = { clientas: "clientes", citas: "citas", ventas: "ventas" };
function textoImportacionJson(x) {
  const r = x.resumen || {};
  if (x.error) return `<span class="error">${esc(NOMBRES_JSON[x.tipo] || x.tipo)}: falló (${esc(x.error)})</span>`;
  if (!x.fin) return `${esc(NOMBRES_JSON[x.tipo] || x.tipo)}: importando… ${Number(r.leidos || 0).toLocaleString("es-ES")} leídos`;
  const partes = Object.entries(r).filter(([k, v]) => v !== null && v !== 0).map(([k, v]) =>
    `${esc(k.replaceAll("_", " "))}: ${typeof v === "number" ? v.toLocaleString("es-ES") : esc(v)}`);
  return `<b>${esc(NOMBRES_JSON[x.tipo] || x.tipo)} hecho.</b> ${partes.join(" · ")}`;
}
async function seguirImportacionJson(salida) {
  for (;;) {
    let lista = [];
    try { lista = await api("/importar/koibox-json"); } catch { /* sin conexión: se reintenta */ }
    const ultima = lista[0];
    if (ultima) salida.innerHTML = textoImportacionJson(ultima);
    if (ultima && ultima.fin) return;
    await new Promise((ok) => setTimeout(ok, 4000));
  }
}
$("#form-importar-json").addEventListener("submit", async (e) => {
  e.preventDefault();
  const salida = $(".resultado", e.target);
  const boton = $("button", e.target);
  const datos = new FormData(e.target);
  const tipo = datos.get("tipo");
  datos.delete("tipo");
  boton.disabled = true;
  salida.textContent = "Subiendo el archivo… (puede tardar unos minutos; no cierres la página)";
  try {
    const r = await fetch(`${API}/importar/koibox-json/${tipo}`, { method: "POST", body: datos,
      headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Error ${r.status}`);
    salida.textContent = `Subido (${d.mb} MB). Importando…`;
    await seguirImportacionJson(salida);
    e.target.reset();
  } catch (err) {
    salida.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  } finally {
    boton.disabled = false;
  }
});

// Histórico de Flowww: subida del paquete, totales por año y cola de revisión
async function pintarFlowww() {
  const caja = $("#flowww-resumen");
  const cola = $("#flowww-revision");
  let r;
  try { r = await api("/flowww/resumen"); } catch { return; }
  if (!r.anios.some((a) => a.tickets)) { caja.textContent = ""; cola.innerHTML = ""; return; }
  const euros = (v) => (v == null ? "—" : Number(v).toLocaleString("es-ES", { maximumFractionDigits: 0 }) + " €");
  const filas = r.anios.filter((a) => a.anio >= 2020).map((a) => `<tr><td>${a.anio}</td><td>${euros(a.serie)}</td>
    <td>${euros(a.tickets_importe)}</td><td>${a.tickets ?? "—"}</td><td>${a.diferencia == null ? "—" : euros(a.diferencia)}</td></tr>`).join("");
  const c = r.clientas || {};
  caja.innerHTML = `<b>Clientas de Flowww:</b> ${c.vinculada || 0} enlazadas · ${c.dudosa || 0} por revisar · ${c.sin_vincular || 0} sin enlazar.
    <table><thead><tr><th>Año</th><th>Serie mensual</th><th>Tickets Flowww</th><th>Nº tickets</th><th>Diferencia</th></tr></thead><tbody>${filas}</tbody></table>`;
  let eq = [], destinos = [], sinAsignar = [], cont = {};
  try { [cont, sinAsignar] = await Promise.all([api("/flowww/contadores"), api("/flowww/equivalencias?solo=sin_asignar")]); } catch { /* sin permiso */ }
  $("#flowww-contadores").innerHTML = `<b>Por decidir:</b> ${cont.clientas_por_revisar ?? "—"} clientas dudosas
    (+ ${cont.clientas_posibles_familiares ?? "—"} posibles familiares) · ${cont.servicios_por_confirmar ?? "—"} servicios por confirmar
    · ${cont.servicios_sin_equivalencia ?? "—"} servicios sin equivalencia`;
  try { [eq, destinos] = await Promise.all([api("/flowww/equivalencias"), api("/flowww/servicios-destino")]); } catch { /* sin permiso */ }
  // Desplegable por familias; la de la propuesta (y la del propio servicio) va primero
  const opciones = (x) => {
    const grupos = new Map();
    for (const d of destinos) { if (!grupos.has(d.familia)) grupos.set(d.familia, []); grupos.get(d.familia).push(d); }
    const orden = [...grupos.keys()].sort((a, b) => (b === x.propuesta?.familia) - (a === x.propuesta?.familia)
      || (b === x.familia) - (a === x.familia));
    return `<option value="" ${x.propuesta ? "" : "selected"} disabled>Elige el servicio…</option>
      <option value="0">Ninguno de los actuales (se queda con su nombre de Flowww)</option>` +
      orden.map((f) => `<optgroup label="${esc(f)}">${grupos.get(f).map((d) =>
        `<option value="${d.id}" ${x.propuesta && x.propuesta.id === d.id ? "selected" : ""}>${esc(d.nombre)}</option>`).join("")}</optgroup>`).join("");
  };
  $("#flowww-equivalencias").innerHTML = eq.length ? `<h3>Servicios de Flowww por confirmar (${eq.length})</h3>
    <p class="nota">Elige el servicio actual que corresponde. Si hay propuesta ya viene marcada.</p>` +
    eq.slice(0, 25).map((x) => `<div class="tarjeta" data-eq="${x.id}">
    <b>${esc(x.producto)}</b> <span class="nota">(${esc(x.familia)} · ${x.lineas} líneas · ${euros(x.total)})</span><br>
    <select>${opciones(x)}</select> <button data-confirmar>Confirmar</button>
    <button class="secundario" data-noasignar>No asignar</button></div>`).join("") : "";
  $("#flowww-equivalencias").innerHTML += sinAsignar.length ? `<details><summary>Servicios sin equivalencia (${sinAsignar.length})</summary>` +
    sinAsignar.map((x) => `<div class="tarjeta" data-eq="${x.id}"><b>${esc(x.producto)}</b>
    <span class="nota">(${esc(x.familia)} · ${x.lineas} líneas)</span> <button class="secundario" data-reabrir>Deshacer</button></div>`).join("") + "</details>" : "";
  let items = [];
  try { items = await api("/flowww/revision"); } catch { /* sin permiso o sin conexión */ }
  // Tandas de 10: cada una trae su casilla (marcada = es la misma) y un botón que aplica las 10 de golpe
  // Primero las que quedan claras (misma fecha de nacimiento, mismo email o dos apellidos, sin varias candidatas)
  const clara = (x) => x.estado === "dudosa" && !/varias candidatas|distint/.test(x.motivo)
    && /nacimiento|email|dos apellidos/.test(x.motivo);
  const ordenadas = [...items].sort((a, b) => clara(b) - clara(a));
  const tanda = ordenadas.slice(0, 10);
  cola.innerHTML = tanda.length ? `<h3>Clientas por revisar (${items.length >= 500 ? "500+" : items.length})</h3>
    <p class="nota">Van primero las que quedan claras y vienen marcadas. Marcada = es la misma persona; desmarcada = no es la misma. Revisa las dudosas antes de confirmar: se aplican las 10 a la vez.</p>` +
    tanda.map((x) => `<label class="tarjeta" data-id="${x.id_flowww}" style="display:block">
    <input type="checkbox" ${clara(x) ? "checked" : ""}> ${clara(x) ? "✔ clara" : "dudosa"}
    <b>${esc(x.flowww.nombre)}</b> (Flowww${x.flowww.nacimiento ? ", nac. " + esc(x.flowww.nacimiento) : ""}) ↔
    <b>${esc(x.olivia.nombre)}</b> (OlivIA${x.olivia.nacimiento ? ", nac. " + esc(x.olivia.nacimiento) : ""})
    <div class="nota">${esc(x.motivo)}</div></label>`).join("") +
    `<button data-lote>Confirmar estas ${tanda.length}</button>` : "";
}
$("#flowww-equivalencias").addEventListener("click", async (e) => {
  const nb = e.target.closest("button[data-noasignar], button[data-reabrir]");
  if (nb) {
    const id = nb.closest("[data-eq]").dataset.eq;
    try {
      if (nb.dataset.reabrir !== undefined) await api(`/flowww/equivalencias/${id}/reabrir`, { method: "POST" });
      else await api(`/flowww/equivalencias/${id}`, { method: "POST", body: JSON.stringify({ servicio_id: null }) });
      pintarFlowww();
    } catch (err) { alert(err.message); }
    return;
  }
  const b = e.target.closest("button[data-confirmar]");
  if (!b) return;
  const tarjeta = b.closest("[data-eq]");
  const valor = $("select", tarjeta).value;
  if (valor === "") return alert("Elige un servicio, o «Ninguno de los actuales».");
  try {
    await api(`/flowww/equivalencias/${tarjeta.dataset.eq}`, { method: "POST",
      body: JSON.stringify({ servicio_id: valor === "0" ? null : Number(valor) }) });
    pintarFlowww();
  } catch (err) { alert(err.message); }
});
$("#flowww-revision").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-lote]");
  if (!b) return;
  const decisiones = [...$("#flowww-revision").querySelectorAll("[data-id]")].map((el) => ({
    id_flowww: Number(el.dataset.id), accion: $("input", el).checked ? "vincular" : "no_es_la_misma" }));
  b.disabled = true;
  try {
    await api("/flowww/revision-lote", { method: "POST", body: JSON.stringify({ decisiones }) });
    pintarFlowww();
  } catch (err) { alert(err.message); b.disabled = false; }
});
$("#cuentas-desde-profesionales").addEventListener("click", async () => {
  try {
    const previo = await api("/usuarias/desde-profesionales", { method: "POST", body: JSON.stringify({ crear: false }) });
    if (!previo.cuentas.length) { alert("Todas las profesionales activas ya tienen cuenta."); return; }
    const lista = previo.cuentas.map((c) => `${c.nombre} → usuario «${c.usuario}» · ${c.movil ? "móvil " + c.movil.slice(2) : "SIN móvil (ponlo luego)"}`).join("\n");
    if (!confirm(`Se crearán estas cuentas como «Empleada»:\n\n${lista}\n\n¿Crearlas?`)) return;
    await api("/usuarias/desde-profesionales", { method: "POST", body: JSON.stringify({ crear: true }) });
    cargarEquipo();
  } catch (err) { alert(err.message); }
});
$("#form-usuaria").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const datos = Object.fromEntries(f);
  if (!datos.clave) delete datos.clave;
  datos.profesional_id = datos.profesional_id ? Number(datos.profesional_id) : null;
  datos.ve_datos_salud = f.get("ve_datos_salud") === "on";
  try {
    await api("/usuarias", { method: "POST", body: JSON.stringify(datos) });
    e.target.reset();
    $("#error-usuaria").textContent = "";
    cargarEquipo();
  } catch (err) {
    $("#error-usuaria").textContent = err.message;
  }
});

arrancar();

// Pantalla completa (sin barra de ventana de Windows). Instalada como app ya arranca así.
(() => {
  const b = document.getElementById("pantalla-completa");
  if (!b) return;
  if (!document.documentElement.requestFullscreen) { b.hidden = true; return; }
  b.addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => {});
  });
  // Solo en ordenador (puntero fino): con el primer clic o tecla tras abrir, pasa a pantalla completa.
  // Una sola vez por apertura: si la persona sale con Esc, no se vuelve a forzar.
  if (!window.matchMedia("(pointer: fine)").matches) return;
  let hecho = false;
  const intentar = (ev) => {
    if (ev.type === "keydown" && ev.key === "Escape") return;
    if (hecho) return;
    hecho = true;
    ["pointerdown", "keydown"].forEach((t) => document.removeEventListener(t, intentar, true));
    if (ev.target && ev.target.closest && ev.target.closest("#pantalla-completa")) return; // el botón ya gestiona su clic
    if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
  };
  ["pointerdown", "keydown"].forEach((t) => document.addEventListener(t, intentar, true));
})();

// El logo de abajo a la izquierda se quita cuando el puntero se acerca, para ver lo que tapa
(function () {
  const logo = document.querySelector(".logo-pie");
  if (!logo) return;
  document.addEventListener("pointermove", (ev) => {
    if (ev.pointerType === "touch") return;
    const r = logo.getBoundingClientRect(), m = 30;
    document.body.classList.toggle("logo-oculto",
      ev.clientX >= r.left - m && ev.clientX <= r.right + m && ev.clientY >= r.top - m && ev.clientY <= r.bottom + m);
  }, { passive: true });
  document.addEventListener("pointerleave", () => document.body.classList.remove("logo-oculto"));
})();
