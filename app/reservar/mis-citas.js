"use strict";
// Mi cuenta: crear cuenta, entrar con el móvil y un código por WhatsApp, ver las citas próximas, cambiarlas o anularlas.
const app = document.getElementById("app");
const S = { pase: sessionStorage.getItem("clienta-pase"), fichas: [], ficha: null, citas: [] };

async function api(ruta, opciones = {}) {
  const cab = { ...(opciones.headers || {}) };
  if (S.pase) cab.Authorization = "Bearer " + S.pase;
  if (opciones.body) cab["Content-Type"] = "application/json";
  try {
    return await llamar("/api/clienta", ruta, { ...opciones, headers: cab });
  } catch (e) {
    if (e.estado === 401) { salir(); throw new Error("Vuelve a entrar con tu móvil"); }
    throw e;
  }
}
const post = (ruta, cuerpo) => api(ruta, { method: "POST", body: JSON.stringify(cuerpo) });

function salir() {
  S.pase = null; S.ficha = null;
  sessionStorage.removeItem("clienta-pase");
  entrar();
}

// Entrada
function entrar(aviso = "") {
  const tel = el("input", { type: "tel", name: "telefono", autocomplete: "tel", inputmode: "tel", placeholder: "600 000 000",
    value: localStorage.getItem("clienta-tel") || "" });
  const cod = el("input", { type: "text", name: "codigo", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6" });
  const campoCod = el("label", { class: "campo", hidden: true }, "Código de 6 cifras", cod);
  const msg = el("p", { class: "nota", role: "status" }, aviso);
  const pedir = el("button", { class: "boton", type: "button" }, "Enviarme el código por SMS");
  const ir = el("button", { class: "boton", type: "submit", hidden: true }, "Entrar");
  const wa = botonCodigoWhatsApp(() => { campoCod.hidden = false; ir.hidden = false; msg.className = "nota"; msg.textContent = AYUDA_CODIGO; cod.focus(); });
  const form = el("form", { class: "tarjeta", novalidate: true },
    el("label", { class: "campo" }, "Tu móvil", tel), pedir, wa, campoCod, ir, msg);
  app.replaceChildren(el("h1", {}, "Mi cuenta"),
    el("p", { class: "nota" }, "Entra con tu móvil. Para comprobar que eres tú, te mandamos un código por SMS."), form,
    el("p", { class: "nota" }, "¿Primera vez? ", el("button", { class: "salir", type: "button", style: "margin-top:0", onclick: registro }, "Crear mi cuenta")));
  pedir.onclick = async () => {
    msg.className = "nota"; msg.textContent = "";
    if (!tel.value.trim()) { msg.className = "error"; msg.textContent = "Escribe tu móvil."; return; }
    pedir.disabled = true;
    try {
      const r = await llamar("/api/clienta", "/codigo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ telefono: tel.value }) });
      campoCod.hidden = false; ir.hidden = false; cod.focus();
      pedir.textContent = "Enviar otro código";
      msg.textContent = T("Si ese móvil está en nuestra agenda, te llega ahora un código por #. Vale # minutos.", r && r.canal === "whatsapp" ? "WhatsApp" : "SMS", 10);
    } catch (e) { msg.className = "error"; msg.textContent = e.message; }
    setTimeout(() => { pedir.disabled = false; }, 45000);
  };
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    msg.className = "nota"; msg.textContent = "";
    ir.disabled = true;
    try {
      const r = await llamar("/api/clienta", "/entrar", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ telefono: tel.value, codigo: cod.value.trim() }) });
      S.pase = r.pase; S.fichas = r.fichas;
      sessionStorage.setItem("clienta-pase", r.pase);
      localStorage.setItem("clienta-tel", tel.value);
      if (r.fichas.length === 1) { S.ficha = r.fichas[0].id; inicio(); } else elegirFicha();
    } catch (e) { msg.className = "error"; msg.textContent = e.message; }
    ir.disabled = false;
  });
}

function elegirFicha() {
  app.replaceChildren(el("h1", {}, "¿Quién eres?"), el("p", { class: "nota" }, "Este móvil está en varias fichas."),
    el("div", { class: "opciones" }, S.fichas.map((f) => el("button", { class: "opcion", type: "button",
      onclick: () => { S.ficha = f.id; inicio(); } }, f.nombre || "Sin nombre"))));
}

// La pestaña del menú inferior decide qué se ve: «Mis citas» (#citas) o «Mi cuenta» (#cuenta)
function inicio() { if (location.hash === "#cuenta") perfilVista(); else if (location.hash === "#regalo") regaloVista(); else cargar(); }
window.addEventListener("hashchange", () => { if (S.ficha) inicio(); });

// Lista
async function cargar(aviso = "") {
  S.extrasCargados = false;
  app.replaceChildren(el("p", { class: "nota" }, "Cargando tus citas…"));
  try {
    S.citas = (await api(`/citas?ficha=${S.ficha}`)).citas;
    lista(aviso);
  } catch (e) { app.replaceChildren(el("p", { class: "error" }, e.message), el("button", { class: "boton sec", onclick: () => cargar() }, "Reintentar")); }
}

function lista(aviso = "") {
  const tarjetas = S.citas.map((c) => el("div", { class: "tarjeta cita" },
    el("div", { class: "cuando" }, `${fechaLarga(c.fecha)}, ${c.hora}`),
    el("h3", {}, c.titulo),
    el("div", { class: "nota" }, [c.profesional && T("Con #", c.profesional), c.duracion_min && duracion(c.duracion_min)].filter(Boolean).join(" · ")),
    c.se_puede_cambiar
      ? el("div", { class: "acciones" },
          el("button", { class: "boton sec", type: "button", onclick: () => cambiar(c) }, "Cambiar"),
          el("button", { class: "boton peligro", type: "button", onclick: (ev) => confirmarAnular(c, ev.currentTarget.parentNode) }, "Anular"))
      : el("p", { class: "nota" }, c.motivo || "")));
  app.replaceChildren(...[el("h1", {}, "Mis citas"),
    aviso ? el("p", { class: "nota", role: "status", style: "color:var(--ok)" }, aviso) : null,
    tarjetas.length ? tarjetas : el("div", { class: "tarjeta" }, el("p", {}, "No tienes citas próximas."),
      el("a", { class: "boton", href: "./", style: "display:inline-block;text-decoration:none" }, "Reservar cita")),
    S.extras,
    el("button", { class: "boton sec", type: "button", onclick: () => { location.hash = "#cuenta"; } }, "Mis datos y privacidad"),
    el("p", { class: "nota" }, el("a", { href: "/condiciones-pago", target: "_blank", rel: "noopener" }, "Política de cancelaciones")),
    el("br"), el("button", { class: "salir", type: "button", onclick: salir }, "Salir")].flat().filter(Boolean));
  if (!S.extrasCargados) cargarExtras();
}

// Consentimientos por firmar y bonos: se piden aparte y, si fallan, simplemente no salen.
S.extras = el("div");
S.extrasCargados = false;
async function cargarExtras() {
  S.extrasCargados = true;
  const [cons, bonos, pts, compras] = await Promise.allSettled([api(`/consentimientos?ficha=${S.ficha}`), api(`/bonos?ficha=${S.ficha}`), api(`/puntos?ficha=${S.ficha}`), api(`/compras?ficha=${S.ficha}`)]);
  const trozos = [];
  if (cons.status === "fulfilled" && (cons.value.por_firmar.length || cons.value.firmados.length)) {
    const error = el("p", { class: "error", role: "alert" });
    trozos.push(el("h2", {}, "Consentimientos"),
      cons.value.por_firmar.length ? el("p", { class: "nota" }, "Para tus próximas citas necesitamos que firmes esto antes de venir:") : null,
      ...cons.value.por_firmar.map((c) => el("div", { class: "tarjeta" }, el("b", {}, c.nombre), el("br"),
        el("span", { class: "nota" }, T("Para tu cita del #", c.citas.map(fechaLarga).join(", "))), el("div", { class: "acciones" },
          el("button", { class: "boton", type: "button", onclick: async (ev) => {
            ev.currentTarget.disabled = true;
            try { location.href = (await post(`/consentimientos/${c.plantilla_id}/firmar`, { ficha: S.ficha })).url; }
            catch (e) { error.textContent = e.message; ev.currentTarget.disabled = false; }
          } }, "Leer y firmar")))),
      ...cons.value.firmados.map((c) => el("div", { class: "tarjeta" }, el("b", {}, c.nombre), el("br"),
        el("span", { class: "nota", style: "color:var(--ok)" }, T("✓ Firmado el #", new Date(c.firmada + "T12:00:00").toLocaleDateString(window.LOCALE || "es-ES"))))), error);
  }
  if (bonos.status === "fulfilled" && bonos.value.bonos.length) {
    trozos.push(el("h2", {}, "Mis bonos"), ...bonos.value.bonos.map((b) => el("div", { class: "tarjeta" }, el("b", {}, b.nombre), el("br"),
      el("span", {}, T(b.sesiones_restantes === 1 ? "Te quedan # sesión" : "Te quedan # sesiones", b.sesiones_restantes)),
      b.servicios.length > 1 || b.servicios.some((x) => x.restantes != null)
        ? el("ul", { class: "nota" }, b.servicios.map((x) => el("li", {}, `${x.servicio}${x.restantes != null ? ": " + x.restantes : ""}`))) : null,
      b.caducidad ? el("div", { class: "nota" }, T("Caduca el #", new Date(b.caducidad + "T12:00:00").toLocaleDateString(window.LOCALE || "es-ES"))) : null)),
      el("p", { class: "nota" }, "Si algo no cuadra, díselo a tu profesional."));
  }
  if (pts.status === "fulfilled" && pts.value.activa) {
    const p = pts.value;
    trozos.unshift(el("h2", {}, "Mis puntos"), el("div", { class: "tarjeta" }, el("b", {}, `${p.saldo} puntos`), el("br"),
      el("span", {}, p.saldo >= p.puntos_premio ? `¡Tienes un premio de ${p.premio_euros} € para tu próxima visita! Díselo a tu profesional.`
        : `Te faltan ${p.faltan} para un descuento de ${p.premio_euros} €.`),
      el("div", { class: "nota" }, T(p.puntos_por_euro === 1 ? "Ganas # punto por cada euro que pagas." : "Ganas # puntos por cada euro que pagas.", p.puntos_por_euro)),
      p.puntos_amiga ? el("div", { class: "nota" }, T("Trae a una amiga: cuando venga, las dos ganáis # puntos. Que nos diga que va de tu parte.", p.puntos_amiga), p.codigo ? " " + T("Tu número de clienta es el #.", p.codigo) : null) : null));
  }
  if (compras.status === "fulfilled" && compras.value.compras.length) {
    trozos.push(el("h2", {}, "Mis últimas compras"), ...compras.value.compras.map((c) => el("div", { class: "tarjeta" },
      el("b", {}, new Date(c.fecha + "T12:00:00").toLocaleDateString(window.LOCALE || "es-ES", { day: "numeric", month: "long", year: "numeric" })),
      el("span", { style: "float:right" }, euros(c.total)), el("br"), el("span", { class: "nota" }, c.conceptos.join(" · ")))));
  }
  S.extras.replaceChildren(...trozos.filter(Boolean));
}

function confirmarAnular(c, caja) {
  const error = el("p", { class: "error", role: "alert" });
  caja.replaceChildren(el("span", {}, "¿Seguro que quieres anular esta cita? "),
    el("button", { class: "boton peligro", type: "button", onclick: async (ev) => {
      ev.currentTarget.disabled = true;
      try { await post(`/citas/${c.id}/anular`, { ficha: S.ficha }); S.citas = S.citas.filter((x) => x.id !== c.id); lista("Cita anulada."); }
      catch (e) { error.textContent = e.message; ev.currentTarget.disabled = false; }
    } }, "Sí, anular"),
    el("button", { class: "boton sec", type: "button", onclick: () => lista() }, "No"), error);
}

// Cambiar
async function cambiar(c) {
  const st = { dia: null, hora: null, profesionales: [], dias: [], desde: iso(new Date()) };
  const dias = el("div", { class: "dias", role: "group", "aria-label": "Días" });
  const horas = el("div", { class: "horas", role: "group", "aria-label": "Horas" });
  const aviso = el("p", { class: "nota" }, "Buscando disponibilidad…");
  const mas = el("button", { class: "boton sec", type: "button" }, "Ver más días");
  const ok = el("button", { class: "boton", type: "button", disabled: true }, "Confirmar el cambio");
  app.replaceChildren(el("button", { class: "atras", type: "button", onclick: () => lista() }, "‹ Volver"),
    el("h1", {}, "Cambiar cita"),
    el("div", { class: "tarjeta" }, el("b", {}, c.titulo), el("br"), T("Ahora: #, #", fechaLarga(c.fecha), c.hora)),
    dias, mas, el("h2", {}, "Horas libres"), aviso, horas, el("div", { style: "height:1rem" }), ok);
  const pintarDias = () => dias.replaceChildren(...st.dias.map((d) => {
    const f = new Date(d + "T12:00:00");
    return el("button", { class: "dia", type: "button", "aria-pressed": st.dia === d, onclick: () => elegirDia(d) },
      el("small", {}, f.toLocaleDateString(window.LOCALE || "es-ES", { weekday: "short" })), el("b", {}, String(f.getDate())),
      el("small", {}, f.toLocaleDateString(window.LOCALE || "es-ES", { month: "short" })));
  }));
  const cargarDias = async () => {
    try {
      const r = await api(`/citas/${c.id}/dias?ficha=${S.ficha}&desde=${st.desde}`);
      st.dias.push(...r.dias);
      const sig = new Date(st.desde + "T12:00:00"); sig.setDate(sig.getDate() + 14); st.desde = iso(sig);
      if (sig > new Date(Date.now() + 60 * 864e5)) mas.hidden = true;
      pintarDias();
      if (!st.dias.length && !mas.hidden) return cargarDias();
      aviso.textContent = st.dias.length ? "Elige un día para ver las horas." : "No hay horas libres próximamente. Llámanos al 954 42 48 13.";
    } catch (e) { aviso.className = "error"; aviso.textContent = e.message; }
  };
  const elegirDia = async (d) => {
    st.dia = d; st.hora = null; ok.disabled = true; pintarDias(); horas.replaceChildren();
    aviso.className = "nota"; aviso.textContent = "Buscando horas…";
    try {
      const r = await api(`/citas/${c.id}/huecos?ficha=${S.ficha}&fecha=${d}`);
      aviso.textContent = r.horas.length ? "" : "Ese día ya no queda hueco; prueba otro.";
      horas.replaceChildren(...r.horas.map((h) => el("button", { class: "hora", type: "button", "aria-pressed": false,
        onclick: (ev) => { st.hora = h.hora; st.profesionales = h.profesionales; ok.disabled = false;
          horas.querySelectorAll(".hora").forEach((b) => b.setAttribute("aria-pressed", b === ev.currentTarget)); } }, h.hora)));
    } catch (e) { aviso.className = "error"; aviso.textContent = e.message; }
  };
  mas.onclick = cargarDias;
  ok.onclick = async () => {
    ok.disabled = true; ok.textContent = "Cambiando…";
    try {
      const r = await post(`/citas/${c.id}/cambiar`, { ficha: S.ficha, fecha: st.dia, hora: st.hora, empleada_id: st.profesionales[0] });
      await cargar(T("Cita cambiada al #, #.", fechaLarga(r.fecha), r.hora));
    } catch (e) { aviso.className = "error"; aviso.textContent = e.message; ok.disabled = false; ok.textContent = "Confirmar el cambio"; }
  };
  cargarDias();
}

// Crear cuenta: móvil + código por SMS + datos; la privacidad se informa en una línea y la publicidad es aparte y va marcada por defecto (decisión de david, 30-dic-2026).
async function registro() {
  let privacidad = "";
  try { privacidad = (await llamar("/api/clienta", "/info")).privacidad_url; } catch { /* sin enlace */ }
  const campo = (etiqueta, nombre, extra = {}) => { const i = el("input", { name: nombre, ...extra }); return [el("label", { class: "campo" }, etiqueta, i), i]; };
  const [lTel, tel] = campo("Tu móvil", "telefono", { type: "tel", autocomplete: "tel", inputmode: "tel", placeholder: "600 000 000" });
  const [lCod, cod] = campo("Código de 6 cifras (te llega por SMS)", "codigo", { inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6" });
  const [lNom, nom] = campo("Nombre", "nombre", { autocomplete: "given-name", maxlength: "60" });
  const [lA1, a1] = campo("Primer apellido", "apellido1", { autocomplete: "family-name", maxlength: "60" });
  const [lA2, a2] = campo("Segundo apellido (opcional)", "apellido2", { maxlength: "60" });
  const [lMail, mail] = campo("Correo electrónico", "email", { type: "email", autocomplete: "email", maxlength: "120" });
  const [lNac, nac] = campo("Fecha de nacimiento", "fecha_nacimiento", { type: "date", autocomplete: "bday" });
  const pub = el("input", { type: "checkbox", name: "publicidad" }); pub.checked = true;
  const trampa = el("input", { name: "web", tabindex: "-1", autocomplete: "off", style: "position:absolute;left:-9999px", "aria-hidden": "true" });
  const msg = el("p", { class: "error", role: "alert" });
  const pedir = el("button", { class: "boton", type: "button" }, "Enviarme el código por SMS");
  const crear = el("button", { class: "boton", type: "submit" }, "Crear mi cuenta");
  const wa = botonCodigoWhatsApp(() => { msg.textContent = ""; lCod.hidden = false; cod.focus(); });
  const ayuda = el("p", { class: "nota" }, "Te mandamos un código por SMS. Si prefieres WhatsApp, usa el enlace de abajo.");
  const form = el("form", { class: "tarjeta", novalidate: true }, lTel, pedir, wa, ayuda, lCod, lNom, lA1, lA2, lMail, lNac,
    el("p", { class: "nota" }, "Espacios Nervión S.L. usa tus datos para gestionar tus citas y para enviarte por WhatsApp o correo información de servicios parecidos a los que usas; puedes darte de baja cuando quieras. Puedes verlos, corregirlos o borrarlos. Más información en la ",
      privacidad ? el("a", { href: privacidad, target: "_blank", rel: "noopener" }, "política de privacidad") : "política de privacidad", "."),
    el("label", { class: "campo", style: "display:flex;gap:.5rem;align-items:flex-start" }, pub,
      el("span", {}, "Quiero recibir ofertas y novedades. Puedo retirarlo cuando quiera.")),
    trampa, crear, msg);
  app.replaceChildren(el("button", { class: "atras", type: "button", onclick: () => entrar() }, "‹ Volver"),
    el("h1", {}, "Crear mi cuenta"), el("p", { class: "nota" }, "Tu cuenta es tu ficha en Selfie Beauty: sin contraseñas, entras siempre con tu móvil."), form);
  pedir.onclick = async () => {
    msg.textContent = "";
    if (!tel.value.trim()) { msg.textContent = "Escribe tu móvil."; return; }
    pedir.disabled = true;
    try {
      const r = await llamar("/api/clienta", "/codigo-alta", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ telefono: tel.value, web: trampa.value }) });
      pedir.textContent = "Enviar otro código"; lCod.hidden = false; cod.focus();
      ayuda.textContent = textoEnviado(r && r.canal);
    } catch (e) { msg.textContent = e.message; }
    setTimeout(() => { pedir.disabled = false; }, 45000);
  };
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); msg.textContent = "";
    crear.disabled = true;
    try {
      const r = await llamar("/api/clienta", "/alta", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        telefono: tel.value, codigo: cod.value.trim(), nombre: nom.value, apellido1: a1.value, apellido2: a2.value, email: mail.value,
        fecha_nacimiento: nac.value, acepta_privacidad: true, acepta_publicidad: pub.checked, web: trampa.value }) });
      S.pase = r.pase; S.fichas = r.fichas; S.ficha = r.fichas[0].id;
      sessionStorage.setItem("clienta-pase", r.pase); localStorage.setItem("clienta-tel", tel.value);
      history.replaceState(null, "", "#citas");
      cargar("¡Cuenta creada! Ya puedes reservar cuando quieras.");
    } catch (e) { msg.textContent = e.message; }
    crear.disabled = false;
  });
}

// Mis datos: ver y corregir, publicidad, descargar y pedir borrado (RGPD).
async function perfilVista(aviso = "") {
  app.replaceChildren(el("p", { class: "nota" }, "Cargando tus datos…"));
  let p;
  try { p = await api(`/perfil?ficha=${S.ficha}`); }
  catch (e) { app.replaceChildren(el("p", { class: "error" }, e.message), el("button", { class: "boton sec", onclick: () => { location.hash = "#citas"; } }, "Volver")); return; }
  const campo = (etiqueta, nombre, valor, extra = {}) => { const i = el("input", { name: nombre, value: valor || "", ...extra }); return [el("label", { class: "campo" }, etiqueta, i), i]; };
  const [lNom, nom] = campo("Nombre", "nombre", p.nombre, { maxlength: "60" });
  const [lA1, a1] = campo("Primer apellido", "apellido1", p.apellido1, { maxlength: "60" });
  const [lA2, a2] = campo("Segundo apellido", "apellido2", p.apellido2, { maxlength: "60" });
  const [lMail, mail] = campo("Correo electrónico", "email", p.email, { type: "email", maxlength: "120" });
  const [lNac, nac] = campo("Fecha de nacimiento", "fecha_nacimiento", p.fecha_nacimiento, { type: "date" });
  const pub = el("input", { type: "checkbox", name: "publicidad" }); pub.checked = p.acepta_publicidad;
  const msg = el("p", { class: aviso ? "nota" : "error", role: "status", style: aviso ? "color:var(--ok)" : "" }, aviso);
  const guardar = el("button", { class: "boton", type: "submit" }, "Guardar cambios");
  const form = el("form", { class: "tarjeta", novalidate: true }, lNom, lA1, lA2, lMail, lNac,
    el("p", { class: "nota" }, `Móvil: ${p.movil}. Para cambiarlo, llámanos al 954 42 48 13.`),
    el("label", { class: "campo", style: "display:flex;gap:.5rem;align-items:flex-start" }, pub,
      el("span", {}, "Quiero recibir ofertas y novedades.")), guardar, msg);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); msg.className = "error"; msg.style.color = ""; msg.textContent = ""; guardar.disabled = true;
    try {
      await api("/perfil", { method: "PUT", body: JSON.stringify({ ficha: S.ficha, nombre: nom.value, apellido1: a1.value, apellido2: a2.value,
        email: mail.value, fecha_nacimiento: nac.value, acepta_publicidad: pub.checked }) });
      msg.className = "nota"; msg.style.color = "var(--ok)"; msg.textContent = "Datos guardados.";
    } catch (e) { msg.textContent = e.message; }
    guardar.disabled = false;
  });
  const estado = el("p", { class: "nota", role: "status" });
  const descargar = el("button", { class: "boton sec", type: "button", onclick: async (ev) => {
    ev.currentTarget.disabled = true; estado.textContent = "";
    try {
      const d = await api(`/datos?ficha=${S.ficha}`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
      el("a", { href: url, download: "mis-datos-selfie-beauty.json" }).click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { estado.className = "error"; estado.textContent = e.message; }
    ev.currentTarget.disabled = false;
  } }, "Descargar mis datos");
  const pedirX = (tipo, texto) => el("button", { class: "boton sec", type: "button", onclick: async (ev) => {
    if (!confirm(texto)) return;
    ev.currentTarget.disabled = true;
    try { estado.className = "nota"; estado.textContent = (await post("/solicitud-privacidad", { ficha: S.ficha, tipo })).mensaje; }
    catch (e) { estado.className = "error"; estado.textContent = e.message; ev.currentTarget.disabled = false; }
  } }, texto);
  app.replaceChildren(el("button", { class: "atras", type: "button", onclick: () => { location.hash = "#citas"; } }, "‹ Volver"), el("h1", {}, "Mis datos"), form,
    el("h2", {}, "Privacidad"),
    el("p", { class: "nota" }, "Tienes derecho a recibir una copia de tus datos, a pedir que se borren o a limitar su uso. Algunos datos (facturas, consentimientos firmados y datos de salud) debemos conservarlos por ley durante un tiempo."),
    el("div", { class: "acciones" }, descargar, pedirX("datos_salud", "Recibir mis datos de salud y DNI"),
      pedirX("limitar", "Limitar o oponerme al uso de mis datos"), pedirX("borrar", "Borrar mi cuenta y mis datos")), estado);
}

// Regalar una tarjeta: ya eres clienta, así que no pedimos tus datos; solo para quién es, de parte de quién y qué vale.
async function regaloVista() {
  app.replaceChildren(el("p", { class: "nota" }, "Cargando…"));
  let c, mias = [];
  try { c = await llamar("", "/api/v1/publico/tarjeta-regalo/config"); }
  catch (e) { app.replaceChildren(el("p", { class: "error" }, "No hemos podido cargar los servicios."), el("button", { class: "boton sec", onclick: regaloVista }, "Reintentar")); return; }
  try { mias = (await api("/tarjetas-regalo")).tarjetas; } catch { /* sin lista */ }
  const yo = (S.fichas.find((f) => f.id === S.ficha) || {}).nombre || "";
  let importe = 100;
  const montos = el("div", { class: "opciones", style: "display:flex;flex-wrap:wrap;gap:.4rem" }, c.importes.map((v) => el("button", {
    type: "button", class: "opcion", "aria-pressed": String(v === importe), onclick: (ev) => {
      importe = v; montos.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === ev.currentTarget)));
    } }, v + " €")));
  const norm = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const msg = el("p", { class: "nota", role: "status" });
  const lista = el("div", { style: "max-height:300px;overflow:auto;border:1px solid var(--linea);border-radius:12px;padding:.2rem .6rem;margin:.4rem 0" });
  let cat = null;
  c.servicios.forEach((sv) => {
    if (sv.categoria !== cat) { cat = sv.categoria; lista.append(el("b", { class: "nota", "data-h": "1", style: "display:block;margin-top:.3rem;font-size:.75rem;text-transform:uppercase" }, cat || "Otros")); }
    lista.append(el("label", { style: "display:flex;gap:.4rem;align-items:center;padding:.1rem 0;font-size:.9rem" }, el("input", { type: "checkbox", value: sv.id }), sv.nombre, el("b", { style: "color:var(--acento);white-space:nowrap" }, (Number.isInteger(+sv.precio) ? String(+sv.precio) : (+sv.precio).toFixed(2).replace(".", ",")) + " €")));
  });
  const buscar = el("input", { type: "search", placeholder: "Buscar un servicio", oninput: (e) => {
    const q = norm(e.target.value.trim());
    lista.querySelectorAll("label").forEach((l) => { l.hidden = !!q && !norm(l.textContent).includes(q) && !l.querySelector("input").checked; });
  } });
  lista.onchange = (e) => { if (lista.querySelectorAll("input:checked").length > c.max_servicios) { e.target.checked = false; msg.className = "error"; msg.textContent = `Puedes elegir hasta ${c.max_servicios} servicios.`; } };
  const para = el("input", { type: "text", name: "para", maxlength: "120", placeholder: "Nombre de quien la recibe", required: true });
  const de = el("input", { type: "text", name: "de", maxlength: "120", value: yo, required: true });
  const movilPara = el("input", { type: "tel", name: "movil_para", inputmode: "tel", placeholder: "Opcional" });
  const ir = el("button", { class: "boton", type: "submit" }, "Pagar y regalar");
  const form = el("form", { class: "tarjeta" }, el("b", {}, "Importe"), montos,
    el("p", { class: "nota" }, "Vale por: elige uno o varios servicios (opcional)"), buscar, lista,
    el("label", { class: "campo" }, "Para", para), el("label", { class: "campo" }, "De parte de", de),
    el("label", { class: "campo" }, "Móvil de quien la recibe (opcional)", movilPara), ir, msg,
    el("p", { class: "nota" }, "Una vez pagada, la tarjeta queda en tu cuenta con su código de 5 cifras y se le manda por WhatsApp con un vídeo personalizado."));
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); msg.className = "nota"; msg.textContent = ""; ir.disabled = true;
    try {
      const r = await post("/tarjeta-regalo", { ficha: S.ficha, importe, servicios_ids: [...lista.querySelectorAll("input:checked")].map((i) => +i.value),
        para: para.value.trim(), de: de.value.trim(), movil_para: movilPara.value });
      if (r.pago_enlace) { location.href = r.pago_enlace; return; }
      msg.textContent = r.aviso; form.reset();
    } catch (e) { msg.className = "error"; msg.textContent = e.message; }
    ir.disabled = false;
  });
  app.replaceChildren(el("h1", {}, "Regalar una tarjeta"), el("p", { class: "nota" }, "Elige el importe o los tratamientos, ponle nombre y paga. La tarjeta queda en tu cuenta con su código."), form,
    mias.length ? el("h2", {}, "Tarjetas que has comprado") : null,
    ...mias.map((t) => el("div", { class: "tarjeta" }, el("b", {}, `${t.importe} € para ${t.para}`), el("br"),
      el("span", { class: "nota" }, t.estado === "pagada" ? `Código ${t.codigo}${t.caduca ? " · caduca el " + new Date(t.caduca + "T12:00:00").toLocaleDateString("es-ES") : ""}` : "Pendiente de pago"))));
}

// Con pase guardado se pide entrar de nuevo la primera vez (las fichas no se guardan en el navegador).
if (S.pase) {
  api("/fichas").then((r) => { S.fichas = r.fichas; if (r.fichas.length === 1) { S.ficha = r.fichas[0].id; inicio(); } else elegirFicha(); })
    .catch(() => entrar());
} else entrar();
