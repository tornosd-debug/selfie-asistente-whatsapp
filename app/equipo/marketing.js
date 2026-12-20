// Marketing: embudo, reseñas de Google, cumpleaños, tarjetas regalo, Instagram, página web y app de clientes.
// Nada se envía solo: el botón verde abre WhatsApp con el texto escrito y lo manda la persona (gratis).
"use strict";

const mk = { pestana: "inicio", resumen: null, ajustes: null, tarjeta: null };
const MK_PESTANAS = [
  ["inicio", "Resumen"], ["embudo", "Embudo", true], ["resenas", "Reseñas Google"], ["cumple", "Cumpleaños"],
  ["tarjetas", "Tarjeta regalo"], ["instagram", "Instagram"], ["web", "Página web"], ["app", "App clientes"],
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
  ({ inicio: mkInicio, embudo: mkEmbudo, resenas: mkResenas, cumple: mkCumple, tarjetas: mkTarjetas,
    instagram: mkInstagram, web: mkWeb, app: mkApp }[id] || mkInicio)(caja);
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
    ["embudo", "Embudo", "listo", "Del primer mensaje a la cita, y de cliente nuevo a cliente fiel.", true],
    ["resenas", "Reseñas Google", r.enlace_resenas ? "listo" : "falta",
      r.enlace_resenas ? `${r.resenas_pedidas_30_dias} pedidas en 30 días.` : "Falta pegar el enlace de reseñas de Google."],
    ["cumple", "Cumpleaños", "listo", "Felicitación por WhatsApp con el botón verde."],
    ["tarjetas", "Tarjeta regalo", "listo", r.tarjetas_vivas ? `${r.tarjetas_vivas} activas · ${euros(r.saldo_tarjetas)} por gastar.` : "Código, saldo y canjes. Venta online: falta el TPV."],
    ["instagram", "Instagram", ig ? "listo" : "cuenta", ig ? `${ig} conversaciones en el Chat.` : "Falta conectar la cuenta de Instagram a Meta."],
    ["web", "Página web", "pendiente", "Rediseño en marcha, a la espera de tus decisiones."],
    ["app", "App clientes", "pendiente", "Puntos, invitar amigas y reservar. Después de la web."],
  ].filter((t) => !t[4] || esAdminMk());
  const ETQ = { listo: "Listo", falta: "Falta un dato", cuenta: "Necesita tu cuenta", pendiente: "Más adelante" };
  caja.innerHTML = `<div class="mk-tarjetas">${tarjetas.map(([id, titulo, est, texto]) => `
    <button class="mk-tarjeta" data-ir="${id}"><span class="mk-estado mk-${est}">${ETQ[est]}</span>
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

const ESTADO_TARJETA = { activa: "Activa", gastada: "Gastada", caducada: "Caducada", anulada: "Anulada" };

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
        <td>${fechaCorta(t.caduca)}</td><td><span class="mk-estado mk-t-${t.estado}">${ESTADO_TARJETA[t.estado]}</span></td></tr>`).join("")}</tbody></table>`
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
    <div class="modulo-cabecera"><h3>${esc(t.codigo)}</h3><span class="mk-estado mk-t-${t.estado}">${ESTADO_TARJETA[t.estado]}</span>
      <button class="secundario" id="mk-imagen-tarjeta">🖼 Ver imagen</button>
      ${t.movil_para ? botonWhatsApp(t.movil_para, textoTarjeta(t), "Enviar el código por WhatsApp") : ""}
      <button class="enlace" id="mk-cerrar-tarjeta">Cerrar</button></div>
    <p>${t.para ? `Para <b>${esc(t.para)}</b>` : ""}${t.de ? ` · de ${esc(t.de)}` : ""} · ${euros(t.importe)}${t.servicio ? ` (${esc(t.servicio)})` : ""} · le quedan <b>${euros(t.saldo)}</b>${t.caduca ? ` · caduca ${fechaCorta(t.caduca)}` : ""}</p>
    ${t.mensaje ? `<p class="nota">«${esc(t.mensaje)}»</p>` : ""}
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
  caja.innerHTML = `<div class="tarjeta mk-info">
    <p><span class="mk-estado mk-pendiente">En pausa</span></p>
    <p>La web nueva está diseñada en prototipo y espera tus decisiones: los precios buenos, la reserva propia o el enlace de Koibox, la tarjeta regalo online y si salen los nombres del equipo.</p>
    <p><a href="https://selfie-beauty.com" target="_blank" rel="noopener">Web actual</a> · <a href="https://claude.ai/artifact/LSyzhmmwn4cDTWG5KK2AD5" target="_blank" rel="noopener">Prototipo de la nueva</a></p>
    <p class="nota">Cuando esté, el chat de la web entrará también en el Chat de OlivIA.</p>
  </div>`;
}

function mkApp(caja) {
  caja.innerHTML = `<div class="tarjeta mk-info">
    <p><span class="mk-estado mk-pendiente">Más adelante</span></p>
    <h3>Qué tendrá</h3>
    <ul>
      <li>Sus citas, reservar y anular.</li>
      <li>Puntos por cada visita y regalo al llegar a X puntos.</li>
      <li>Invitar a una amiga: las dos ganan algo cuando viene.</li>
      <li>Sus bonos, lo que le queda y sus tarjetas regalo.</li>
    </ul>
    <p class="nota">Va después de la web, porque comparten la reserva y el acceso de cada cliente.</p>
  </div>`;
}
