// Marketing: embudo, reseñas de Google, cumpleaños, tarjetas regalo, Instagram, página web y app de clientes.
// Nada se envía solo: el botón verde abre WhatsApp con el texto escrito y lo manda la persona (gratis).
"use strict";

const mk = { pestana: "inicio", resumen: null, ajustes: null, tarjeta: null };
const MK_PESTANAS = [
  ["inicio", "Resumen"], ["campanas", "Campañas"], ["estados", "Estados WhatsApp"], ["embudo", "Embudo", true], ["resenas", "Reseñas Google"], ["cumple", "Cumpleaños"],
  ["tarjetas", "Tarjeta regalo"], ["instagram", "Instagram"], ["web", "Página web"], ["reservas", "Reservas"], ["app", "App clientes"], ["fondos", "Fondos", true],
];

(function montarMarketing() {
  const b = document.createElement("button");
  b.dataset.vista = "marketing";
  b.textContent = "Marketing";
  b.addEventListener("click", () => irA("marketing"));
  $(".barra nav").insertBefore(b, $("#nav-equipo"));
  $("#app").insertAdjacentHTML("beforeend", `
    <section id="vista-marketing" class="vista modulo marketing" hidden>
      <div class="modulo-cabecera"><h2>Marketing</h2></div>
      <div class="pestanas mk-pestanas">${MK_PESTANAS.map(([id, txt, admin]) =>
        `<button class="secundario" data-mk="${id}" ${admin ? "data-admin" : ""}>${txt}</button>`).join("")}</div>
      <div id="mk-cuerpo" class="modulo-cuerpo"></div>
    </section>`);
  CARGAR_VISTA.marketing = () => {
    $$("#vista-marketing [data-admin]").forEach((x) => { x.hidden = !esAdminMk(); });
    pestanaMk(mk.pestana);
  };
  $$("#vista-marketing [data-mk]").forEach((x) => x.addEventListener("click", () => pestanaMk(x.dataset.mk)));
})();

function esAdminMk() { return tienePermiso("marketing_gestion"); }

function pestanaMk(id) {
  mk.pestana = id;
  $$("#vista-marketing [data-mk]").forEach((x) => x.classList.toggle("activa", x.dataset.mk === id));
  const caja = $("#mk-cuerpo");
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  ({ inicio: mkInicio, campanas: mkCampanas, estados: mkEstados, embudo: mkEmbudo, resenas: mkResenas, cumple: mkCumple, tarjetas: mkTarjetas,
    instagram: mkInstagram, web: mkWeb, reservas: mkReservas, app: mkApp, fondos: mkFondos }[id] || mkInicio)(caja);
}

function rellenarTexto(plantilla, datos) {
  return String(plantilla || "").replace(/\{(\w+)\}/g, (_, k) => datos[k] ?? "").replace(/\s+/g, " ").trim();
}

// --- Resumen ------------------------------------------------------------------------

async function mkInicio(caja) {
  let r;
  try { r = await api("/marketing/resumen"); } catch (err) { return error(caja, err); }
  mk.resumen = r;
  const ig = r.conversaciones?.instagram || 0;
  const tarjetas = [
    ["campanas", "Campañas", "listo", "Calendario con lo que conviene anunciar y los anuncios ya hechos."],
    ["estados", "Estados WhatsApp", "listo", "Crea la imagen o el vídeo del estado y compártelo desde el móvil."],
    ["embudo", "Embudo", "listo", "Del primer mensaje a la cita, y de cliente nuevo a cliente fiel.", true],
    ["resenas", "Reseñas Google", r.enlace_resenas ? "listo" : "falta",
      r.enlace_resenas ? `${r.resenas_pedidas_30_dias} pedidas en 30 días.` : "Falta pegar el enlace de reseñas de Google."],
    ["cumple", "Cumpleaños", "listo", "Felicitación por WhatsApp con el botón verde."],
    ["tarjetas", "Tarjeta regalo", "listo", r.tarjetas_vivas ? `${r.tarjetas_vivas} activas · ${euros(r.saldo_tarjetas)} por gastar.` : "Código, saldo y canjes. Venta online: falta el TPV."],
    ["instagram", "Instagram", ig ? "listo" : "cuenta", ig ? `${ig} conversaciones en el Chat.` : "Falta conectar la cuenta de Instagram a Meta."],
    ["web", "Página web", "listo", "Web nueva publicada. Falta apuntar el dominio selfie-beauty.com. Idiomas: español, inglés y francés."],
    ["reservas", "Reservas", "listo", "Textos de la reserva online y de Mis citas en español, inglés y francés."],
    ["fondos", "Fondos de temporada", "listo", "Calendario de adornos y fondos por fechas: Navidad, Feria, verano…", true],
    ["app", "App clientes", "listo", "Instalable en el móvil, con puntos y amigas."],
  ].filter((t) => !t[4] || esAdminMk());
  const ICONO = { campanas: "📅", estados: "📱", embudo: "🔻", resenas: "⭐", cumple: "🎂", tarjetas: "🎁", instagram: "📸", web: "🌐", reservas: "🗓️", fondos: "🎄", app: "📲" };
  const ETQ = { listo: "Listo", falta: "Falta un dato", cuenta: "Necesita tu cuenta", pendiente: "Más adelante" };
  caja.innerHTML = `<div class="mk-tarjetas">${tarjetas.map(([id, titulo, est, texto]) => `
    <button class="mk-tarjeta mk-fondo mk-f-${id}" data-ir="${id}"><span class="cfg-icono" aria-hidden="true">${ICONO[id] || "✨"}</span><span class="mk-estado mk-${est}">${ETQ[est]}</span>
      <b>${titulo}</b><span>${esc(texto)}</span></button>`).join("")}</div>`;
  $$(".mk-tarjeta", caja).forEach((x) => x.addEventListener("click", () => pestanaMk(x.dataset.ir)));
}

// --- Embudo -------------------------------------------------------------------------

async function mkEmbudo(caja, desde = "", hasta = "") {
  let d;
  try { d = await api(`/marketing/embudo?${new URLSearchParams({ ...(desde && { desde }), ...(hasta && { hasta }) })}`); } catch (err) { return error(caja, err); }
  const barras = (pasos) => {
    const max = Math.max(1, pasos[0].n);
    return `<div class="mk-embudo">${pasos.map((p) => `<div class="mk-paso">
      <span class="mk-paso-nombre">${esc(p.paso)}</span>
      <span class="mk-barra"><span style="width:${Math.max(2, 100 * p.n / max)}%"></span></span>
      <b>${numero(p.n)}</b><span class="mk-pct">${p.pct != null ? p.pct + " %" : ""}</span></div>`).join("")}</div>`;
  };
  const canales = Object.entries(d.chat_por_canal);
  caja.innerHTML = `
    <form class="cl-filtros mk-fechas"><label>Desde <input type="date" name="desde" value="${d.desde}"></label>
      <label>Hasta <input type="date" name="hasta" value="${d.hasta}"></label>
      <div class="cl-filtros-botones"><button type="submit">Ver</button></div></form>
    <h3>Del chat a la cita</h3>
    ${barras(d.chat)}
    <p class="nota">Cuenta las conversaciones que empezaron en estas fechas. «Cogieron cita» es una cita no anulada en los ${d.dias_chat_a_cita} días siguientes. El % es sobre el paso anterior.</p>
    ${canales.length ? `<table class="tabla"><thead><tr><th>Canal</th><th>Escribieron</th><th>Con ficha</th><th>Cita</th><th>Vinieron</th></tr></thead><tbody>
      ${canales.map(([c, x]) => `<tr><td>${esc(NOMBRE_CANAL[c] || c)}</td><td>${x.empezaron}</td><td>${x.con_ficha}</td><td>${x.con_cita}</td><td>${x.vinieron}</td></tr>`).join("")}</tbody></table>` : ""}
    <h3>De cliente nuevo a cliente fiel</h3>
    ${barras(d.fidelidad)}
    <p class="nota">Clientes dados de alta en estas fechas y cuántas veces han venido desde entonces (citas realizadas). Los que se van, en Estadísticas › Clientes perdidos.</p>`;
  $(".mk-fechas", caja).addEventListener("submit", (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    mkEmbudo(caja, f.get("desde"), f.get("hasta"));
  });
}

// --- Reseñas de Google --------------------------------------------------------------------

async function mkResenas(caja, dias = 3) {
  let d;
  try { d = await api(`/marketing/resenas?dias=${dias}`); } catch (err) { return error(caja, err); }
  const sinEnlace = !d.enlace_resenas;
  caja.innerHTML = `
    <p class="nota">Clientes que vinieron estos días. Pulsa el botón verde: se abre WhatsApp con el mensaje escrito y lo envías tú. No se vuelve a pedir a la misma persona en ${d.dias_sin_repetir} días.</p>
    ${sinEnlace ? `<p class="error">Falta el enlace de reseñas de Google${esAdminMk() ? " (abajo)" : ": pídeselo a administración"}.</p>` : ""}
    <div class="modulo-cabecera"><label>Vinieron en los últimos <select id="mk-dias">${[0, 1, 3, 7, 14].map((n) =>
      `<option value="${n}" ${n === dias ? "selected" : ""}>${n === 0 ? "hoy" : n + " días"}</option>`).join("")}</select></label></div>
    ${d.clientes.length ? `<table class="tabla"><thead><tr><th></th><th>Cliente</th><th>Día</th><th>Servicio</th><th>Profesional</th><th>Pedida</th></tr></thead><tbody>
      ${d.clientes.map((c, i) => `<tr class="${c.pedida_en ? "mk-hecho" : ""}"><td>${sinEnlace ? "" : botonWhatsApp(c.movil,
        rellenarTexto(d.texto, { nombre: c.nombre_pila, enlace: d.enlace_resenas }), "Pedir reseña por WhatsApp").replace("<a ", `<a data-i="${i}" `)}</td>
        <td>${esc(c.nombre)}</td><td>${fechaCorta(c.fecha)}</td><td>${esc(c.servicios.join(", "))}</td><td>${esc(c.profesional)}</td>
        <td>${c.pedida_en ? fechaCorta(c.pedida_en.slice(0, 10)) : ""}</td></tr>`).join("")}</tbody></table>`
      : `<p class="nota">Nadie con cita realizada y móvil en estos días.</p>`}
    ${esAdminMk() ? ajustesMk("resenas", d) : ""}`;
  $("#mk-dias").addEventListener("change", (e) => mkResenas(caja, Number(e.target.value)));
  $$("a[data-i]", caja).forEach((a) => a.addEventListener("click", () => {
    const c = d.clientes[Number(a.dataset.i)];
    a.closest("tr").classList.add("mk-hecho");
    api("/marketing/resenas", { method: "POST", body: JSON.stringify({ clienta_id: c.clienta_id, cita_id: c.cita_id }) }).catch(() => {});
  }));
  enlazarAjustesMk(caja, () => mkResenas(caja, dias));
}

function ajustesMk(que, d) {
  return `<details class="tarjeta mk-ajustes"><summary>Ajustes (solo administración)</summary>
    <form id="mk-form-ajustes">
      ${que === "resenas" ? `<label>Enlace de reseñas de Google <input name="enlace_resenas" type="url" placeholder="https://g.page/r/…/review" value="${esc(d.enlace_resenas || "")}"></label>
      <p class="nota">Está en tu Perfil de Empresa de Google › «Pedir reseñas» › copiar enlace.</p>` : ""}
      <label>Texto ${que === "resenas" ? "para pedir la reseña" : "de felicitación"} <textarea name="${que === "resenas" ? "texto_resena" : "texto_cumple"}" rows="3">${esc(d.texto)}</textarea></label>
      <p class="nota">{nombre} = nombre de pila${que === "resenas" ? " · {enlace} = el enlace de arriba" : ""}. Corto: dos frases como mucho.</p>
      <button type="submit">Guardar</button> <span class="nota" id="mk-guardado"></span>
    </form></details>`;
}

function enlazarAjustesMk(caja, recargar) {
  const f = $("#mk-form-ajustes", caja);
  if (!f) return;
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const actual = await api("/marketing/ajustes");
    const datos = { ...actual, ...Object.fromEntries(new FormData(f)) };
    try {
      await api("/marketing/ajustes", { method: "PUT", body: JSON.stringify(datos) });
      recargar();
    } catch (err) { $("#mk-guardado").textContent = err.message; }
  });
}

// --- Cumpleaños ----------------------------------------------------------------------------

async function mkCumple(caja) {
  let d;
  try { d = await api("/marketing/cumpleanos/proximos?dias=7"); } catch (err) { return error(caja, err); }
  const cuando = (n) => (n === 0 ? "Hoy" : n === 1 ? "Mañana" : `En ${n} días`);
  caja.innerHTML = `
    <p class="nota">Hoy y los próximos 7 días. El botón verde abre WhatsApp con la felicitación (gratis, la envías tú). Para mandarla sola con una oferta hará falta una plantilla de marketing de Meta (unos 0,06 € cada una) y que el cliente haya aceptado publicidad.</p>
    ${d.clientes.length ? `<table class="tabla"><thead><tr><th></th><th>Cuándo</th><th>Cliente</th><th>Cumple</th><th>Última visita</th><th>Publicidad</th></tr></thead><tbody>
      ${d.clientes.map((c) => `<tr><td>${botonWhatsApp(c.movil, rellenarTexto(d.texto, { nombre: c.nombre_pila }), "Felicitar por WhatsApp")}</td>
        <td>${cuando(c.en_dias)}</td><td>${esc(c.nombre)}</td><td>${c.anios > 0 && c.anios < 120 ? c.anios : ""}</td>
        <td>${esc((c.ultima_visita || "").slice(0, 10))}</td><td>${c.acepta_publicidad ? "Acepta" : "No"}</td></tr>`).join("")}</tbody></table>`
      : `<p class="nota">Nadie cumple años esta semana (o no tiene la fecha en la ficha).</p>`}
    ${esAdminMk() ? `<p class="nota">El mes entero, en Estadísticas › Cumpleaños.</p>${ajustesMk("cumple", d)}` : ""}`;
  enlazarAjustesMk(caja, () => mkCumple(caja));
}

// --- Tarjetas regalo ------------------------------------------------------------------------

const ESTADO_TARJETA = { activa: "Activa", gastada: "Gastada", caducada: "Caducada", anulada: "Anulada", "pendiente de pago": "Pendiente de pago" };

async function mkTarjetas(caja, buscar = "") {
  let d;
  try { d = await api(`/marketing/tarjetas?buscar=${encodeURIComponent(buscar)}`); } catch (err) { return error(caja, err); }
  caja.innerHTML = `
    <p class="nota">Aquí se crea el código, se ve lo que le queda y se apunta cada canje. El cobro sigue haciéndose en Koibox (Nueva venta › Tarjetas regalo) hasta que OlivIA cobre. La venta online llegará con el TPV del Santander.</p>
    <details class="tarjeta" ${d.tarjetas.length ? "" : "open"}><summary>➕ Nueva tarjeta regalo</summary>
      <form id="mk-nueva-tarjeta" class="mk-form">
        <label>Importe (€) <input name="importe" type="number" min="1" step="0.01" required></label>
        <label>Servicio regalado (opcional) <input name="servicio" maxlength="200" placeholder="Limpieza facial"></label>
        <label>De <input name="de" maxlength="200"></label>
        <label>Para <input name="para" maxlength="200"></label>
        <label>Móvil de quien la recibe <input name="movil_para" maxlength="30" inputmode="tel"></label>
        <label>Caduca <input name="caduca" type="date"></label>
        <label class="mk-ancho">Dedicatoria <textarea name="mensaje" rows="2" maxlength="500"></textarea></label>
        <div><button type="submit">Crear</button> <span class="error" id="mk-error-tarjeta"></span></div>
      </form></details>
    <div class="modulo-cabecera"><input type="search" id="mk-buscar-tarjeta" placeholder="Buscar por código, nombre o móvil" value="${esc(buscar)}"></div>
    <div id="mk-detalle-tarjeta"></div>
    ${d.tarjetas.length ? `<table class="tabla"><thead><tr><th>Código</th><th>Para</th><th>De</th><th>Importe</th><th>Le queda</th><th>Caduca</th><th>Estado</th></tr></thead><tbody>
      ${d.tarjetas.map((t) => `<tr class="mk-fila" data-id="${t.id}"><td><b>${esc(t.codigo)}</b></td><td>${esc(t.para)}</td><td>${esc(t.de)}</td>
        <td>${euros(t.importe)}${t.servicio ? `<br><span class="nota">${esc(t.servicio)}</span>` : ""}</td><td>${euros(t.saldo)}</td>
        <td>${fechaCorta(t.caduca)}</td><td><span class="mk-estado mk-t-${t.estado.replace(/ /g, "-")}">${ESTADO_TARJETA[t.estado] || esc(t.estado)}</span>${t.estado_pago === "pagada" && !t.asignada_clienta_id ? `<br><span class="nota">Sin asignar</span>` : ""}</td></tr>`).join("")}</tbody></table>`
      : `<p class="nota">${buscar ? "Ninguna con esa búsqueda." : "Todavía no hay tarjetas creadas en OlivIA."}</p>`}
    ${d.vendidas_koibox.length ? `<h3>Vendidas en Koibox (último año)</h3>
      <table class="tabla"><thead><tr><th>Fecha</th><th>Ticket</th><th>Cliente</th><th>Concepto</th><th>Importe</th></tr></thead><tbody>
      ${d.vendidas_koibox.map((v) => `<tr><td>${fechaCorta(v.fecha)}</td><td>${esc(v.ticket)}</td><td>${esc(v.cliente)}</td><td>${esc(v.concepto)}</td><td>${euros(v.importe)}</td></tr>`).join("")}</tbody></table>` : ""}`;
  $("#mk-nueva-tarjeta").addEventListener("submit", async (e) => {
    e.preventDefault();
    const datos = Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v !== ""));
    try {
      const t = await api("/marketing/tarjetas", { method: "POST", body: JSON.stringify(datos) });
      await mkTarjetas(caja);
      verTarjeta(t);
    } catch (err) { $("#mk-error-tarjeta").textContent = err.message; }
  });
  let espera;
  $("#mk-buscar-tarjeta").addEventListener("input", (e) => {
    clearTimeout(espera);
    espera = setTimeout(() => mkTarjetas(caja, e.target.value).then(() => $("#mk-buscar-tarjeta").focus()), 350);
  });
  $$(".mk-fila", caja).forEach((f) => f.addEventListener("click", async () => verTarjeta(await api(`/marketing/tarjetas/${f.dataset.id}`))));
}

function textoTarjeta(t) {
  const nombre = (t.para || "").trim().split(/\s+/)[0];
  return `¡Hola${nombre ? ", " + nombre : ""}! 🎁 ${t.de ? t.de + " te ha regalado" : "Tienes"} una tarjeta regalo de Selfie Beauty`
    + ` ${t.servicio ? "para " + t.servicio : "de " + euros(t.importe)}. Código: ${t.codigo}${t.caduca ? ` · válida hasta el ${fechaCorta(t.caduca)}` : ""}.`;
}

// Imagen de la tarjeta (diseño de fondo + importe, código y nombres). Se descarga para enviarla o imprimirla.
async function imagenTarjeta(id, codigo) {
  const pase = localStorage.getItem("pase");
  const r = await fetch(`${API}/marketing/tarjetas/${id}/imagen`, { headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
  if (!r.ok) { alert("No se pudo preparar la imagen"); return; }
  const url = URL.createObjectURL(await r.blob());
  return ventanaCaja(`Tarjeta ${esc(codigo)}`, `<img src="${url}" alt="Tarjeta regalo ${esc(codigo)}" style="max-width:100%;border-radius:12px">`,
    `<a class="boton" href="${url}" download="tarjeta-${esc(codigo)}.png">⬇ Descargar imagen</a>`, "cj-media");
}

// La imagen se enseña ya en la ficha de la tarjeta, con su descarga.
async function pintarImagenTarjeta(t) {
  const sitio = $("#mk-vista-tarjeta");
  try {
    const pase = localStorage.getItem("pase");
    const r = await fetch(`${API}/marketing/tarjetas/${t.id}/imagen`, { headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
    if (!r.ok) throw new Error(`Error ${r.status}`);
    const url = URL.createObjectURL(await r.blob());
    if (!sitio.isConnected) return;
    sitio.innerHTML = `<img src="${url}" alt="Tarjeta regalo ${esc(t.codigo)}" style="max-width:min(520px,100%);border-radius:12px;display:block">
      <p><a class="boton" href="${url}" download="tarjeta-${esc(t.codigo)}.png">⬇ Descargar imagen</a></p>`;
  } catch (err) { if (sitio.isConnected) sitio.innerHTML = `<p class="error">No se pudo preparar la imagen (${esc(err.message)}).</p>`; }
}

function verTarjeta(t) {
  const caja = $("#mk-detalle-tarjeta");
  const MOV = { alta: "Creada", canje: "Canje", anulacion: "Anulada" };
  caja.innerHTML = `<div class="tarjeta mk-detalle">
    <div class="modulo-cabecera"><h3>${esc(t.codigo)}</h3><span class="mk-estado mk-t-${t.estado.replace(/ /g, "-")}">${ESTADO_TARJETA[t.estado] || esc(t.estado)}</span>
      <button class="secundario" id="mk-imagen-tarjeta">🖼 Ver imagen</button>
      ${t.movil_para ? botonWhatsApp(t.movil_para, textoTarjeta(t), "Enviar el código por WhatsApp") : ""}
      <button class="enlace" id="mk-cerrar-tarjeta">Cerrar</button></div>
    <p>${t.para ? `Para <b>${esc(t.para)}</b>` : ""}${t.de ? ` · de ${esc(t.de)}` : ""} · ${euros(t.importe)}${t.servicio ? ` (${esc(t.servicio)})` : ""} · le quedan <b>${euros(t.saldo)}</b>${t.caduca ? ` · caduca ${fechaCorta(t.caduca)}` : ""}</p>
    ${t.mensaje ? `<p class="nota">«${esc(t.mensaje)}»</p>` : ""}
    ${t.estado_pago ? `<div class="mk-web-tarjeta" id="mk-web-tarjeta">
      <p>Pedida por la web${t.pagador ? ` por <b>${esc(t.pagador)}</b>` : ""}${t.pagador_movil ? ` (${esc(t.pagador_movil)})` : ""} · ${t.estado_pago === "pagada" ? "pagada" : "pendiente de pago"}.</p>
      <p id="mk-asignada"></p>
      <div class="mk-linea" id="mk-asignar-caja"><input type="search" id="mk-asignar-q" placeholder="Buscar clienta por nombre o móvil" style="min-width:16rem"><span id="mk-asignar-res"></span></div>
      <p class="nota" id="mk-asignar-nota">Mientras no se asigne, la tarjeta es de quien la pagó. Al asignarla pasa a la clienta que la recibe.</p>
      ${t.estado_pago === "pagada" ? `<p><button class="secundario" id="mk-video-ver" ${t.tiene_video ? "" : "disabled"}>▶ Ver vídeo</button>
        <button class="secundario" id="mk-video-hacer">${t.tiene_video ? "Rehacer el vídeo" : "Hacer el vídeo"}</button>
        <span class="nota" id="mk-video-estado">${t.tiene_video ? "" : "Aún no tiene vídeo. "}El envío por WhatsApp está apagado: no se manda nada solo.</span></p>` : ""}
    </div>` : ""}
    <div id="mk-vista-tarjeta" class="mk-vista-tarjeta"><p class="nota">Preparando la imagen…</p></div>
    ${t.estado === "activa" ? `<form id="mk-canjear" class="mk-form mk-linea">
      <label>Canjear (€) <input name="importe" type="number" min="0.01" step="0.01" max="${t.saldo}" value="${t.saldo}" required></label>
      <label>Qué se hizo <input name="nota" maxlength="300"></label>
      <button type="submit">Canjear</button>
      ${esAdminMk() ? `<button type="button" class="secundario" id="mk-anular">Anular</button>` : ""}
      <span class="error" id="mk-error-canje"></span></form>` : ""}
    <table class="tabla"><tbody>${t.movimientos.map((m) => `<tr><td>${fechaCorta(m.fecha.slice(0, 10))}</td><td>${MOV[m.tipo] || m.tipo}</td>
      <td>${euros(m.importe)}</td><td>${esc(m.nota)}</td><td>${esc(m.por)}</td></tr>`).join("")}</tbody></table></div>`;
  caja.scrollIntoView({ block: "nearest" });
  $("#mk-cerrar-tarjeta").addEventListener("click", () => { caja.innerHTML = ""; });
  if (t.estado_pago) vinculosTarjetaWeb(t, caja, async () => { const n = await api(`/marketing/tarjetas/${t.id}`); await mkTarjetas($("#mk-cuerpo"), $("#mk-buscar-tarjeta")?.value || ""); verTarjeta(n); });
  $("#mk-imagen-tarjeta").addEventListener("click", () => imagenTarjeta(t.id, t.codigo));
  pintarImagenTarjeta(t);
  const recargar = async (nueva) => { await mkTarjetas($("#mk-cuerpo"), $("#mk-buscar-tarjeta")?.value || ""); verTarjeta(nueva); };
  $("#mk-canjear")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try { recargar(await api(`/marketing/tarjetas/${t.id}/canjear`, { method: "POST", body: JSON.stringify(Object.fromEntries(f)) })); }
    catch (err) { $("#mk-error-canje").textContent = err.message; }
  });
  $("#mk-anular")?.addEventListener("click", async () => {
    const nota = prompt("¿Por qué se anula?");
    if (nota === null) return;
    try { recargar(await api(`/marketing/tarjetas/${t.id}/anular`, { method: "POST", body: JSON.stringify({ nota }) })); }
    catch (err) { $("#mk-error-canje").textContent = err.message; }
  });
}

// Tarjetas pedidas por la web: a quién se asignan y su vídeo personalizado.
async function vinculosTarjetaWeb(t, caja, recargar) {
  const quien = $("#mk-asignada", caja), res = $("#mk-asignar-res", caja), q = $("#mk-asignar-q", caja);
  if (t.asignada_clienta_id) {
    quien.textContent = "Asignada a la clienta…";
    api(`/clientas/${t.asignada_clienta_id}`).then((c) => { quien.innerHTML = `Asignada a <b>${esc(c.nombre_completo || c.nombre || "clienta " + t.asignada_clienta_id)}</b>.`; })
      .catch(() => { quien.textContent = `Asignada a la clienta ${t.asignada_clienta_id}.`; });
    q.placeholder = "Cambiar de clienta: buscar por nombre o móvil";
  } else quien.innerHTML = t.estado_pago === "pagada" ? "<b>Sin asignar</b>: está en la cuenta de quien la pagó." : "";
  if (t.estado_pago !== "pagada") { $("#mk-asignar-caja", caja).hidden = true; $("#mk-asignar-nota", caja).hidden = true; }
  let espera;
  q.addEventListener("input", () => {
    clearTimeout(espera);
    espera = setTimeout(async () => {
      const txt = q.value.trim();
      if (txt.length < 2) { res.textContent = ""; return; }
      try {
        const lista = await api(`/clientas?q=${encodeURIComponent(txt)}`);
        res.innerHTML = lista.slice(0, 8).map((c) => `<button type="button" class="secundario" data-c="${c.id}">${esc(c.nombre_completo || c.nombre)}</button>`).join(" ") || "Ninguna clienta.";
        $$("button[data-c]", res).forEach((b) => b.addEventListener("click", async () => {
          if (!confirm(`¿Asignar la tarjeta ${t.codigo} a ${b.textContent}?`)) return;
          try { await api(`/marketing/tarjetas/${t.id}/asignar`, { method: "POST", body: JSON.stringify({ clienta_id: +b.dataset.c }) }); recargar(); }
          catch (err) { res.textContent = err.message; }
        }));
      } catch (err) { res.textContent = err.message; }
    }, 300);
  });
  const estado = $("#mk-video-estado", caja);
  $("#mk-video-ver", caja)?.addEventListener("click", async () => {
    const pase = localStorage.getItem("pase");
    const r = await fetch(`${API}/marketing/tarjetas/${t.id}/video`, { headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
    if (!r.ok) { estado.textContent = "No se pudo cargar el vídeo."; return; }
    const url = URL.createObjectURL(await r.blob());
    ventanaCaja(`Vídeo de la tarjeta ${esc(t.codigo)}`, `<video src="${url}" controls playsinline style="max-width:100%;max-height:70vh;border-radius:12px"></video>`,
      `<a class="boton" href="${url}" download="tarjeta-${esc(t.codigo)}.mp4">⬇ Descargar vídeo</a>`, "cj-media");
  });
  $("#mk-video-hacer", caja)?.addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    try { await api(`/marketing/tarjetas/${t.id}/video/generar`, { method: "POST" }); estado.textContent = "Haciendo el vídeo (tarda 1 o 2 minutos). Vuelve a abrir la tarjeta después."; }
    catch (err) { estado.textContent = err.message; e.currentTarget.disabled = false; }
  });
}

// --- Lo que necesita cuentas o va más adelante ------------------------------------------------------

async function mkInstagram(caja) {
  const admin = esAdminMk();
  let reglas, coment, est;
  try {
    [reglas, coment, est] = await Promise.all([
      api("/marketing/instagram/reglas"), api("/marketing/instagram/comentarios"),
      api("/marketing/instagram/estadisticas").catch(() => ({ conectado: false })),
    ]);
  } catch (err) { return error(caja, err); }
  const num = (v) => (v == null ? "–" : Number(v).toLocaleString("es-ES"));
  const ESTADO = { respondido: "Contestado", parcial: "A medias", error: "Falló", sin_regla: "Sin palabra clave" };
  caja.innerHTML = `
    <div class="tarjeta mk-info">
      <p><span class="mk-estado mk-${est.conectado ? "listo" : "cuenta"}">${est.conectado ? "Conectado" : "Sin conexión con Instagram"}</span>
      ${est.conectado ? `<b>@${esc(est.usuario)}</b>` : ""}</p>
      ${est.error ? `<p class="nota">${esc(est.error)}</p>` : ""}
      ${est.conectado ? `<div class="mk-cifras">
        <div><b>${num(est.seguidores)}</b><span>seguidores</span></div>
        <div><b>${num(est.siguiendo)}</b><span>siguiendo</span></div>
        <div><b>${num(est.publicaciones)}</b><span>publicaciones</span></div></div>
        <h3>Últimas publicaciones</h3>
        <div class="ig-posts">${(est.ultimas || []).map((p) => `<a class="ig-post" href="${esc(p.enlace || "#")}" target="_blank" rel="noopener">
          ${p.imagen ? `<img src="${esc(p.imagen)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="ig-sinfoto">${esc(p.tipo || "")}</span>`}
          <span class="ig-pie">♥ ${num(p.me_gusta)} · 💬 ${num(p.comentarios)}</span>
          <span class="nota">${esc((p.texto || "(sin texto)").slice(0, 80))}</span></a>`).join("") || "<p>Sin publicaciones.</p>"}</div>` : ""}
      <p class="nota">Los mensajes privados de Instagram entran en el <b>Chat</b> y OlivIA contesta dudas, precios y horarios.
      Las citas las pasa a una compañera (no hay teléfono para identificar la ficha).</p>
    </div>
    <div class="tarjeta mk-info">
      <h3>Palabras clave en comentarios</h3>
      <p class="nota">Quien comenta una de estas palabras en una publicación recibe una respuesta pública y un mensaje privado.
      Se ignoran mayúsculas y tildes. Instagram solo deja un privado por comentario, durante 7 días.</p>
      <div id="ig-reglas">${reglas.reglas.map((r) => `
        <div class="ig-regla" data-id="${r.id}">
          <label><b>${esc(r.palabra)}</b> <input type="checkbox" class="ig-activa" ${r.activa ? "checked" : ""} ${admin ? "" : "disabled"}> activa
            <span class="nota">· ${r.comentarios} comentarios</span></label>
          <label>Respuesta pública<textarea class="ig-publica" rows="2" ${admin ? "" : "disabled"}>${esc(r.respuesta_publica)}</textarea></label>
          <label>Mensaje privado<textarea class="ig-privado" rows="3" ${admin ? "" : "disabled"}>${esc(r.mensaje_privado)}</textarea></label>
          ${admin ? `<div class="ig-fila"><button class="ig-guardar">Guardar</button> <button class="secundario ig-borrar">Borrar</button></div>` : ""}
        </div>`).join("")}</div>
      ${admin ? `<div class="ig-fila"><input id="ig-nueva" placeholder="Nueva palabra, p. ej. MASAJE" maxlength="40"><button id="ig-anadir">Añadir</button></div>` : ""}
      <p class="error" id="ig-error"></p>
    </div>
    <div class="tarjeta mk-info">
      <h3>Comentarios recientes</h3>
      <ul>${coment.comentarios.map((c) => `<li><b>${esc(c.usuario)}</b>: ${esc(c.texto)}
        <span class="mk-estado">${esc(c.palabra ? c.palabra + " · " : "")}${ESTADO[c.estado] || c.estado}</span>
        ${c.detalle ? `<span class="nota">${esc(c.detalle)}</span>` : ""}</li>`).join("") || "<li>Aún no ha llegado ninguno.</li>"}</ul>
      <p class="nota">Publicar desde aquí necesita la revisión de la app por Meta; va más adelante.</p>
    </div>`;
  const fallo = (e) => { $("#ig-error").textContent = e.message; };
  $$("#ig-reglas .ig-regla").forEach((fila) => {
    const id = fila.dataset.id;
    const palabra = fila.querySelector("b").textContent;
    fila.querySelector(".ig-guardar")?.addEventListener("click", async () => {
      try {
        await api(`/marketing/instagram/reglas/${id}`, { method: "PUT", body: JSON.stringify({
          palabra, activa: fila.querySelector(".ig-activa").checked,
          respuesta_publica: fila.querySelector(".ig-publica").value, mensaje_privado: fila.querySelector(".ig-privado").value }) });
        $("#ig-error").textContent = "";
        fila.querySelector(".ig-guardar").textContent = "Guardado ✓";
      } catch (e) { fallo(e); }
    });
    fila.querySelector(".ig-borrar")?.addEventListener("click", async () => {
      if (!confirm(`¿Borrar la palabra ${palabra}?`)) return;
      try { await api(`/marketing/instagram/reglas/${id}`, { method: "DELETE" }); mkInstagram(caja); } catch (e) { fallo(e); }
    });
  });
  $("#ig-anadir")?.addEventListener("click", async () => {
    const p = $("#ig-nueva").value.trim();
    if (!p) return;
    try {
      await api("/marketing/instagram/reglas", { method: "POST", body: JSON.stringify({
        palabra: p, respuesta_publica: "¡Hola! Te acabamos de escribir por privado 💛",
        mensaje_privado: "¡Hola! Gracias por tu interés. Cuéntanos qué necesitas y te contestamos por aquí. Si prefieres llamar: 954 42 48 13." }) });
      mkInstagram(caja);
    } catch (e) { fallo(e); }
  });
}

function mkWeb(caja) {
  const nueva = location.origin + "/";
  caja.innerHTML = `<div class="tarjeta mk-info">
    <p><span class="mk-estado mk-listo">Publicada</span></p>
    <p>La web está en selfie-beauty.com (hosting de DonDominio). Los cambios en la web se publican allí solos; la promoción y las temporadas se leen de esta app en directo.</p>
    <p><a href="${nueva}" target="_blank" rel="noopener">Copia en Railway</a> · <a href="https://selfie-beauty.com" target="_blank" rel="noopener">selfie-beauty.com</a></p>
    <p class="nota">El chat de la web entra también en el Chat de OlivIA.</p>
  </div>
  <div id="mk-idiomas"></div>`;
  mkIdiomas($("#mk-idiomas", caja), "web");
}

function mkReservas(caja) {
  const enlace = location.origin + "/reservar/";
  caja.innerHTML = `<div class="tarjeta mk-info">
    <p>La reserva online y «Mis citas» (<a href="${enlace}" target="_blank" rel="noopener">${esc(enlace)}</a>) se pueden ver en español, inglés y francés: la clienta elige el idioma arriba a la derecha, o se enlaza directo con <code>?lang=en</code> / <code>?lang=fr</code>.</p>
    <p class="nota">Aquí corriges las traducciones. Los nombres de los servicios y sus descripciones salen de la agenda y también se traducen.</p>
  </div>
  <div id="mk-idiomas"></div>`;
  mkIdiomas($("#mk-idiomas", caja), "reservas");
}

// --- Idiomas: traducciones de la web y de las reservas, corregibles a mano --------------------------------------------------------

const MK_IDI = { web: { q: "", estado: "todas", pagina: 1 }, reservas: { q: "", estado: "todas", pagina: 1 } };

function idiFallo(caja, err) {
  let p = $(".mk-idi-error", caja);
  if (!p) { p = document.createElement("p"); p.className = "error mk-idi-error"; p.setAttribute("role", "alert"); caja.prepend(p); }
  p.textContent = err.message;
}

async function mkIdiomas(caja, ambito) {
  if (!esAdminMk()) { caja.innerHTML = `<p class="nota">Las traducciones las corrige administración.</p>`; return; }
  const f = MK_IDI[ambito];
  let d;
  try { d = await api(`/marketing/traducciones?${new URLSearchParams({ ambito, q: f.q, estado: f.estado, pagina: f.pagina, por_pagina: 25 })}`); }
  catch (err) { return error(caja, err); }
  const r = d.resumen, paginas = Math.max(1, Math.ceil(d.coincidencias / d.por_pagina));
  const fila = (it) => `<div class="tarjeta mk-idi-fila" data-clave="${esc(it.clave)}">
      <div class="mk-idi-es"><b>${esc(it.clave)}</b><small>${esc(it.donde)}</small></div>
      ${["en", "fr"].map((i) => `<label>${i === "en" ? "English" : "Français"}${it[i]?.editado ? ` <span class="mk-estado mk-listo">a mano</span>` : it[i] ? "" : ` <span class="mk-estado mk-falta">sin traducir</span>`}
        <textarea rows="2" data-idioma="${i}" placeholder="${it[i] ? "" : "Aún sin traducir"}">${esc(it[i]?.texto || "")}</textarea></label>`).join("")}
    </div>`;
  caja.innerHTML = `
    <h3>Idiomas: inglés y francés</h3>
    <p class="nota">El visitante elige ES · EN · FR. OlivIA traduce sola lo que falta; si una traducción no es exacta, escríbela aquí y no se volverá a tocar (vaciar la casilla la devuelve a la automática).
      <b>#</b> es un número que se rellena solo y <b>{a}…{/a}</b> marca un enlace o negrita: conserva ambos tal cual. ${ambito === "web" ? "Avisos legales, privacidad y cookies se quedan en español." : ""}</p>
    <p class="nota">${r.total} textos · inglés ${r.en}/${r.total} · francés ${r.fr}/${r.total} · ${r.editadas} corregidos a mano.
      ${d.ia_disponible ? `<button type="button" class="secundario" id="idi-generar">${d.generando ? "Traduciendo…" : "Traducir lo que falta"}</button>` : "(Falta la clave de Claude para traducir solo.)"}</p>
    <form class="cl-filtros" id="idi-filtros"><label>Buscar <input type="search" name="q" value="${esc(f.q)}" placeholder="Texto en cualquier idioma"></label>
      <label>Mostrar <select name="estado">${[["todas", "Todos"], ["sin", "Sin traducir"], ["editadas", "Corregidos a mano"]].map(([v, t]) =>
        `<option value="${v}" ${f.estado === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <div class="cl-filtros-botones"><button type="submit">Filtrar</button></div></form>
    ${d.items.length ? d.items.map(fila).join("") : `<p class="nota">No hay textos con ese filtro.</p>`}
    <div class="mk-idi-pag"><button type="button" class="secundario" id="idi-ant" ${f.pagina <= 1 ? "disabled" : ""}>‹ Anterior</button>
      <span>Página ${f.pagina} de ${paginas}</span><button type="button" class="secundario" id="idi-sig" ${f.pagina >= paginas ? "disabled" : ""}>Siguiente ›</button></div>`;
  $("#idi-filtros", caja).addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    Object.assign(f, { q: fd.get("q").trim(), estado: fd.get("estado"), pagina: 1 });
    mkIdiomas(caja, ambito);
  });
  $("#idi-ant", caja).addEventListener("click", () => { f.pagina--; mkIdiomas(caja, ambito); });
  $("#idi-sig", caja).addEventListener("click", () => { f.pagina++; mkIdiomas(caja, ambito); });
  $("#idi-generar", caja)?.addEventListener("click", async (e) => {
    e.target.disabled = true; e.target.textContent = "Traduciendo…";
    try { await api("/marketing/traducciones/generar", { method: "POST" }); } catch (err) { e.target.disabled = false; e.target.textContent = "Traducir lo que falta"; return idiFallo(caja, err); }
    const vuelta = async () => {
      if (!caja.isConnected) return;
      const st = await api("/marketing/traducciones/estado").catch(() => null);
      if (st && st.en_curso) { e.target.textContent = `Traduciendo… ${st.web.hechas + st.reservas.hechas}`; setTimeout(vuelta, 4000); } else mkIdiomas(caja, ambito);
    };
    setTimeout(vuelta, 3000);
  });
  $$(".mk-idi-fila textarea", caja).forEach((ta) => {
    const inicial = ta.value;
    ta.addEventListener("blur", async () => {
      if (ta.value.trim() === inicial.trim()) return;
      ta.disabled = true;
      try {
        await api("/marketing/traducciones", { method: "PUT", body: JSON.stringify({ ambito, clave: ta.closest(".mk-idi-fila").dataset.clave, idioma: ta.dataset.idioma, texto: ta.value }) });
        mkIdiomas(caja, ambito);
      } catch (err) { ta.disabled = false; ta.classList.add("mk-idi-mal"); idiFallo(caja, err); }
    });
  });
}

async function mkApp(caja) {
  let d;
  try { d = await api("/marketing/fidelidad"); } catch (err) { return error(caja, err); }
  const r = d.reglas;
  const enlace = location.origin + "/reservar/";
  caja.innerHTML = `
    <div class="tarjeta mk-info">
      <p><span class="mk-estado ${r.activa ? "mk-listo" : "mk-falta"}">${r.activa ? "Puntos encendidos" : "Puntos apagados"}</span></p>
      <h3>La app de las clientas</h3>
      <p>Ya es una app que se instala en el móvil: <a href="${enlace}" target="_blank" rel="noopener">${esc(enlace)}</a>. Entran con su móvil y un código por WhatsApp (sin contraseñas) y ven sus citas, pueden reservar, cambiar o anular, firmar consentimientos, ver sus bonos y sus puntos.</p>
      <p class="nota">Para instalarla: abrir el enlace en el móvil y «Añadir a pantalla de inicio». <button class="secundario" type="button" id="mk-app-copiar">Copiar enlace</button></p>
    </div>
    <h3>Puntos y amigas</h3>
    <form id="mk-fid" class="tarjeta mk-form">
      <label class="mk-ancho"><span><input type="checkbox" name="activa" ${r.activa ? "checked" : ""}> Programa encendido${r.desde ? ` (cuenta desde el ${new Date(r.desde + "T12:00:00").toLocaleDateString("es-ES")})` : ""}</span></label>
      <label>Puntos por cada euro pagado <input type="number" name="puntos_por_euro" min="1" max="100" value="${r.puntos_por_euro}"></label>
      <label>Puntos para un premio <input type="number" name="puntos_premio" min="1" value="${r.puntos_premio}"></label>
      <label>Premio: descuento en € <input type="number" name="premio_euros" min="1" value="${r.premio_euros}"></label>
      <label>Puntos para cada amiga (las dos) <input type="number" name="puntos_amiga" min="0" value="${r.puntos_amiga}"></label>
      <div class="cl-filtros-botones"><button type="submit">Guardar</button> <span id="mk-fid-aviso" class="nota"></span></div>
      <p class="nota mk-ancho" id="mk-fid-nota"></p>
    </form>
    <h3>Canjear premio o apuntar amiga</h3>
    <div class="tarjeta">
      <input type="search" id="mk-fid-buscar" placeholder="Buscar clienta por nombre o móvil">
      <div id="mk-fid-res"></div>
    </div>
    <h3>Últimos movimientos</h3>
    <p class="nota">${d.premios_canjeados} premios canjeados · ${d.parejas_amigas} parejas de amigas.</p>
    ${d.movimientos.length ? `<table class="tabla"><thead><tr><th>Fecha</th><th>Clienta</th><th>Puntos</th><th>Qué</th></tr></thead><tbody>
      ${d.movimientos.map((m) => `<tr><td>${m.fecha}</td><td>${esc(m.clienta)}</td><td>${m.puntos > 0 ? "+" : ""}${m.puntos}</td><td>${esc(m.nota || m.motivo)}</td></tr>`).join("")}</tbody></table>` : `<p class="nota">Todavía no hay movimientos.</p>`}`;
  const f = $("#mk-fid");
  const pintaNota = () => {
    const p = Number(f.puntos_por_euro.value) || 0;
    $("#mk-fid-nota").textContent = `Con ${p} punto${p === 1 ? "" : "s"} por euro, una clienta que gasta 100 € gana ${100 * p} puntos. Los puntos cuentan desde el día en que se enciende; el premio es un descuento que se aplica a mano en Caja.`;
  };
  pintaNota();
  f.puntos_por_euro.addEventListener("input", pintaNota);
  $("#mk-app-copiar").addEventListener("click", () => { navigator.clipboard?.writeText(enlace); $("#mk-app-copiar").textContent = "Copiado"; });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/marketing/fidelidad", { method: "PUT", body: JSON.stringify({ activa: f.activa.checked,
        puntos_por_euro: +f.puntos_por_euro.value, puntos_premio: +f.puntos_premio.value, premio_euros: +f.premio_euros.value,
        puntos_amiga: +f.puntos_amiga.value }) });
      mkApp(caja);
    } catch (err) { $("#mk-fid-aviso").textContent = err.message; }
  });
  let espera;
  const res = $("#mk-fid-res");
  const buscarClientas = async (q) => (q.length < 2 ? [] : api(`/clientas?q=${encodeURIComponent(q)}`).catch(() => []));
  const nombre = (a) => esc(a.etiqueta || a.nombre);
  const verClienta = async (c) => {
    let x;
    try { x = await api(`/marketing/fidelidad/clienta/${c.id}`); } catch (err) { res.textContent = err.message; return; }
    res.innerHTML = `<p><b>${esc(x.clienta)}</b>: ${x.saldo} puntos ${x.premios_disponibles ? `· <b>${x.premios_disponibles} premio(s) para canjear</b>` : `· le faltan ${x.faltan} para el premio`}</p>
      <div class="acciones"><button type="button" id="mk-canje" ${x.premios_disponibles && x.reglas.activa ? "" : "disabled"}>Canjear premio de ${x.reglas.premio_euros} €</button></div>
      <p class="nota">¿Ha invitado a una amiga? Busca a la amiga y apúntala.</p>
      <input type="search" id="mk-amiga-buscar" placeholder="Buscar a la amiga invitada"><div id="mk-amiga-res"></div><p id="mk-fid-msg" class="nota"></p>`;
    $("#mk-canje").addEventListener("click", async () => {
      try {
        const z = await api("/marketing/fidelidad/canje", { method: "POST", body: JSON.stringify({ clienta_id: c.id }) });
        $("#mk-fid-msg").textContent = `Hecho: aplica ${z.descuento_euros} € de descuento en Caja. Le quedan ${z.saldo} puntos.`;
        $("#mk-canje").disabled = true;
      } catch (err) { $("#mk-fid-msg").textContent = err.message; }
    });
    let e2;
    $("#mk-amiga-buscar").addEventListener("input", (ev) => {
      clearTimeout(e2);
      e2 = setTimeout(async () => {
        const l = (await buscarClientas(ev.target.value.trim())).filter((a) => a.id !== c.id).slice(0, 8);
        $("#mk-amiga-res").innerHTML = l.map((a) => `<button class="secundario" data-a="${a.id}">${nombre(a)}</button>`).join(" ");
        $$("#mk-amiga-res [data-a]").forEach((b) => b.addEventListener("click", async () => {
          try {
            const z = await api("/marketing/fidelidad/amiga", { method: "POST", body: JSON.stringify({ invitadora_id: c.id, invitada_id: +b.dataset.a }) });
            $("#mk-fid-msg").textContent = `Apuntado: ${z.puntos} puntos para ${z.invitadora} y ${z.invitada}.`;
            $("#mk-amiga-res").innerHTML = "";
          } catch (err) { $("#mk-fid-msg").textContent = err.message; }
        }));
      }, 300);
    });
  };
  $("#mk-fid-buscar").addEventListener("input", (ev) => {
    clearTimeout(espera);
    espera = setTimeout(async () => {
      const l = (await buscarClientas(ev.target.value.trim())).slice(0, 8);
      res.innerHTML = l.map((a) => `<button class="secundario" data-c="${a.id}">${nombre(a)}</button>`).join(" ");
      $$("#mk-fid-res [data-c]").forEach((b) => b.addEventListener("click", () => verClienta(l.find((a) => a.id === +b.dataset.c))));
    }, 300);
  });
}


// --- Campañas: calendario, propuestas y anuncios ---------------------------------------------

const MK_FORMATOS = [["feed", "Post (feed)", "image/jpeg", "jpg"], ["story", "Story", "image/jpeg", "jpg"],
  ["cartel", "Cartel 70×50 cm (PDF)", "application/pdf", "pdf"], ["tv", "TV 16:9", "image/jpeg", "jpg"],
  ["web", "Banner web", "image/webp", "webp"]];
const MK_ESTADO_CAMP = { propuesta: "Propuesta", aprobada: "Aprobada", descartada: "Descartada" };
// Plantillas de marca publicadas en el Canva de Selfie Beauty (al abrirlas, Canva crea una copia para retocar)
const MK_CANVA = [["Post", "EAHeT5Ti4oU"], ["Story", "EAHeTzNLyZY"], ["Cartel 70×50", "EAHeUFAQTC8"], ["TV", "EAHeUDnXuOU"], ["Banner web", "EAHeUKEMqmw"]];
const mkc = { vista: "anio", anio: null, mes: null, datos: null, abierta: null, formato: "feed", urls: {} };

function mkIso(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }

// Fases previas a cada campaña (creación → ejecución → puesta en marcha) que caen en un día
function mkFasesDelDia(d, f) {
  return d.campanas.flatMap((c) => (c.fases || []).filter((x) => x.desde <= f && f <= x.hasta).map((x) => ({ c, x })));
}

function mkAhoraToca(d) {
  if (!d.ahora?.length) return "";
  return `<h3>Ahora toca</h3><div class="mkc-ahora">${d.ahora.map((c) => `<button class="mkc-chip mkc-fase mkc-f-${esc(
    (c.fases.find((x) => x.nombre === c.fase_actual) || {}).id || "marcha")}" data-camp="${c.id}"><b>${esc(c.fase_actual)}</b> · ${esc(c.titulo)}
    <small>empieza el ${fechaCorta(c.inicio)}</small></button>`).join("")}</div>`;
}

function mkRefrescar(caja) { return mkc.vista === "anio" ? mkCampanasAnio(caja) : mkCampanas(caja, mkc.mes); }

async function mkCampanasAnio(caja, anio) {
  mkc.vista = "anio";
  mkc.anio = anio || mkc.anio || new Date().getFullYear();
  let d;
  try { d = await api(`/marketing/campanas?anio=${mkc.anio}`); } catch (err) { return error(caja, err); }
  mkc.datos = d;
  const NOMBRE = (m) => new Date(mkc.anio, m - 1, 1).toLocaleDateString("es-ES", { month: "long" });
  const meses = [];
  for (let m = 1; m <= 12; m++) {
    const clave = `${mkc.anio}-${String(m).padStart(2, "0")}`;
    const nd = new Date(mkc.anio, m, 0).getDate();
    const huecos = (new Date(mkc.anio, m - 1, 1).getDay() + 6) % 7;
    const celdas = Array.from({ length: huecos }, () => `<i></i>`);
    for (let n = 1; n <= nd; n++) {
      const f = `${clave}-${String(n).padStart(2, "0")}`;
      const fest = d.dias.find((x) => x.fecha === f);
      const camp = d.campanas.filter((c) => c.inicio <= f && c.fin >= f);
      const ev = d.campanas.some((c) => c.evento === f);
      const fases = mkFasesDelDia(d, f);
      const cls = [fest ? (fest.tipo === "media" ? "mka-media" : "mka-fest") : "", !camp.length && fases.length ? "mka-fase" : "", camp.length ? (camp.some((c) => c.estado === "aprobada") ? "mka-aprob" : "mka-prop") : "", ev ? "mka-ev" : "", f === d.hoy ? "mka-hoy" : ""].join(" ");
      celdas.push(`<b class="${cls}" title="${esc([fest?.nombre, ...camp.map((c) => c.titulo), ...fases.map(({ c, x }) => `${x.nombre}: ${c.titulo}`)].filter(Boolean).join(" · "))}">${n}</b>`);
    }
    const delMes = d.campanas.filter((c) => c.inicio.slice(0, 7) === clave || (m === 1 && c.inicio < clave + "-01"));
    const est = d.estacionalidad.find((e) => e.mes === m);
    meses.push(`<section class="tarjeta mka-mes">
      <h4><button class="secundario" data-mes="${clave}">${NOMBRE(m)}</button>${est ? `<span class="mka-ind ${est.indice < 0.9 ? "mkc-flojo" : est.indice > 1.1 ? "mkc-fuerte" : ""}" title="Ventas medias: ${euros(est.media)}">${Math.round(est.indice * 100)} %</span>` : ""}</h4>
      <div class="mka-dias">${celdas.join("")}</div>
      ${delMes.length ? `<ul>${delMes.map((c) => `<li><button class="mkc-chip mkc-${c.estado}" data-camp="${c.id}">${esc(c.titulo)} <small>${fechaCorta(c.inicio)}</small></button></li>`).join("")}</ul>` : `<p class="nota">Sin campañas.</p>`}
    </section>`);
  }
  caja.innerHTML = `
    <p class="nota">Vista por meses, con cada día señalado a la vista: <span class="mka-leyenda mka-fest">festivo</span> <span class="mka-leyenda mka-media">media jornada</span> <span class="mka-leyenda mka-fase">preparación (creación, ejecución, puesta en marcha)</span> <span class="mka-leyenda mka-prop">campaña propuesta</span> <span class="mka-leyenda mka-aprob">aprobada</span> <span class="mka-leyenda mka-ev">día señalado</span>. El % es lo que se vende ese mes respecto a un mes normal. Pulsa el nombre de un mes para verlo día a día.</p>
    <div class="modulo-cabecera mkc-nav"><button class="secundario" id="mka-ant">‹</button><h3>${mkc.anio}</h3><button class="secundario" id="mka-sig">›</button>
      <button class="secundario" id="mka-hoy">Este año</button><button id="mkc-nueva">➕ Campaña propia</button></div>
    <div class="mka-grid">${meses.join("")}</div>
    <div id="mkc-detalle"></div>
    ${mkAhoraToca(d)}
    <h3>Por decidir</h3>
    ${d.por_decidir.length ? `<div class="mk-tarjetas">${d.por_decidir.map((c) => `<button class="mk-tarjeta" data-camp="${c.id}">
      <b>${esc(c.titulo)}</b><span class="mk-estado mk-falta">${fechaCorta(c.inicio)} → ${fechaCorta(c.fin)}</span><span>${esc(c.foco)}</span></button>`).join("")}</div>` : `<p class="nota">No hay propuestas pendientes.</p>`}`;
  $("#mka-ant").addEventListener("click", () => mkCampanasAnio(caja, mkc.anio - 1));
  $("#mka-sig").addEventListener("click", () => mkCampanasAnio(caja, mkc.anio + 1));
  $("#mka-hoy").addEventListener("click", () => mkCampanasAnio(caja, Number(d.hoy.slice(0, 4))));
  $("#mkc-nueva").addEventListener("click", () => mkNuevaCampana(caja));
  $$("[data-mes]", caja).forEach((b) => b.addEventListener("click", () => mkCampanas(caja, b.dataset.mes)));
  $$("[data-camp]", caja).forEach((x) => x.addEventListener("click", () => {
    const c = [...d.campanas, ...d.por_decidir, ...(d.ahora || [])].find((y) => String(y.id) === x.dataset.camp);
    if (c) mkAbrirCampana(caja, c);
  }));
  if (mkc.abierta) {
    const c = [...d.campanas, ...d.por_decidir, ...(d.ahora || [])].find((y) => y.id === mkc.abierta);
    if (c) mkAbrirCampana(caja, c, false);
  }
}

async function mkCampanas(caja, mes) {
  if (!mes && mkc.vista === "anio") return mkCampanasAnio(caja);
  mkc.vista = "mes";
  mkc.mes = mes || mkc.mes || "";
  let d;
  try { d = await api(`/marketing/campanas${mkc.mes ? `?mes=${mkc.mes}` : ""}`); } catch (err) { return error(caja, err); }
  mkc.datos = d;
  mkc.mes = d.mes;
  const [a, m] = d.mes.split("-").map(Number);
  const primero = new Date(a, m - 1, 1);
  const huecos = (primero.getDay() + 6) % 7;
  const dias = new Date(a, m, 0).getDate();
  const nombreMes = primero.toLocaleDateString("es-ES", { month: "long", year: "numeric" });
  const celdas = [];
  for (let i = 0; i < huecos; i++) celdas.push(`<div class="mkc-dia mkc-vacio"></div>`);
  for (let n = 1; n <= dias; n++) {
    const f = `${d.mes}-${String(n).padStart(2, "0")}`;
    const fest = d.dias.filter((x) => x.fecha === f);
    const camp = d.campanas.filter((c) => c.inicio <= f && c.fin >= f);
    const fases = mkFasesDelDia(d, f);
    celdas.push(`<div class="mkc-dia ${f === d.hoy ? "mkc-hoy" : ""}"><b>${n}</b>
      ${fest.map((x) => `<span class="mkc-fest ${x.tipo === "media" ? "mkc-media" : ""}" title="${esc(x.nombre)}">${esc(x.nombre)}</span>`).join("")}
      ${camp.slice(0, 3).map((c) => `<button class="mkc-chip mkc-${c.estado} ${c.evento === f ? "mkc-evento" : ""}" data-camp="${c.id}" title="${esc(c.titulo)}">${c.inicio === f || n === 1 ? esc(c.titulo) : "&nbsp;"}</button>`).join("")}
      ${fases.slice(0, 2).map(({ c, x }) => `<button class="mkc-chip mkc-fase mkc-f-${x.id}" data-camp="${c.id}" title="${esc(x.nombre + ": " + c.titulo)}">${x.desde === f || n === 1 ? esc(x.nombre + " · " + c.titulo) : "&nbsp;"}</button>`).join("")}</div>`);
  }
  const maxIdx = Math.max(1.4, ...d.estacionalidad.map((e) => e.indice));
  const MES_CORTO = ["", "E", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
  caja.innerHTML = `
    <p class="nota">OlivIA propone qué anunciar mirando fechas señaladas, tus festivos y lo que se vendió esos meses en los últimos 3 años. Tú apruebas y compartes: nada se publica solo (salvo el banner de la web si lo marcas).</p>
    ${d.estacionalidad.length ? `<div class="mkc-estac" title="Ventas medias de cada mes respecto a un mes normal">${d.estacionalidad.map((e) =>
      `<div class="mkc-barra-mes ${e.mes === m ? "mkc-actual" : ""}" title="${new Date(2000, e.mes - 1).toLocaleDateString("es-ES", { month: "long" })}: ${euros(e.media)} de media (${Math.round(e.indice * 100)} % de un mes normal)">
        <span style="height:${Math.round(e.indice / maxIdx * 100)}%" class="${e.indice < 0.9 ? "mkc-flojo" : e.indice > 1.1 ? "mkc-fuerte" : ""}"></span><i>${MES_CORTO[e.mes]}</i></div>`).join("")}</div>` : ""}
    <div class="modulo-cabecera mkc-nav">
      <button class="secundario" id="mkc-anio">← Año</button><button class="secundario" id="mkc-ant">‹</button><h3>${esc(nombreMes)}</h3><button class="secundario" id="mkc-sig">›</button>
      <button class="secundario" id="mkc-hoy">Hoy</button><button id="mkc-nueva">➕ Campaña propia</button></div>
    <div class="mkc-cab"><span>L</span><span>M</span><span>X</span><span>J</span><span>V</span><span>S</span><span>D</span></div>
    <div class="mkc-grid">${celdas.join("")}</div>
    <div id="mkc-detalle"></div>
    ${mkAhoraToca(d)}
    <h3>Por decidir</h3>
    ${d.por_decidir.length ? `<div class="mk-tarjetas">${d.por_decidir.map((c) => `<button class="mk-tarjeta" data-camp="${c.id}">
      <b>${esc(c.titulo)}</b><span class="mk-estado mk-falta">${fechaCorta(c.inicio)} → ${fechaCorta(c.fin)}</span>
      <span>${esc(c.foco)}</span></button>`).join("")}</div>` : `<p class="nota">No hay propuestas pendientes.</p>`}`;
  const mover = (delta) => { const x = new Date(a, m - 1 + delta, 1); mkCampanas(caja, mkIso(x).slice(0, 7)); };
  $("#mkc-anio").addEventListener("click", () => mkCampanasAnio(caja, a));
  $("#mkc-ant").addEventListener("click", () => mover(-1));
  $("#mkc-sig").addEventListener("click", () => mover(1));
  $("#mkc-hoy").addEventListener("click", () => mkCampanas(caja, d.hoy.slice(0, 7)));
  $("#mkc-nueva").addEventListener("click", () => mkNuevaCampana(caja));
  $$("[data-camp]", caja).forEach((x) => x.addEventListener("click", () => {
    const c = [...d.campanas, ...d.por_decidir, ...(d.ahora || [])].find((y) => String(y.id) === x.dataset.camp);
    if (c) mkAbrirCampana(caja, c);
  }));
  if (mkc.abierta) {
    const c = [...d.campanas, ...d.por_decidir, ...(d.ahora || [])].find((y) => y.id === mkc.abierta);
    if (c) mkAbrirCampana(caja, c, false);
  }
}

function mkNuevaCampana(caja) {
  const hoy = mkc.datos.hoy;
  $("#mkc-detalle").innerHTML = `<form class="tarjeta mk-form" id="mkc-form-nueva"><h3 class="mk-ancho">Campaña propia</h3>
    <label>Título <input name="titulo" required maxlength="160"></label>
    <label>Desde <input name="inicio" type="date" value="${hoy}" required></label>
    <label>Hasta <input name="fin" type="date" value="${hoy}" required></label>
    <div><button type="submit">Crear</button> <span class="error" id="mkc-err"></span></div></form>`;
  $("#mkc-form-nueva").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const c = await api("/marketing/campanas", { method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(e.target))) });
      mkc.abierta = c.id;
      mkc.vista = "mes"; mkCampanas(caja, c.inicio.slice(0, 7));
    } catch (err) { $("#mkc-err").textContent = err.message; }
  });
  $("#mkc-detalle").scrollIntoView({ behavior: "smooth" });
}

async function mkBlob(ruta) {
  const r = await fetch(API + ruta, { headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
  if (!r.ok) { let m = `Error ${r.status}`; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  return r.blob();
}

function mkAbrirCampana(caja, c, desplazar = true) {
  mkc.abierta = c.id;
  const cuerpo = $("#mkc-detalle");
  const tarjetaRegalo = c.foco === "Tarjeta regalo";
  cuerpo.innerHTML = `<div class="tarjeta mkc-ficha">
    <div class="mkc-ficha-cab"><h3>${esc(c.titulo)}</h3><span class="mk-estado mk-${c.estado === "aprobada" ? "listo" : c.estado === "propuesta" ? "falta" : "cuenta"}">${MK_ESTADO_CAMP[c.estado]}</span>
      <button class="secundario" id="mkc-cerrar">✕</button></div>
    ${c.motivo ? `<p class="nota">💡 ${esc(c.motivo)}</p>` : ""}
    <div class="mkc-cols">
      <form id="mkc-form" class="mk-form mkc-form">
        <label>Desde <input name="inicio" type="date" value="${c.inicio}"></label>
        <label>Hasta <input name="fin" type="date" value="${c.fin}"></label>
        <div class="mk-ancho mkc-fases"><b>Antes de empezar</b>
          <ol>${(c.fases || []).map((x) => `<li class="mkc-f-${x.id} ${x.desde <= mkc.datos.hoy && mkc.datos.hoy <= x.hasta ? "mkc-fase-ahora" : ""}"><b>${esc(x.nombre)}</b> ${fechaCorta(x.desde)} → ${fechaCorta(x.hasta)} (${x.dias} d)</li>`).join("")}
            <li><b>Campaña</b> ${fechaCorta(c.inicio)} → ${fechaCorta(c.fin)}</li></ol>
          <span class="mkc-botones"><label>Creación (días) <input name="dias_creacion" type="number" min="0" max="60" value="${c.dias_fases?.creacion ?? 0}"></label>
          <label>Ejecución (días) <input name="dias_ejecucion" type="number" min="0" max="60" value="${c.dias_fases?.ejecucion ?? 0}"></label>
          <label>Puesta en marcha (días) <input name="dias_puesta" type="number" min="0" max="60" value="${c.dias_fases?.puesta ?? 0}"></label></span></div>
        <label class="mk-ancho">Titular del anuncio <input name="gancho" maxlength="160" value="${esc(c.gancho)}"></label>
        <label class="mk-ancho">Subtítulo <input name="subtitulo" maxlength="200" value="${esc(c.subtitulo)}"></label>
        <label>Qué se anuncia <input name="foco" maxlength="160" value="${esc(c.foco)}"></label>
        <label>Oferta (la decides tú) <input name="oferta" maxlength="120" value="${esc(c.oferta)}" placeholder="p. ej. 2.ª sesión −20 %"></label>
        <label class="mk-ancho">Mi foto para esta campaña <span class="mkc-botones"><input type="file" id="mkc-archivo" accept="image/*">
          ${c.foto_propia ? `<button type="button" class="secundario" id="mkc-quitar-foto">Quitar mi foto</button>` : ""}</span>
          <small class="nota">${c.foto_propia ? "Se usa tu foto en el post, story, cartel, banner y vídeo." : "Sin foto propia se usa la del centro elegida abajo."}</small></label>
        <label>Foto del centro <select name="foto">${mkc.datos.fotos.map((f) => `<option value="${f.clave}" ${f.clave === c.foto ? "selected" : ""}>${esc(f.nombre)}</option>`).join("")}</select></label>
        <label class="mk-ancho">Tu diseño de esta campaña en Canva (opcional) <input name="canva" type="url" maxlength="300" value="${esc(c.canva)}" placeholder="https://www.canva.com/design/..."></label>
        <label class="mk-ancho">Texto del post / mensaje <textarea name="texto" rows="7" maxlength="2000">${esc(c.texto)}</textarea></label>
        <label class="mk-ancho"><span><input type="checkbox" name="web" ${c.web ? "checked" : ""} ${c.estado === "aprobada" ? "" : "disabled"}> Mostrar banner en la web mientras dure (solo aprobada)</span></label>
        <div class="mk-ancho mkc-botones">
          <button type="submit" data-estado="${c.estado === "aprobada" ? "aprobada" : "propuesta"}">Guardar y ver anuncio</button>
          ${c.estado !== "aprobada" ? `<button type="submit" data-estado="aprobada">✅ Aprobar</button>` : `<button type="submit" data-estado="propuesta" class="secundario">Volver a propuesta</button>`}
          ${c.estado !== "descartada" ? `<button type="submit" data-estado="descartada" class="secundario">Descartar</button>` : ""}
          <button type="button" class="secundario" id="mkc-ia" title="Cuesta unos céntimos">✨ Redactar con IA</button>
          <span class="error" id="mkc-err"></span></div>
      </form>
      <div class="mkc-vista">
        <div class="pestanas">${MK_FORMATOS.map(([id, txt]) => `<button class="secundario ${id === mkc.formato ? "activa" : ""}" data-fmt="${id}">${txt}</button>`).join("")}</div>
        <div class="mkc-botones mkc-canva"><b>Canva:</b>
          ${c.canva ? `<a class="boton" target="_blank" rel="noopener" href="${esc(c.canva)}">🎨 Abrir mi diseño</a>` : ""}
          ${MK_CANVA.map(([n, id]) => `<a class="boton secundario" target="_blank" rel="noopener" href="https://www.canva.com/design?create=true&template=${id}">Nuevo ${n}</a>`).join("")}</div>
        <div id="mkc-img" class="mkc-img nota">Cargando…</div>
        <div class="mkc-botones" id="mkc-acciones"></div>
      </div></div></div>`;
  $("#mkc-archivo").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    $("#mkc-err").textContent = "Subiendo la foto…";
    try {
      const r = await fetch(`${API}/marketing/campanas/${c.id}/foto`, { method: "POST", body: f, headers: { Authorization: `Bearer ${localStorage.getItem("pase")}`, "Content-Type": f.type || "application/octet-stream" } });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Error ${r.status}`);
      const n = await r.json();
      await mkRefrescar(caja);
      mkAbrirCampana(caja, n, false);
    } catch (err) { $("#mkc-err").textContent = err.message; }
  });
  $("#mkc-quitar-foto")?.addEventListener("click", async () => {
    const n = await api(`/marketing/campanas/${c.id}/foto`, { method: "DELETE" });
    await mkRefrescar(caja);
    mkAbrirCampana(caja, n, false);
  });
  $("#mkc-cerrar").addEventListener("click", () => { mkc.abierta = null; cuerpo.innerHTML = ""; });
  $("#mkc-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const datos = Object.fromEntries([...new FormData(f)].filter(([k]) => k !== "web"));
    datos.web = !!f.web.checked;
    datos.estado = e.submitter?.dataset.estado || c.estado;
    try {
      const nueva = await api(`/marketing/campanas/${c.id}`, { method: "PUT", body: JSON.stringify(datos) });
      if (nueva.estado === "descartada") { mkc.abierta = null; return mkRefrescar(caja); }
      await mkRefrescar(caja);
      if (!mkc.abierta) mkAbrirCampana(caja, nueva);
    } catch (err) { $("#mkc-err").textContent = err.message; }
  });
  $("#mkc-ia").addEventListener("click", async (e) => {
    e.target.disabled = true; $("#mkc-err").textContent = "Escribiendo…";
    try {
      const r = await api(`/marketing/campanas/${c.id}/redactar`, { method: "POST" });
      const f = $("#mkc-form");
      f.gancho.value = r.gancho; f.subtitulo.value = r.subtitulo; f.texto.value = r.texto;
      $("#mkc-err").textContent = "Revisa el texto y pulsa Guardar.";
    } catch (err) { $("#mkc-err").textContent = err.message; }
    e.target.disabled = false;
  });
  $$("[data-fmt]", cuerpo).forEach((b) => b.addEventListener("click", () => { mkc.formato = b.dataset.fmt; mkAbrirCampana(caja, c, false); }));
  mkPintarAnuncio(c);
  if (desplazar) cuerpo.scrollIntoView({ behavior: "smooth" });
}

async function mkPintarAnuncio(c) {
  const [, nombre, tipo, ext] = MK_FORMATOS.find((f) => f[0] === mkc.formato);
  const caja = $("#mkc-img"), acc = $("#mkc-acciones");
  try {
    const blob = await mkBlob(`/marketing/campanas/${c.id}/anuncio?formato=${mkc.formato}`);
    const url = URL.createObjectURL(blob);
    caja.classList.remove("nota");
    caja.innerHTML = tipo === "application/pdf" ? `<iframe src="${url}" title="${nombre}"></iframe>` : `<img src="${url}" alt="${nombre}">`;
    const archivo = new File([blob], `${c.clave}-${mkc.formato}.${ext}`, { type: tipo });
    acc.innerHTML = `<a class="boton" href="${url}" download="${archivo.name}">⬇ Descargar</a>
      ${navigator.canShare?.({ files: [archivo] }) ? `<button id="mkc-compartir" class="secundario">📲 Compartir (WhatsApp, Instagram…)</button>` : ""}
      <button id="mkc-video" class="secundario" data-fv="story">🎬 Vídeo story / reel</button>
      <button id="mkc-video-tv" class="secundario" data-fv="tv">📺 Vídeo para la TV</button>
      <button id="mkc-copiar" class="secundario">📋 Copiar texto</button>
      <a class="boton secundario" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(c.texto)}">Texto por WhatsApp</a>
      <span class="nota" id="mkc-nota"></span>`;
    $("#mkc-compartir")?.addEventListener("click", () => navigator.share({ files: [archivo], text: c.texto }).catch(() => {}));
    $("#mkc-copiar").addEventListener("click", () => navigator.clipboard.writeText(c.texto).then(() => { $("#mkc-nota").textContent = "Texto copiado."; }));
    const hacerVideo = async (e) => {
      const fv = e.target.dataset.fv;
      e.target.disabled = true; $("#mkc-nota").textContent = "Creando el vídeo (unos segundos)…";
      try {
        const v = await mkBlob(`/marketing/campanas/${c.id}/video?formato=${fv}`);
        const vurl = URL.createObjectURL(v);
        caja.innerHTML = `<video src="${vurl}" controls playsinline autoplay muted loop></video>`;
        const vf = new File([v], `${c.clave}-${fv}.mp4`, { type: "video/mp4" });
        acc.insertAdjacentHTML("afterbegin", `<a class="boton" href="${vurl}" download="${vf.name}">⬇ Descargar vídeo</a>
          ${navigator.canShare?.({ files: [vf] }) ? `<button id="mkc-compvideo" class="secundario">📲 Compartir vídeo</button>` : ""}`);
        $("#mkc-compvideo")?.addEventListener("click", () => navigator.share({ files: [vf], text: c.texto }).catch(() => {}));
        $("#mkc-nota").textContent = "";
      } catch (err) { $("#mkc-nota").textContent = err.message; }
      e.target.disabled = false;
    };
    $("#mkc-video").addEventListener("click", hacerVideo);
    $("#mkc-video-tv").addEventListener("click", hacerVideo);
  } catch (err) { caja.textContent = err.message; }
}


// --- Estados de WhatsApp ---------------------------------------------------------------------
// WhatsApp no deja publicar estados por la API oficial: aquí se prepara la pieza y se comparte desde el móvil.

const mke = { foto_b64: null, url: null };

function mkLeerFoto(archivo) {
  return new Promise((ok, mal) => {
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, 1600 / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      ok(c.toDataURL("image/jpeg", 0.88).split(",")[1]);
    };
    img.onerror = () => mal(new Error("No se puede leer esa foto"));
    img.src = URL.createObjectURL(archivo);
  });
}

const MKE_ELEM = [["logo", "Logo"], ["gancho", "Titular"], ["subtitulo", "Subtítulo"], ["oferta", "Oferta"], ["pie", "Web y teléfono"]];

async function mkEstados(caja) {
  let fotos, logos;
  try { [fotos, logos] = await Promise.all([api("/marketing/estados/fotos"), api("/marketing/estados/logos")]); } catch (err) { return error(caja, err); }
  mke.foto_b64 = null; mke.pos = {}; mke.cajas = null;
  caja.innerHTML = `<div class="tarjeta"><p class="nota">WhatsApp no permite publicar estados desde programas: OlivIA te prepara la imagen o el vídeo
    y lo compartes desde tu móvil (📲 Compartir → WhatsApp → Mi estado). En el ordenador, descárgalo y súbelo desde WhatsApp.
    <b>Arrastra</b> cualquier elemento sobre la imagen para moverlo.</p>
    <div class="mkc-cols">
      <form id="mke-form" class="mk-form mkc-form">
        <label class="mk-ancho">Idea para la IA (opcional) <input id="mke-idea" maxlength="400" placeholder="p. ej. última semana de láser con huecos"></label>
        <label class="mk-ancho">Titular <input name="gancho" maxlength="160" placeholder="p. ej. Hoy hay huecos de última hora"></label>
        <label class="mk-ancho">Subtítulo <input name="subtitulo" maxlength="200"></label>
        <label class="mk-ancho">Oferta (la decides tú) <input name="oferta" maxlength="120" placeholder="p. ej. 2.ª sesión −20 %"></label>
        <label class="mk-ancho">Texto del estado (pie, para copiar) <textarea name="texto" rows="3" maxlength="600"></textarea></label>
        <label class="mk-ancho">Pie (reserva y teléfono) <input name="pie" maxlength="120" value="Reserva en Selfie Beauty  ·  954 424 813"></label>
        <div class="mk-ancho mkc-botones"><b>Mostrar:</b>${MKE_ELEM.map(([k, n]) => `<label><input type="checkbox" data-el="${k}" checked> ${n}</label>`).join(" ")}</div>
        <label>Logo <select name="logo">${logos.map((l) => `<option value="${l.clave}">${esc(l.nombre)}</option>`).join("")}</select></label>
        <label>Tamaño del logo <input type="range" name="escala_logo" min="0.4" max="2" step="0.1" value="1"></label>
        <label>Tamaño del texto <input type="range" name="escala_texto" min="0.5" max="1.6" step="0.1" value="1"></label>
        <label class="mk-ancho">Mi foto <input type="file" id="mke-archivo" accept="image/*"></label>
        <label>Foto del centro <select name="foto">${fotos.map((f) => `<option value="${f.clave}">${esc(f.nombre)}</option>`).join("")}</select></label>
        <div class="mk-ancho mkc-botones"><button type="submit">Ver estado</button>
          <button type="button" class="secundario" id="mke-ia" title="Cuesta unos céntimos">✨ Crear textos con IA</button>
          <button type="button" class="secundario" id="mke-canva" title="Abre Canva con la plantilla de story y copia el texto">🎨 Hacer en Canva (estado)</button>
          <button type="button" class="secundario" id="mke-reset">↺ Recolocar todo</button>
          <button type="button" class="secundario" id="mke-video" title="El vídeo usa la colocación automática">🎬 Hacer vídeo animado</button>
          <span class="error" id="mke-err"></span></div>
      </form>
      <div class="mkc-vista"><div id="mke-img" class="mkc-img nota">Pulsa «Ver estado».</div>
        <div id="mke-acc" class="mkc-botones"></div></div></div></div>`;
  const form = $("#mke-form", caja), err = (t) => { $("#mke-err", caja).textContent = t; };
  const datos = () => {
    const f = Object.fromEntries(new FormData(form));
    const elementos = {};
    $$("[data-el]", form).forEach((c) => { elementos[c.dataset.el] = { oculto: !c.checked, ...(mke.pos[c.dataset.el] || {}) }; });
    return { gancho: f.gancho, subtitulo: f.subtitulo, oferta: f.oferta, foto: f.foto, pie: f.pie, logo: f.logo, escala_logo: Number(f.escala_logo),
      escala_texto: Number(f.escala_texto), elementos, foto_b64: mke.foto_b64 };
  };
  const pedir = async (ruta) => {
    const r = await fetch(API + ruta, { method: "POST", headers: { Authorization: `Bearer ${localStorage.getItem("pase")}`, "Content-Type": "application/json" }, body: JSON.stringify(datos()) });
    if (!r.ok) { let m = `Error ${r.status}`; try { const j = await r.json(); m = typeof j.detail === "string" ? j.detail : m; } catch {} throw new Error(m); }
    return r;
  };
  const acciones = (blob, tipo, nombre) => {
    const f = new File([blob], nombre, { type: tipo });
    $("#mke-acc", caja).innerHTML = `<a class="boton" href="${mke.url}" download="${nombre}">⬇ Descargar</a>
      ${navigator.canShare?.({ files: [f] }) ? `<button id="mke-compartir" class="secundario">📲 Compartir (WhatsApp → Mi estado)</button>` : ""}`;
    $("#mke-compartir")?.addEventListener("click", () => navigator.share({ files: [f] }).catch(() => {}));
  };
  const nuevaUrl = (blob) => { if (mke.url) URL.revokeObjectURL(mke.url); mke.url = URL.createObjectURL(blob); };
  const pintarCapas = () => {
    const cont = $("#mke-lienzo", caja), img = cont && $("img", cont);
    if (!img || !mke.cajas) return;
    for (const [k, [x, y, w, h]] of Object.entries(mke.cajas)) {
      const d = document.createElement("div");
      d.className = "mke-caja"; d.title = "Arrastra para mover";
      Object.assign(d.style, { position: "absolute", left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%`,
        outline: "1px dashed rgba(255,255,255,.7)", cursor: "move", touchAction: "none" });
      d.addEventListener("pointerdown", (e) => {
        e.preventDefault(); d.setPointerCapture(e.pointerId);
        const r = img.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY;
        const mover = (ev) => { d.style.left = `${(x + (ev.clientX - x0) / r.width) * 100}%`; d.style.top = `${(y + (ev.clientY - y0) / r.height) * 100}%`; };
        const soltar = (ev) => {
          d.removeEventListener("pointermove", mover); d.removeEventListener("pointerup", soltar);
          if (Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) < 4) return;
          mke.pos[k] = { x: Math.round((x + (ev.clientX - x0) / r.width) * 1000) / 1000, y: Math.round((y + (ev.clientY - y0) / r.height) * 1000) / 1000 };
          ver();
        };
        d.addEventListener("pointermove", mover); d.addEventListener("pointerup", soltar);
      });
      cont.appendChild(d);
    }
  };
  const ver = async () => {
    err(""); const b = form.querySelector("[type=submit]"); b.disabled = true;
    try {
      const r = await pedir("/marketing/estados/imagen");
      mke.cajas = JSON.parse(r.headers.get("X-Cajas") || "{}");
      const blob = await r.blob();
      nuevaUrl(blob);
      const c = $("#mke-img", caja); c.classList.remove("nota");
      c.innerHTML = `<div id="mke-lienzo" style="position:relative;display:inline-block;max-width:100%"><img src="${mke.url}" alt="Estado" style="display:block;max-width:100%;max-height:70vh"></div>`;
      const img = $("#mke-lienzo img", caja);
      if (img.complete) pintarCapas(); else img.addEventListener("load", pintarCapas);
      acciones(blob, "image/jpeg", "estado.jpg");
    } catch (e) { err(e.message); }
    b.disabled = false;
  };
  $("#mke-archivo", caja).addEventListener("change", async (e) => {
    try { mke.foto_b64 = e.target.files[0] ? await mkLeerFoto(e.target.files[0]) : null; } catch (x) { err(x.message); }
  });
  form.addEventListener("submit", (e) => { e.preventDefault(); ver(); });
  form.addEventListener("change", (e) => { if (e.target.matches("[data-el], [name=pie], [name=logo], [name=escala_logo], [name=escala_texto], [name=foto]") && mke.cajas) ver(); });
  $("#mke-reset", caja).addEventListener("click", () => { mke.pos = {}; ver(); });
  $("#mke-ia", caja).addEventListener("click", async (e) => {
    e.target.disabled = true; err("Escribiendo…");
    try {
      const r = await api("/marketing/estados/redactar", { method: "POST", body: JSON.stringify({ idea: $("#mke-idea", caja).value }) });
      form.gancho.value = r.gancho; form.subtitulo.value = r.subtitulo; form.texto.value = r.texto;
      await ver();
    } catch (x) { err(x.message); }
    e.target.disabled = false;
  });
  $("#mke-canva", caja).addEventListener("click", () => {
    const d = datos(), t = [d.gancho, d.subtitulo, d.oferta, form.texto.value].filter(Boolean).join("\n");
    if (t) navigator.clipboard?.writeText(t).catch(() => {});
    err(t ? "Texto copiado: pégalo en Canva." : "");
    window.open("https://www.canva.com/design?create=true&template=EAHeTzNLyZY", "_blank", "noopener");
  });
  $("#mke-video", caja).addEventListener("click", async (e) => {
    e.target.disabled = true; err("Creando el vídeo (unos segundos)…");
    try {
      const blob = await (await pedir("/marketing/estados/video")).blob();
      nuevaUrl(blob);
      $("#mke-img", caja).classList.remove("nota");
      $("#mke-img", caja).innerHTML = `<video src="${mke.url}" controls playsinline autoplay muted loop></video>`;
      acciones(blob, "video/mp4", "estado.mp4"); err("");
    } catch (x) { err(x.message); }
    e.target.disabled = false;
  });
}


// --- Fondos de temporada ---------------------------------------------------------------------
// Las fechas por defecto salen de temporada.js (Semana Santa, Feria y Rocío se calculan solas cada año).

async function mkFondos(caja, anio = new Date().getFullYear()) {
  const T = window.OliviaTemporadas;
  if (!T) { caja.innerHTML = `<p class="error">No se ha cargado el calendario de temporadas.</p>`; return; }
  let cambios;
  try { cambios = await api("/marketing/temporadas"); } catch (err) { return error(caja, err); }
  const vigente = T.vigente(new Date(), cambios);
  const nombre = Object.fromEntries(T.ventanas(anio, {}).map((v) => [v.id, v.nombre]));
  const filas = T.ventanas(anio, cambios).map((v) => {
    const cambiada = v.desde !== v.defecto[0] || v.hasta !== v.defecto[1];
    return `<tr data-id="${v.id}" data-d0="${v.defecto[0]}" data-d1="${v.defecto[1]}">
      <td><label><input type="checkbox" class="fd-activa" ${v.activa ? "checked" : ""}> <b>${esc(v.nombre)}</b></label>
        ${vigente === v.id ? `<span class="mk-estado mk-listo">Ahora</span>` : ""}</td>
      <td><input type="date" class="fd-desde" value="${v.desde}"></td>
      <td><input type="date" class="fd-hasta" value="${v.hasta}"></td>
      <td class="nota">${cambiada ? "Cambiada" : "Automática"}</td>
      <td><button type="button" class="secundario fd-ver ${T.viendo() === v.id ? "activa" : ""}" data-ver="${v.id}">${T.viendo() === v.id ? "Viendo" : "Ver"}</button></td></tr>`;
  }).join("");
  caja.innerHTML = `<div class="tarjeta fd-tarjeta">
    <h3>Fondos y adornos de temporada · ${anio}</h3>
    <p class="nota">Cambian solos por fechas en esta app, en las reservas y en la web. Semana Santa, Feria y Rocío se calculan cada año. Cambia las fechas de ${anio} o apaga una temporada. «Ver» prueba una temporada en este dispositivo (nieve, luces y la mascota); se quita con «Dejar de ver» o al recargar. Cada persona puede apagar el adorno en su dispositivo con el botón «Adorno» de la barra.</p>
    <p><button class="secundario" id="fd-ant">‹ ${anio - 1}</button> <button class="secundario" id="fd-sig">${anio + 1} ›</button></p>
    <table class="fd-tabla"><thead><tr><th>Temporada</th><th>Desde</th><th>Hasta</th><th></th><th>Probar</th></tr></thead><tbody>${filas}</tbody></table>
    <p><button id="fd-guardar">Guardar</button> <button class="secundario" id="fd-restablecer">Volver a las fechas automáticas</button> <button class="secundario" id="fd-dejar" ${T.viendo() ? "" : "hidden"}>Dejar de ver</button> <span class="nota" id="fd-msg"></span></p>
  </div>`;
  $("#fd-ant", caja).addEventListener("click", () => mkFondos(caja, anio - 1));
  $("#fd-sig", caja).addEventListener("click", () => mkFondos(caja, anio + 1));
  $$(".fd-ver", caja).forEach((b) => b.addEventListener("click", () => { T.ver(b.dataset.ver); mkFondos(caja, anio); }));
  $("#fd-dejar", caja).addEventListener("click", () => { T.ver(""); mkFondos(caja, anio); });
  const guardar = async (nuevo) => {
    try {
      const g = await api("/marketing/temporadas", { method: "PUT", body: JSON.stringify(nuevo) });
      T.fijar(g);
      mkFondos(caja, anio);
    } catch (err) { $("#fd-msg", caja).textContent = err.message; }
  };
  $("#fd-guardar", caja).addEventListener("click", () => {
    const nuevo = JSON.parse(JSON.stringify(cambios));
    $$("tr[data-id]", caja).forEach((tr) => {
      const id = tr.dataset.id, d = $(".fd-desde", tr).value, h = $(".fd-hasta", tr).value;
      const c = nuevo[id] || {};
      if ($(".fd-activa", tr).checked) delete c.activa; else c.activa = false;
      if (d && h && (d !== tr.dataset.d0 || h !== tr.dataset.d1)) c[String(anio)] = [d, h]; else delete c[String(anio)];
      if (Object.keys(c).length) nuevo[id] = c; else delete nuevo[id];
    });
    guardar(nuevo);
  });
  $("#fd-restablecer", caja).addEventListener("click", () => {
    const nuevo = JSON.parse(JSON.stringify(cambios));
    Object.keys(nuevo).forEach((id) => { delete nuevo[id][String(anio)]; if (!Object.keys(nuevo[id]).length) delete nuevo[id]; });
    guardar(nuevo);
  });
}
