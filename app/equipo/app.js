// OlivIA, la app del equipo de Selfie Beauty: bandeja unificada, agenda del día, fichas y cuentas.
// Sin dependencias: habla con /api/v1 con el pase guardado en este dispositivo.
"use strict";

const API = "/api/v1";
const $ = (sel, raiz = document) => raiz.querySelector(sel);
const $$ = (sel, raiz = document) => [...raiz.querySelectorAll(sel)];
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
function esc(texto) {
  return String(texto ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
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
  if (!r.ok) throw new ErrorApi(r.status, datos?.detail ? (typeof datos.detail === "string" ? datos.detail : "Datos no válidos") : `Error ${r.status}`);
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
    e.target.reset();
    arrancar();
  } catch (err) {
    $("#error-acceso").textContent = err.message;
  }
});

$("#entrar-admin").addEventListener("click", async () => {
  const token = $("#token-admin").value.trim();
  if (!token) return;
  localStorage.setItem("pase", token);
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

async function mostrarApp() {
  $("#pantalla-acceso").hidden = true;
  $("#app").hidden = false;
  $("#quien").textContent = estado.yo.nombre;
  $("#nav-equipo").hidden = estado.yo.rol !== "admin";
  await cargarProfesionales();
  if (estado.vista === "equipo" && estado.yo.rol !== "admin") estado.vista = "bandeja";
  cambiarVista(estado.vista);
  clearInterval(estado.temporizador);
  estado.temporizador = setInterval(refrescar, 15000);
}

function refrescar() {
  if (document.hidden) return;
  if (estado.vista === "bandeja") cargarBandeja(true);
  else actualizarContador();
}

// --- Navegación -------------------------------------------------------------

$$(".barra nav button").forEach((b) => b.addEventListener("click", () => cambiarVista(b.dataset.vista)));

function cambiarVista(vista) {
  estado.vista = vista;
  $$(".barra nav button").forEach((b) => b.classList.toggle("activa", b.dataset.vista === vista));
  $$(".vista").forEach((v) => { v.hidden = v.id !== `vista-${vista}`; });
  if (vista === "bandeja") cargarBandeja();
  if (vista === "agenda") cargarAgenda();
  if (vista === "equipo") { cargarEquipo(); cargarConsentimientosAdmin(); cargarRecursosAdmin(); }
  if (vista === "clientas") $("#buscar").focus();
}

async function cargarProfesionales() {
  try {
    estado.profesionales = await api("/profesionales");
  } catch { estado.profesionales = []; }
}

// --- Bandeja ----------------------------------------------------------------

$("#filtro-estado").addEventListener("change", () => cargarBandeja());
$("#filtro-canal").addEventListener("change", () => cargarBandeja());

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
  if (!estado.conversaciones.length) {
    ul.innerHTML = `<li class="vacio">No hay conversaciones.</li>`;
    return;
  }
  ul.innerHTML = estado.conversaciones.map((c) => `
    <li data-id="${c.id}" class="${c.id === estado.conversacion ? "elegida" : ""} ${c.pasada_al_equipo ? "pasada" : ""} ${c.olivia_atiende ? "olivia" : ""}"
        title="${c.pasada_al_equipo ? "OlivIA ha pasado este chat al equipo" : c.olivia_atiende ? "OlivIA está atendiendo este chat" : ""}">
      <div class="fila"><span class="nombre ${c.no_leidos ? "no-leidos" : ""}"><span class="asterisco ${c.clienta_id ? "es-clienta" : "no-clienta"}"
          title="${c.clienta_id ? "Clienta del centro" : "No es clienta (o no se sabe cuál de la ficha)"}">*</span> ${esc(c.nombre || "+" + c.contacto)}</span>
        <span class="hora">${hora(c.ultimo_mensaje_en)}</span></div>
      <div class="fila"><span class="extracto">${c.ultimo_mensaje ? esc((c.ultimo_mensaje.sentido === "saliente" ? "Tú: " : "") + c.ultimo_mensaje.texto) : ""}</span>
        <span><span class="canal ${c.canal}">${NOMBRE_CANAL[c.canal] || c.canal}</span>${c.no_leidos ? ` <span class="contador">${c.no_leidos}</span>` : ""}</span></div>
    </li>`).join("");
  $$("#conversaciones li[data-id]").forEach((li) => li.addEventListener("click", () => abrirConversacion(Number(li.dataset.id))));
}

async function abrirConversacion(id) {
  estado.conversacion = id;
  $("#vista-bandeja").classList.add("con-chat");
  pintarConversaciones();
  await cargarMensajes(id);
  const c = estado.conversaciones.find((x) => x.id === id);
  if (c?.no_leidos || c?.pasada_al_equipo) {
    await api(`/conversaciones/${id}/leida`, { method: "POST" });
    c.no_leidos = 0;
    c.pasada_al_equipo = false;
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
  } else if (!f.clienta_id) {
    caja.innerHTML = `<h3>${esc(c.nombre || "+" + c.contacto)}</h3>
      <p class="nota">Este número no está en ninguna ficha. Si es una clienta que escribe desde otro número, únela a su ficha:</p>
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
  const mensajes = await api(`/conversaciones/${id}/mensajes`);
  const chat = $("#chat");
  const abajo = silencioso ? $(".mensajes", chat) : null;
  const estabaAbajo = !abajo || abajo.scrollHeight - abajo.scrollTop - abajo.clientHeight < 40;
  const borrador = $("#texto-respuesta")?.value || "";
  let dia = "";
  const burbujas = mensajes.map((m) => {
    const d = m.creado.slice(0, 10);
    const separador = d !== dia ? `<div class="dia-separador">${fechaLarga(d)}</div>` : "";
    dia = d;
    const autor = m.sentido === "entrante" ? "" : m.autor === "asistente" ? "OlivIA" : (m.usuaria || "Equipo");
    return `${separador}<div class="mensaje ${m.sentido} ${m.autor}"><span class="texto">${esc(m.texto)}</span><span class="pie">${autor ? esc(autor) + " · " : ""}${new Date(m.creado).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}</span></div>`;
  }).join("");
  const ultimaEntrante = [...mensajes].reverse().find((m) => m.sentido === "entrante");
  const dentro24h = ultimaEntrante && Date.now() - new Date(ultimaEntrante.creado).getTime() < 24 * 3600 * 1000;
  let pie;
  if (c.canal !== "whatsapp") pie = `<div class="responder-aviso">Desde la app todavía solo se contesta por WhatsApp.</div>`;
  else if (!estado.yo.whatsapp_listo) pie = `<div class="responder-aviso">Contestar desde aquí se activa cuando WhatsApp esté conectado. Mientras, contesta desde el móvil del salón: se verá aquí.</div>`;
  else if (!dentro24h) pie = `<div class="responder-aviso">Han pasado más de 24 h desde su último mensaje. WhatsApp solo deja escribirle con una plantilla aprobada.</div>`;
  else pie = `<form class="responder" id="form-respuesta">
      <textarea id="texto-respuesta" rows="1" placeholder="Escribe la respuesta…" required></textarea>
      <button type="submit">Enviar</button></form>
      <p class="error" id="error-respuesta" role="alert" style="padding:0 1rem"></p>`;
  chat.innerHTML = `
    <div class="chat-cabecera">
      <button class="enlace volver" id="volver" aria-label="Volver">‹</button>
      <h2>${esc(c.nombre || "+" + c.contacto)} <span class="canal ${c.canal}">${NOMBRE_CANAL[c.canal] || c.canal}</span></h2>
      <button class="enlace" id="ver-ficha">Ficha</button>
      <button class="secundario" id="cerrar-conv">${c.estado === "cerrada" ? "Cerrada" : "Cerrar"}</button>
    </div>
    <div class="olivia-estado" id="olivia-estado" hidden></div>
    <div class="mensajes">${burbujas || `<p class="vacio">${c.canal === "telefono" ? "Las llamadas de este número están en su ficha." : "Sin mensajes."}</p>`}</div>${pie}`;
  const lista = $(".mensajes", chat);
  if (estabaAbajo) lista.scrollTop = lista.scrollHeight;
  else lista.scrollTop = abajo.scrollTop;
  const texto = $("#texto-respuesta");
  if (texto) {
    texto.value = borrador;
    texto.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#form-respuesta").requestSubmit(); }
    });
    $("#form-respuesta").addEventListener("submit", (e) => { e.preventDefault(); enviarRespuesta(id); });
  }
  $("#volver").addEventListener("click", () => {
    $("#vista-bandeja").classList.remove("con-chat", "con-ficha");
    estado.conversacion = null;
    pintarConversaciones();
  });
  $("#ver-ficha").addEventListener("click", () => $("#vista-bandeja").classList.toggle("con-ficha"));
  if (c.canal === "whatsapp") pintarOlivia(id);
  $("#cerrar-conv").addEventListener("click", async () => {
    await api(`/conversaciones/${id}/leida?cerrar=true`, { method: "POST" });
    cargarBandeja();
  });
}

// OlivIA en este chat: si está contestando o en pausa, y el botón para cambiarlo
async function pintarOlivia(id, datos = null, _ = true) {
  const caja = $("#olivia-estado");
  if (!caja) return;
  if (!datos && estado.olivia?.id === id) pintarOlivia(id, estado.olivia.datos, false); // sin parpadeo al refrescar
  if (!datos) { try { datos = await api(`/conversaciones/${id}/asistente`); } catch { return; } }
  estado.olivia = { id, datos };
  if (estado.conversacion !== id || !datos.disponible) { caja.hidden = true; return; }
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
      pintarOlivia(id, r);
    } catch (err) {
      alert(err.message);
      e.target.disabled = false;
    }
  });
}

async function enviarRespuesta(id) {
  const texto = $("#texto-respuesta");
  const boton = $("#form-respuesta button");
  if (!texto.value.trim()) return;
  boton.disabled = true;
  try {
    await api(`/conversaciones/${id}/responder`, { method: "POST", body: JSON.stringify({ texto: texto.value }) });
    texto.value = "";
    await cargarMensajes(id);
  } catch (err) {
    $("#error-respuesta").textContent = err.message;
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
      <dt>Citas hechas</dt><dd>${c.total_citas_realizadas}</dd>
      <dt>Gastado</dt><dd>${euros(c.importe_ventas)}</dd>
      <dt>Última cita</dt><dd>${esc(c.fecha_ultima_cita || "—")}</dd>
      <dt>Avisos SMS</dt><dd>${c.acepta_sms ? "Sí" : "No"}</dd>
    </dl>
    ${c.notas ? `<h4>Notas</h4><div class="notas">${esc(c.notas)}</div>` : ""}
    ${estado.yo.ve_salud ? `<h4>Datos de salud</h4><div class="privado"><button class="secundario ver-privado">Ver información clínica y DNI</button>
      <p class="nota">Queda registrado quién lo consulta.</p></div>` : ""}
    <h4>Consentimientos</h4><div class="consentimientos"><p class="nota">Cargando…</p></div>
    <div class="bloque-salud" hidden><h4>Casillas de salud</h4><div class="condiciones"></div></div>
    ${f.tareas_pendientes.length ? `<h4>Pendiente</h4>${f.tareas_pendientes.map((t) => `<div class="cita-linea">${esc(t.titulo)}</div>`).join("")}` : ""}
    <h4>Próximas citas</h4>${f.proximas_citas.map(linea).join("") || '<p class="nota">Ninguna.</p>'}
    <h4>Últimas citas</h4>${f.ultimas_citas.map(linea).join("") || '<p class="nota">Ninguna.</p>'}
    ${f.ventas?.length ? `<h4>Últimas ventas</h4>${f.ventas.map((v) => `<div class="cita-linea"><b>${new Date(v.fecha).toLocaleDateString("es-ES")}</b> · ${euros(v.total)}
      <div class="estado">${esc(v.conceptos.join(", "))}</div></div>`).join("")}` : ""}
    ${f.llamadas.length ? `<h4>Llamadas</h4>${f.llamadas.map((l) => `<div class="cita-linea">${hora(l.inicio)} · ${l.sentido} · ${l.estado}</div>`).join("")}` : ""}`;
  cargarSalud(clientaId, c, destino);
  const boton = destino.querySelector(".ver-privado");
  if (boton) boton.addEventListener("click", async () => {
    const caja = boton.parentElement;
    try {
      const p = await api(`/clientas/${clientaId}/privado`);
      const clinica = p.informacion_clinica == null ? "" : typeof p.informacion_clinica === "string"
        ? p.informacion_clinica : JSON.stringify(p.informacion_clinica, null, 1);
      caja.innerHTML = `<dl><dt>DNI</dt><dd>${esc(p.dni || "—")}</dd></dl>
        <div class="notas">${esc(clinica || (p.leido_de_koibox ? "Sin información clínica." : "Aún no se ha copiado de Koibox."))}</div>`;
    } catch (err) {
      caja.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    }
  });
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
    <p class="nota">${datos.condiciones_actualizadas ? "Actualizado el " + new Date(datos.condiciones_actualizadas).toLocaleDateString("es-ES") + ". " : "Sin rellenar. "}La clienta las marca al firmar un consentimiento. Queda registrado quién las ve o cambia.</p>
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

// --- Agenda -----------------------------------------------------------------

const HORA_INICIO = 9, HORA_FIN = 21, PX_HORA = 64;

$("#dia").addEventListener("change", (e) => { estado.dia = e.target.value || hoyISO(); cargarAgenda(); });
$("#dia-anterior").addEventListener("click", () => moverDia(-1));
$("#dia-siguiente").addEventListener("click", () => moverDia(1));
$("#hoy").addEventListener("click", () => { estado.dia = hoyISO(); cargarAgenda(); });
$("#agrupar").value = estado.agrupar;
$("#agrupar").addEventListener("change", (e) => {
  estado.agrupar = e.target.value;
  localStorage.setItem("olivia-agrupar", estado.agrupar);
  cargarAgenda();
});

function moverDia(n) {
  const d = new Date(estado.dia + "T12:00:00");
  d.setDate(d.getDate() + n);
  estado.dia = d.toISOString().slice(0, 10);
  cargarAgenda();
}

function minutos(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

async function cargarAgenda() {
  $("#dia").value = estado.dia;
  const rejilla = $("#agenda");
  let citas;
  try {
    citas = await api(`/citas?desde=${estado.dia}`);
  } catch (err) {
    rejilla.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  const columnas = new Map();
  if (estado.agrupar === "recurso") {
    if (!estado.recursos) {
      try { estado.recursos = await api("/recursos"); } catch { estado.recursos = []; }
    }
    for (const r of estado.recursos.filter((x) => x.activo)) columnas.set(r.nombre, []);
    for (const c of citas) {
      for (const clave of (c.recursos.length ? c.recursos : ["Sin cabina"])) {
        if (!columnas.has(clave)) columnas.set(clave, []);
        columnas.get(clave).push(c);
      }
    }
  } else {
    for (const p of estado.profesionales.filter((x) => x.activa)) columnas.set(p.nombre, []);
    for (const c of citas) {
      const clave = c.profesional || "Sin asignar";
      if (!columnas.has(clave)) columnas.set(clave, []);
      columnas.get(clave).push(c);
    }
  }
  // Solo las columnas con citas o profesionales con agenda
  const alto = (HORA_FIN - HORA_INICIO) * PX_HORA;
  const horas = Array.from({ length: HORA_FIN - HORA_INICIO }, (_, i) =>
    `<div class="hora-linea" style="top:${i * PX_HORA}px">${String(HORA_INICIO + i).padStart(2, "0")}:00</div>`).join("");
  const conCitas = [...columnas.entries()].filter(([, lista]) => lista.length);
  if (!conCitas.length) {
    rejilla.innerHTML = `<p class="vacio">No hay citas este día.</p>`;
    return;
  }
  rejilla.innerHTML = conCitas.map(([nombre, lista]) => `
    <div class="columna"><h3>${esc(nombre)} <small class="nota">${lista.length}</small></h3>
      <div class="columna-cuerpo" style="height:${alto}px">${horas}
        ${lista.filter((c) => c.hora_inicio).map((c) => {
          const ini = Math.max(minutos(c.hora_inicio), HORA_INICIO * 60);
          const fin = c.hora_fin ? minutos(c.hora_fin) : ini + 30;
          const top = ((ini - HORA_INICIO * 60) / 60) * PX_HORA;
          const h = Math.max(((fin - ini) / 60) * PX_HORA - 2, 20);
          const anulada = /anulad|perdid/i.test(c.estado || "");
          const a = c.avisos;
          const clase = a?.recursos_ocupados?.length ? "recurso-ocupado" : a?.consentimientos_pendientes?.length ? "sin-firma" : "";
          const marca = (a?.recursos_ocupados?.length ? "⛔ " : "") + (a?.consentimientos_pendientes?.length ? "✍ " : "");
          const avisoTexto = a ? [a.recursos_ocupados?.length ? "Ocupado a la vez por otra cita: " + a.recursos_ocupados.join(", ") : "",
            a.consentimientos_pendientes?.length ? "Sin firmar: " + a.consentimientos_pendientes.join(", ") : ""].filter(Boolean).join(" · ") : "";
          const otra = estado.agrupar === "recurso" ? (c.profesional || "") : c.recursos.join(", ");
          return `<div class="cita-bloque ${anulada ? "anulada" : ""} ${clase}" style="top:${top}px;height:${h}px"
              data-clienta="${c.clienta_id ?? ""}" title="${esc(`${c.hora_inicio}–${c.hora_fin || ""} ${c.clienta || ""} · ${c.servicios.join(", ")}${c.recursos.length ? " · " + c.recursos.join(", ") : ""} · ${c.profesional || ""} · ${c.estado || ""}${avisoTexto ? " · " + avisoTexto : ""}`)}">
              <b>${marca}${c.hora_inicio} ${esc(c.clienta || c.titulo || "")}</b>${esc(c.servicios.join(", "))}${otra ? `<small>${esc(otra)}</small>` : ""}</div>`;
        }).join("")}
      </div></div>`).join("");
  $$(".cita-bloque[data-clienta]").forEach((b) => b.addEventListener("click", () => {
    if (!b.dataset.clienta) return;
    cambiarVista("clientas");
    cargarFicha(Number(b.dataset.clienta), $("#ficha-clientas"));
  }));
}

// --- Clientas ---------------------------------------------------------------

let esperaBusqueda;
$("#buscar").addEventListener("input", (e) => {
  clearTimeout(esperaBusqueda);
  const q = e.target.value.trim();
  if (q.length < 2) { $("#resultados").innerHTML = ""; return; }
  esperaBusqueda = setTimeout(async () => {
    try {
      const lista = await api(`/clientas?q=${encodeURIComponent(q)}`);
      $("#resultados").innerHTML = lista.map((c) => `<li data-id="${c.id}">${esc(c.nombre)}
          <br><small>${esc(c.movil || "")} ${c.fecha_ultima_cita ? "· última cita " + esc(c.fecha_ultima_cita) : ""}</small></li>`).join("")
        || `<li class="vacio">Sin resultados.</li>`;
      $$("#resultados li[data-id]").forEach((li) => li.addEventListener("click", () => {
        $$("#resultados li").forEach((x) => x.classList.toggle("elegida", x === li));
        cargarFicha(Number(li.dataset.id), $("#ficha-clientas"));
      }));
    } catch (err) {
      $("#resultados").innerHTML = `<li class="error">${esc(err.message)}</li>`;
    }
  }, 250);
});

// --- Equipo (administración) -----------------------------------------------

async function cargarEquipo() {
  const select = $("#sel-profesional");
  select.innerHTML = `<option value="">Ninguna</option>` +
    estado.profesionales.map((p) => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("");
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
      <td>${esc(u.nombre)}</td><td>${esc(u.usuario)}</td><td>${u.rol === "admin" ? "Administración" : "Empleada"}</td>
      <td>${esc(nombreProf(u.profesional_id))}</td>
      <td><button class="secundario" data-salud="${u.id}" data-valor="${!u.ve_datos_salud}">${u.ve_datos_salud ? "Sí, quitar" : "No, dar"}</button></td>
      <td>${u.ultimo_acceso ? hora(u.ultimo_acceso) : "Nunca"}</td>
      <td><button class="secundario" data-clave="${u.id}">Nueva clave</button>
          <button class="secundario" data-activa="${u.id}" data-valor="${!u.activa}">${u.activa ? "Dar de baja" : "Reactivar"}</button></td>
    </tr>`).join("") || `<tr><td colspan="7" class="nota">Aún no hay cuentas. Crea la tuya primero, como administración.</td></tr>`;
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
async function cargarServicios() {
  if (!servicios) servicios = await api("/servicios");
  return servicios;
}

async function cargarConsentimientosAdmin() {
  const caja = $("#plantillas");
  let lista;
  try {
    [lista] = await Promise.all([api("/consentimientos"), cargarServicios()]);
  } catch (err) {
    caja.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  caja.innerHTML = lista.map((p) => `
    <div class="plantilla ${p.activa ? "" : "inactiva"}">
      <div><b>${esc(p.nombre)}</b> <small class="nota">v${p.version}${p.activa ? "" : " · desactivado"}</small><br>
        <small class="nota">${p.servicios.length ? esc(p.servicios.map((s) => s.nombre).join(", ")) : "Sin servicios asignados"}</small></div>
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
  f.scrollIntoView({ behavior: "smooth" });
}

$("#nueva-plantilla").addEventListener("click", () => editarPlantilla(null));
$("#cancelar-plantilla").addEventListener("click", () => { $("#form-plantilla").hidden = true; });
$("#form-plantilla").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const datos = { nombre: f.nombre.value.trim(), texto: f.texto.value, pide_cuestionario: f.pide_cuestionario.checked, servicio_ids: elegidosPlantilla() };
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
      ${r.de_koibox ? `<small class="nota">Se cambia en Koibox</small>` : `<button class="secundario" data-recurso="${r.id}">Editar</button>`}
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
  $(".buscar-servicio", f).value = "";
  $("#error-recurso").textContent = "";
  elegidosRecurso = selectorServicios(f, r ? r.servicios.map((s) => s.id) : []);
  f.scrollIntoView({ behavior: "smooth" });
}

$("#nuevo-recurso").addEventListener("click", () => editarRecurso(null));
$("#cancelar-recurso").addEventListener("click", () => { $("#form-recurso").hidden = true; });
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
      ${d.recientes_omitidas} recientes o futuras (llegan solas), ${d.omitidas} sin fecha o sin clienta.
      ${d.clientas_nuevas ? `<br>${d.clientas_nuevas} clientas que no estaban se han creado.` : ""}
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
      ${d.ya_estaban} ya estaban. ${d.devoluciones} devoluciones. ${d.sin_clienta ? `${d.sin_clienta} tickets sin clienta reconocida (se guarda el nombre).` : ""}`;
    e.target.reset();
  } catch (err) {
    salida.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  } finally {
    boton.disabled = false;
  }
});

// Copia completa de Koibox en JSON: se sube y se importa en segundo plano
const NOMBRES_JSON = { clientas: "clientas", citas: "citas", ventas: "ventas" };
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

$("#form-usuaria").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const datos = Object.fromEntries(f);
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
