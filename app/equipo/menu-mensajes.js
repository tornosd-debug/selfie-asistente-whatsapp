// Menú de cada mensaje del Chat (botón derecho, pulsación larga o la flechita ⌄), como en WhatsApp.
// Qué llega de verdad a la clienta: citar y reaccionar sí (API de Meta); borrar y editar NO (Meta no lo permite
// en mensajes ya enviados), así que solo cambian lo que se ve en OlivIA y el menú lo dice.

const EMOJIS_REACCION = ["👍", "❤️", "😂", "😮", "😢", "🙏"];
let _menuAbierto = null;

function textoPlano(m) {
  return (m.texto || "").replace(/ · Audio: https:\/\/\S+/, "");
}

function avisoMenu(texto, error = false) {
  const d = document.createElement("div");
  d.className = "aviso-flotante" + (error ? " error" : "");
  d.setAttribute("role", "status");
  d.textContent = texto;
  document.body.append(d);
  setTimeout(() => d.remove(), 4200);
}

async function copiarTexto(texto) {
  try {
    await navigator.clipboard.writeText(texto);
  } catch {
    const t = document.createElement("textarea");
    t.value = texto;
    t.style.cssText = "position:fixed;opacity:0";
    document.body.append(t);
    t.select();
    document.execCommand("copy");
    t.remove();
  }
  avisoMenu("Copiado");
}

function cerrarMenu() {
  _menuAbierto?.remove();
  _menuAbierto = null;
}

function ponerMenu(html, x, y) {
  cerrarMenu();
  const el = document.createElement("div");
  el.className = "menu-contextual";
  el.setAttribute("role", "menu");
  el.innerHTML = html;
  el.style.visibility = "hidden";
  document.body.append(el);
  const r = el.getBoundingClientRect();
  el.style.left = Math.max(6, Math.min(x, window.innerWidth - r.width - 6)) + "px";
  el.style.top = Math.max(6, Math.min(y, window.innerHeight - r.height - 6)) + "px";
  el.style.visibility = "";
  _menuAbierto = el;
  return el;
}

// Ventana sencilla para editar, reenviar o ver la información
function ventanaMenu(titulo, cuerpo) {
  const fondo = document.createElement("div");
  fondo.className = "ventana-menu-fondo";
  fondo.innerHTML = `<div class="ventana-menu" role="dialog" aria-label="${esc(titulo)}"><h3>${esc(titulo)}</h3><div class="cuerpo">${cuerpo}</div></div>`;
  document.body.append(fondo);
  const cerrar = () => fondo.remove();
  fondo.addEventListener("click", (e) => { if (e.target === fondo) cerrar(); });
  return { fondo, cerrar, cuerpo: $(".cuerpo", fondo) };
}

async function refrescarChat(chatId) {
  estado.firmaChat = "";
  await cargarMensajes(chatId);
  cargarBandeja(true);
}

function citaBarra(c, mensajes) {
  const m = estado.citando?.[c.id];
  if (!m) return "";
  const quien = m.sentido === "entrante" ? (c.nombre || "la clienta") : (m.usuaria || (m.autor === "asistente" ? "OlivIA" : "el equipo"));
  return `<div class="citando"><div><b>Respondiendo a ${esc(quien)}</b><span>${esc(textoPlano(m).slice(0, 160))}</span></div><button type="button" class="enlace" id="quitar-cita" aria-label="Quitar la cita">✕</button></div>`;
}

function abrirMenuMensaje(m, ctx, x, y, seleccion) {
  const { chatId, c, puedeResponder } = ctx;
  const esMio = m.sentido === "saliente" && (m.autor === "equipo" || m.autor === "asistente");
  const esAdmin = estado.yo.rol === "admin";
  const reacciones = m.autor === "sistema" ? "" : `<div class="reacciones">${EMOJIS_REACCION.map((e) =>
    `<button type="button" data-emoji="${e}" class="${m.reaccion === e ? "activa" : ""}" aria-label="Reaccionar con ${e}">${e}</button>`).join("")}${m.reaccion ? `<button type="button" data-emoji="" class="quitar" title="Quitar reacción">✕</button>` : ""}</div>`;
  const op = (id, texto, nota = "", peligro = false) =>
    `<button type="button" role="menuitem" data-op="${id}" class="${peligro ? "peligro" : ""}">${texto}${nota ? `<small>${nota}</small>` : ""}</button>`;
  const menu = ponerMenu(`${reacciones}
    ${puedeResponder ? op("responder", "↩ Responder", "cita este mensaje") : ""}
    ${op("copiar", seleccion ? "⧉ Copiar selección" : "⧉ Copiar")}
    ${op("reenviar", "➦ Reenviar…", "a otro chat")}
    ${op("destacar", m.destacado ? "☆ Quitar destacado" : "⭐ Destacar")}
    ${esMio ? op("editar", "✎ Editar", "solo en OlivIA: la clienta seguirá viendo el original") : ""}
    ${op("info", "ⓘ Información")}
    ${esAdmin ? op("borrar", "🗑 Borrar", "solo en OlivIA: en el móvil de la clienta se queda", true) : ""}`, x, y);

  menu.addEventListener("click", async (e) => {
    const emoji = e.target.closest("[data-emoji]");
    const boton = e.target.closest("[data-op]");
    if (emoji) {
      cerrarMenu();
      const nuevo = emoji.dataset.emoji === m.reaccion ? "" : emoji.dataset.emoji;
      try {
        const r = await api(`/mensajes/${m.id}/reaccion`, { method: "POST", body: JSON.stringify({ emoji: nuevo }) });
        if (!r.enviada) avisoMenu(r.aviso || "Reacción guardada solo en OlivIA", true);
        await refrescarChat(chatId);
      } catch (err) { avisoMenu(err.message, true); }
      return;
    }
    if (!boton) return;
    cerrarMenu();
    const op = boton.dataset.op;
    try {
      if (op === "copiar") await copiarTexto(seleccion || textoPlano(m));
      else if (op === "responder") {
        (estado.citando ||= {})[chatId] = m;
        estado.firmaChat = "";
        await cargarMensajes(chatId);
        $("#texto-respuesta")?.focus();
      } else if (op === "destacar") {
        await api(`/mensajes/${m.id}`, { method: "PATCH", body: JSON.stringify({ destacado: !m.destacado }) });
        await refrescarChat(chatId);
      } else if (op === "editar") editarMensaje(m, chatId);
      else if (op === "reenviar") reenviarMensaje(m);
      else if (op === "info") infoMensaje(m, c);
      else if (op === "borrar") {
        if (!confirm("¿Borrar este mensaje de OlivIA?\n\nEn el móvil de la clienta SE QUEDA: WhatsApp no deja borrar mensajes ya enviados.\nNo se puede deshacer.")) return;
        await api(`/mensajes/${m.id}`, { method: "DELETE" });
        await refrescarChat(chatId);
      }
    } catch (err) { avisoMenu(err.message, true); }
  });
}

function editarMensaje(m, chatId) {
  const v = ventanaMenu("Editar mensaje", `<p class="nota">Solo cambia lo que se ve en OlivIA. La clienta seguirá viendo el mensaje original: WhatsApp no deja editar mensajes ya enviados.</p>
    <textarea rows="5" maxlength="4000">${esc(m.texto)}</textarea><p class="error" role="alert"></p>
    <div class="acciones"><button type="button" class="secundario" data-x>Cancelar</button><button type="button" data-ok>Guardar</button></div>`);
  const area = $("textarea", v.fondo);
  area.focus();
  $("[data-x]", v.fondo).addEventListener("click", v.cerrar);
  $("[data-ok]", v.fondo).addEventListener("click", async () => {
    try {
      await api(`/mensajes/${m.id}`, { method: "PATCH", body: JSON.stringify({ texto: area.value }) });
      v.cerrar();
      await refrescarChat(estado.conversacion);
    } catch (err) { $(".error", v.fondo).textContent = err.message; }
  });
}

function reenviarMensaje(m) {
  const v = ventanaMenu("Reenviar a…", `<input type="search" placeholder="Buscar chat" autocomplete="off"><ul class="lista-reenviar"></ul>
    <p class="nota">Sale como mensaje nuevo del equipo, por WhatsApp o Instagram, y OlivIA se pausa en ese chat. Solo si ha escrito ella en las últimas 24 h.</p><p class="error" role="alert"></p>`);
  const pintar = (q = "") => {
    const lista = estado.conversaciones.filter((x) => (x.hermanas || [{ canal: x.canal }]).some((h) => h.canal === "whatsapp" || h.canal === "instagram")
      && (x.nombre || x.contacto || "").toLowerCase().includes(q.toLowerCase())).slice(0, 40);
    $(".lista-reenviar", v.fondo).innerHTML = lista.map((x) => `<li data-id="${x.id}">${esc(x.nombre || "+" + x.contacto)}</li>`).join("") || `<li class="vacio">Sin resultados.</li>`;
  };
  pintar();
  $("input", v.fondo).addEventListener("input", (e) => pintar(e.target.value));
  $(".lista-reenviar", v.fondo).addEventListener("click", async (e) => {
    const li = e.target.closest("li[data-id]");
    if (!li) return;
    const destino = estado.conversaciones.find((x) => x.id === Number(li.dataset.id));
    const canal = (destino.hermanas || [destino]).find((h) => h.canal === "whatsapp") || (destino.hermanas || [destino]).find((h) => h.canal === "instagram");
    try {
      await api(`/conversaciones/${canal.id ?? destino.id}/responder`, { method: "POST", body: JSON.stringify({ texto: textoPlano(m) }) });
      v.cerrar();
      avisoMenu(`Reenviado a ${destino.nombre || "+" + destino.contacto}`);
      cargarBandeja(true);
    } catch (err) { $(".error", v.fondo).textContent = err.message; }
  });
}

function infoMensaje(m, c) {
  const quien = m.sentido === "entrante" ? (c.nombre || "La clienta") : m.autor === "asistente" ? "OlivIA" : (m.usuaria || "El equipo");
  const entrega = { enviado: "Enviado ✓", entregado: "Entregado ✓✓", leido: "Leído ✓✓ (azul)", fallido: "No se pudo entregar ⚠" }[m.estado];
  const filas = [
    ["De", quien], ["Fecha", new Date(m.creado).toLocaleString("es-ES", { dateStyle: "full", timeStyle: "short" })],
    ["Canal", NOMBRE_CANAL[m.canal] || m.canal || "WhatsApp"],
    ...(m.sentido === "saliente" ? [["Entrega", entrega || "Sin información de Meta"]] : []),
    ...(m.reaccion ? [["Tu reacción", m.reaccion]] : []), ...(m.destacado ? [["Destacado", "Sí"]] : []),
    ...(m.editado ? [["Editado", "Sí, solo en OlivIA (la clienta ve el original)"]] : []),
  ];
  ventanaMenu("Información del mensaje", `<dl class="info-mensaje">${filas.map(([a, b]) => `<dt>${esc(a)}</dt><dd>${esc(b)}</dd>`).join("")}</dl>`);
}

// Engancha el menú a los mensajes del chat recién pintado
function prepararMenuMensajes(chat, ctx) {
  const lista = $(".mensajes", chat);
  if (!lista) return;
  const mapa = new Map(ctx.mensajes.map((m) => [m.id, m]));
  const dame = (el) => { const b = el.closest?.(".mensaje[data-mid]"); return b ? { b, m: mapa.get(Number(b.dataset.mid)) } : null; };
  const seleccionEn = (b) => {
    const s = window.getSelection();
    return s && !s.isCollapsed && b.contains(s.anchorNode) ? s.toString() : "";
  };
  lista.addEventListener("contextmenu", (e) => {
    const x = dame(e.target);
    if (!x?.m || e.target.closest("audio")) return;
    e.preventDefault();
    abrirMenuMensaje(x.m, { ...ctx, c: ctx.c }, e.clientX, e.clientY, seleccionEn(x.b));
  });
  lista.addEventListener("click", (e) => {
    const flecha = e.target.closest(".mmenu");
    if (flecha) {
      const x = dame(flecha);
      const r = flecha.getBoundingClientRect();
      if (x?.m) abrirMenuMensaje(x.m, ctx, r.left - 150, r.bottom + 4, "");
      e.stopPropagation();
      return;
    }
    const ir = e.target.closest(".cita-msg[data-ir]");
    if (ir) {
      const dest = lista.querySelector(`.mensaje[data-mid="${ir.dataset.ir}"]`);
      if (dest) { dest.scrollIntoView({ block: "center", behavior: "smooth" }); dest.classList.add("resalta"); setTimeout(() => dest.classList.remove("resalta"), 1400); }
      else avisoMenu("Ese mensaje ya no está en este chat", true);
    }
  });
  // Pulsación larga en el móvil
  let reloj = null, inicio = null;
  lista.addEventListener("touchstart", (e) => {
    const x = dame(e.target);
    if (!x?.m || e.touches.length !== 1 || e.target.closest("audio,.cita-msg")) return;
    const t = e.touches[0];
    inicio = { x: t.clientX, y: t.clientY };
    reloj = setTimeout(() => { reloj = null; navigator.vibrate?.(15); abrirMenuMensaje(x.m, ctx, inicio.x, inicio.y, seleccionEn(x.b)); }, 480);
  }, { passive: true });
  const anular = () => { clearTimeout(reloj); reloj = null; };
  lista.addEventListener("touchmove", (e) => {
    const t = e.touches[0];
    if (reloj && (Math.abs(t.clientX - inicio.x) > 8 || Math.abs(t.clientY - inicio.y) > 8)) anular();
  }, { passive: true });
  lista.addEventListener("touchend", anular);
  lista.addEventListener("touchcancel", anular);

  $("#quitar-cita")?.addEventListener("click", async () => {
    delete estado.citando[ctx.chatId];
    estado.firmaChat = "";
    await cargarMensajes(ctx.chatId);
    $("#texto-respuesta")?.focus();
  });
  prepararMenuCaja($("#texto-respuesta"));
}

// Botón derecho en la caja de escribir: cortar, copiar, pegar y seleccionar todo (en el móvil se deja el menú del sistema)
function prepararMenuCaja(area) {
  if (!area || !window.matchMedia("(pointer: fine)").matches) return;
  area.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    const hay = area.selectionStart !== area.selectionEnd;
    const op = (id, texto, activo = true) => `<button type="button" role="menuitem" data-caja="${id}" ${activo ? "" : "disabled"}>${texto}</button>`;
    const menu = ponerMenu(`${op("cortar", "Cortar", hay)}${op("copiar", "Copiar", hay)}${op("pegar", "Pegar")}${op("todo", "Seleccionar todo", !!area.value)}`, e.clientX, e.clientY);
    menu.addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-caja]");
      if (!b) return;
      cerrarMenu();
      const sel = area.value.slice(area.selectionStart, area.selectionEnd);
      area.focus();
      if (b.dataset.caja === "copiar") await copiarTexto(sel);
      else if (b.dataset.caja === "cortar") { await copiarTexto(sel); area.setRangeText("", area.selectionStart, area.selectionEnd, "end"); }
      else if (b.dataset.caja === "todo") area.select();
      else if (b.dataset.caja === "pegar") {
        try {
          const t = await navigator.clipboard.readText();
          area.setRangeText(t, area.selectionStart, area.selectionEnd, "end");
        } catch { avisoMenu("El navegador no deja pegar desde el menú: usa Ctrl+V", true); }
      }
      area.dispatchEvent(new Event("input"));
    });
  });
}

document.addEventListener("click", (e) => { if (_menuAbierto && !_menuAbierto.contains(e.target)) cerrarMenu(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { cerrarMenu(); document.querySelector(".ventana-menu-fondo")?.remove(); } });
window.addEventListener("scroll", cerrarMenu, true);
window.addEventListener("resize", cerrarMenu);
