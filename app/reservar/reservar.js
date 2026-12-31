"use strict";
// Reserva online de Selfie Beauty: servicio → profesional → día y hora → datos → confirmación.
// Todo se pinta con textContent (nada de HTML de la red). Habla con /api/reservas.
const API = "/api/reservas";
const PASOS = ["Servicios", "Profesional", "Día y hora", "Tus datos", "Listo"];
const app = document.getElementById("app");
const pie = document.getElementById("pie");
const resumen = document.getElementById("resumen");
const siguiente = document.getElementById("siguiente");
const E = { catalogo: null, paso: 0, servicios: new Set(), profesional: null, dia: null, hora: null,
  profesionalesHora: [], diasLibres: null, desde: null, horas: null, enviando: false, resultado: null };

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});

const api = (ruta, opciones) => llamar(API, ruta, opciones);

const todos = () => E.catalogo.categorias.flatMap((c) => c.servicios);
const elegidos = () => todos().filter((s) => E.servicios.has(s.id));
const total = () => elegidos().reduce((a, s) => ({ precio: a.precio + s.precio, min: a.min + s.duracion_min }), { precio: 0, min: 0 });
const idsParam = () => [...E.servicios].join(",");

function pintarPasos() {
  const ol = document.getElementById("pasos");
  ol.replaceChildren(...PASOS.map((p, i) => el("li", { class: i < E.paso ? "hecho" : i === E.paso ? "actual" : "", title: p })));
  document.getElementById("paso-titulo").textContent = PASOS[E.paso];
}

function ir(paso) {
  E.paso = paso;
  pintarPasos();
  ({ 0: pasoServicios, 1: pasoProfesional, 2: pasoHora, 3: pasoDatos, 4: pasoListo })[paso]();
  window.scrollTo(0, 0);
  app.focus({ preventScroll: true });
}

function pieEstado(texto, activo, etiqueta = "Continuar") {
  pie.hidden = false;
  resumen.replaceChildren(...texto);
  siguiente.textContent = etiqueta;
  siguiente.disabled = !activo;
}

function atras(paso) {
  return el("button", { class: "atras", type: "button", onclick: () => ir(paso) }, "‹ Volver");
}

// 1 · Servicios
function pasoServicios() {
  const filtro = el("input", { type: "search", placeholder: "Buscar un servicio…", "aria-label": "Buscar un servicio" });
  const lista = el("div");
  const norm = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const pintar = () => {
    const q = norm(filtro.value.trim());
    lista.replaceChildren(...E.catalogo.categorias.map((c) => {
      const items = c.servicios.filter((s) => !q || norm(s.nombre).includes(q));
      if (!items.length) return null;
      const d = el("details", { open: !!q || items.some((s) => E.servicios.has(s.id)) },
        el("summary", {}, c.nombre), items.map(botonServicio));
      return d;
    }));
    if (!lista.childNodes.length) lista.append(el("p", { class: "nota" }, "No encontramos ese servicio. Llámanos al 954 42 48 13."));
  };
  const botonServicio = (s) => el("div", { class: "servicio-fila" }, botonServicioBase(s),
    s.descripcion ? el("details", { class: "que-es" }, el("summary", {}, "¿Qué es?"), el("p", {}, s.descripcion)) : null);
  const botonServicioBase = (s) => el("button", {
    class: "servicio", type: "button", "aria-pressed": E.servicios.has(s.id),
    onclick: (ev) => {
      if (E.servicios.has(s.id)) E.servicios.delete(s.id);
      else if (E.servicios.size >= 4) return alert("Puedes reservar hasta 4 servicios a la vez.");
      else E.servicios.add(s.id);
      ev.currentTarget.setAttribute("aria-pressed", E.servicios.has(s.id));
      E.dia = E.hora = E.horas = E.diasLibres = null;
      actualizarPieServicios();
    },
  }, el("span", {}, s.nombre, el("small", {}, `${duracion(s.duracion_min)} · ${euros(s.precio)}`)),
    el("span", { class: "marca", "aria-hidden": "true" }, "✓"));
  filtro.addEventListener("input", pintar);
  app.replaceChildren(el("h1", {}, "¿Qué te apetece hacerte?"), filtro, el("div", { style: "height:.8rem" }), lista,
    el("p", { class: "nota" }, "¿Quieres regalar un tratamiento? ", el("a", { href: "mis-citas.html#regalo" }, "Regalar una tarjeta")));
  pintar();
  actualizarPieServicios();
}
function actualizarPieServicios() {
  const t = total();
  pieEstado(E.servicios.size
    ? [el("b", {}, T(E.servicios.size > 1 ? "# servicios" : "# servicio", E.servicios.size)), ` · ${duracion(t.min)} · ${euros(t.precio)}`]
    : ["Elige al menos un servicio"], E.servicios.size > 0);
  siguiente.onclick = () => ir(1);
}

// 2 · Profesional
function pasoProfesional() {
  const opciones = [{ id: null, nombre: "Cualquiera disponible", nota: "Más horas para elegir" },
    ...E.catalogo.profesionales.map((p) => ({ ...p, nota: "" }))];
  const lista = el("div", { class: "opciones" }, opciones.map((o) => el("button", {
    class: "opcion", type: "button", "aria-pressed": E.profesional === o.id,
    onclick: () => { E.profesional = o.id; E.dia = E.hora = E.horas = E.diasLibres = null; ir(2); },
  }, el("b", {}, o.nombre), o.nota ? el("small", { class: "nota" }, " · " + o.nota) : null)));
  app.replaceChildren(atras(0), el("h1", {}, "¿Con quién?"), lista);
  pie.hidden = true;
}

// 3 · Día y hora
async function pasoHora() {
  const dias = el("div", { class: "dias", role: "group", "aria-label": "Días" });
  const horas = el("div", { class: "horas", role: "group", "aria-label": "Horas" });
  const aviso = el("p", { class: "nota" }, "Buscando disponibilidad…");
  const masDias = el("button", { class: "boton sec", type: "button" }, "Ver más días");
  app.replaceChildren(atras(1), el("h1", {}, "¿Qué día y a qué hora?"), dias, masDias, el("h2", {}, "Horas libres"), aviso, horas);
  pie.hidden = false;
  const refrescarPie = () => {
    pieEstado(E.hora ? [el("b", {}, fechaLarga(E.dia)), ` · ${E.hora}`] : ["Elige día y hora"], !!E.hora);
    siguiente.onclick = () => ir(3);
  };
  const param = () => `servicios=${idsParam()}${E.profesional ? "&empleada=" + E.profesional : ""}`;
  const pintarDias = () => {
    dias.replaceChildren(...E.diasLibres.map((d) => {
      const f = new Date(d + "T12:00:00");
      return el("button", { class: "dia", type: "button", "aria-pressed": E.dia === d, onclick: () => elegirDia(d) },
        el("small", {}, f.toLocaleDateString(window.LOCALE || "es-ES", { weekday: "short" })), el("b", {}, String(f.getDate())),
        el("small", {}, f.toLocaleDateString(window.LOCALE || "es-ES", { month: "short" })));
    }));
  };
  const cargarDias = async () => {
    try {
      E.desde = E.desde || iso(new Date());
      const r = await api(`/dias?${param()}&desde=${E.desde}&dias=14`);
      E.diasLibres = [...(E.diasLibres || []), ...r.dias];
      const sig = new Date(E.desde + "T12:00:00"); sig.setDate(sig.getDate() + 14); E.desde = iso(sig);
      if (new Date(E.desde) > new Date(Date.now() + E.catalogo.dias_adelante * 864e5)) masDias.hidden = true;
      pintarDias();
      if (!E.diasLibres.length && !masDias.hidden) return cargarDias();
      if (!E.diasLibres.length) aviso.textContent = "No hay horas libres próximamente para esa combinación. Llámanos al 954 42 48 13.";
      else if (!E.dia) aviso.textContent = "Elige un día para ver las horas.";
    } catch (e) { aviso.textContent = e.message; aviso.className = "error"; }
  };
  const elegirDia = async (d) => {
    E.dia = d; E.hora = null; pintarDias(); horas.replaceChildren();
    aviso.className = "nota"; aviso.textContent = "Buscando horas…";
    try {
      const r = await api(`/huecos?${param()}&fecha=${d}`);
      E.horas = r.horas;
      aviso.textContent = r.horas.length ? "" : "Ese día ya no queda hueco; prueba otro.";
      horas.replaceChildren(...r.horas.map((h) => el("button", {
        class: "hora", type: "button", "aria-pressed": E.hora === h.hora,
        onclick: (ev) => {
          E.hora = h.hora; E.profesionalesHora = h.profesionales;
          horas.querySelectorAll(".hora").forEach((b) => b.setAttribute("aria-pressed", b === ev.currentTarget));
          refrescarPie();
        },
      }, h.hora)));
    } catch (e) { aviso.textContent = e.message; aviso.className = "error"; }
    refrescarPie();
  };
  masDias.onclick = cargarDias;
  refrescarPie();
  if (E.diasLibres) { pintarDias(); if (E.dia) elegirDia(E.dia); else aviso.textContent = "Elige un día para ver las horas."; }
  else { E.desde = null; await cargarDias(); }
}

// 4 · Datos
function pasoDatos() {
  const campo = (etiqueta, nombre, tipo = "text", extra = {}) =>
    el("label", { class: "campo" }, etiqueta, el("input", { type: tipo, name: nombre, required: extra.required !== false, ...extra }));
  const error = el("p", { class: "error", role: "alert" });
  const t = total();
  const form = el("form", { novalidate: true },
    el("div", { class: "tarjeta" }, el("b", {}, elegidos().map((s) => s.nombre).join(" + ")), el("br"),
      T("# a las # · # · #", fechaLarga(E.dia), E.hora, duracion(t.min), euros(t.precio))),
    el("div", { class: "fila2" }, campo("Nombre", "nombre", "text", { autocomplete: "given-name" }),
      campo("Primer apellido", "apellido1", "text", { autocomplete: "family-name" })),
    el("div", { class: "fila2" }, campo("Segundo apellido (opcional)", "apellido2", "text", { required: false }),
      campo("Fecha de nacimiento", "fecha_nacimiento", "date", { autocomplete: "bday", max: iso(new Date()) })),
    el("div", { class: "fila2" }, campo("Móvil", "telefono", "tel", { autocomplete: "tel", inputmode: "tel", placeholder: "600 000 000" }),
      campo("Correo electrónico", "email", "email", { autocomplete: "email" })),
    el("div", { class: "tarjeta" },
      el("p", { class: "nota", style: "margin-top:0" }, "Para comprobar que el móvil es tuyo, te mandamos un código por SMS."),
      el("button", { class: "boton", type: "button", id: "pedir-codigo" }, "Enviarme el código por SMS"),
      botonCodigoWhatsApp(() => { form.querySelector("#campo-codigo").hidden = false; form.elements.codigo.focus(); error.textContent = ""; error.append(AYUDA_CODIGO); }),
      el("label", { class: "campo", id: "campo-codigo", hidden: true, style: "margin-top:.8rem" }, "Código de 6 cifras",
        el("input", { type: "text", name: "codigo", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6", pattern: "[0-9]*" }))),
    el("div", { class: "trampa", "aria-hidden": "true" }, el("input", { type: "text", name: "web", tabindex: "-1", autocomplete: "off" })),
    el("p", { class: "nota" }, "Espacios Nervión S.L. usa tus datos para gestionar tu cita y, si ya eres clienta, para enviarte por WhatsApp o correo información de servicios parecidos; puedes darte de baja cuando quieras. Tus derechos y más información, en la ",
      E.catalogo.privacidad_url ? el("a", { href: E.catalogo.privacidad_url, target: "_blank", rel: "noopener" }, "política de privacidad") : "política de privacidad", "."),
    el("p", { class: "nota" }, `Para cambiar o anular, avísanos con al menos ${E.catalogo.horas_minimas_cambio} horas: 954 42 48 13 o por WhatsApp. `, el("a", { href: "/condiciones-pago", target: "_blank", rel: "noopener" }, "Política de cancelaciones"), "."),
    error);
  app.replaceChildren(atras(2), el("h1", {}, "Tus datos"), form);
  const guardado = JSON.parse(localStorage.getItem("reservar-datos") || "{}");
  for (const [k, v] of Object.entries(guardado)) if (form.elements[k]) form.elements[k].value = v;
  const pedir = form.querySelector("#pedir-codigo");
  pedir.addEventListener("click", async () => {
    error.textContent = "";
    if (!form.elements.telefono.value.trim()) return (error.textContent = "Escribe primero tu móvil.");
    pedir.disabled = true;
    try {
      const r = await api("/codigo", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ telefono: form.elements.telefono.value, web: form.elements.web.value }) });
      form.querySelector("#campo-codigo").hidden = false;
      form.elements.codigo.focus();
      pedir.textContent = "Enviar otro código";
      error.textContent = "";
      error.append(textoEnviado(r && r.canal));
    } catch (e) { error.textContent = e.message; }
    setTimeout(() => { pedir.disabled = false; }, 45000);
  });
  const enviar = async () => {
    error.textContent = "";
    const f = Object.fromEntries(new FormData(form));
    const faltan = ["nombre", "apellido1", "fecha_nacimiento", "telefono", "email"].filter((k) => !String(f[k] || "").trim());
    if (faltan.length) return (error.textContent = "Rellena todos los datos obligatorios.");
    if (!/^\d{6}$/.test((f.codigo || "").trim())) return (error.textContent = "Pide el código por SMS y escríbelo aquí.");
    E.enviando = true; siguiente.disabled = true; siguiente.textContent = "Reservando…";
    try {
      E.resultado = await api("/reservar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        servicio_ids: [...E.servicios], fecha: E.dia, hora: E.hora, empleada_id: E.profesional,
        nombre: f.nombre.trim(), apellido1: f.apellido1.trim(), apellido2: (f.apellido2 || "").trim(),
        telefono: f.telefono, email: f.email.trim(), fecha_nacimiento: f.fecha_nacimiento,
        acepta_privacidad: true, codigo: f.codigo.trim(), web: f.web || "" }) });
      localStorage.setItem("reservar-datos", JSON.stringify({ nombre: f.nombre, apellido1: f.apellido1, apellido2: f.apellido2,
        fecha_nacimiento: f.fecha_nacimiento, telefono: f.telefono, email: f.email }));
      ir(4);
    } catch (e) {
      error.textContent = e.message;
      if (e.estado === 409) { E.hora = null; E.horas = null; E.diasLibres = null; error.append(" "); error.append(el("button", { class: "boton sec", type: "button", onclick: () => ir(2) }, "Elegir otra hora")); }
    } finally { E.enviando = false; siguiente.disabled = false; siguiente.textContent = "Confirmar reserva"; }
  };
  form.addEventListener("submit", (ev) => { ev.preventDefault(); enviar(); });
  pieEstado([el("b", {}, euros(t.precio)), ` · ${fechaLarga(E.dia)} · ${E.hora}`], true, "Confirmar reserva");
  const pb = E.catalogo.bienvenida_pct;
  if (pb) {
    const globo = el("span", { class: "cond-globo", role: "note", hidden: true },
      "*Solo si te das de alta ahora por la web y no tenías ficha con este móvil. Se aplica una sola vez, automáticamente, a los servicios de esta primera visita. No válido para bonos. No acumulable con otras ofertas.");
    const boton = el("button", { type: "button", class: "cond", "aria-label": "Ver condiciones", onclick: () => { globo.hidden = !globo.hidden; } }, "*");
    form.append(el("p", { class: "nota" }, `🎁 ${pb} %`, boton, ` de descuento en tu primera visita (pagarías ${euros(Math.round(t.precio * (100 - pb)) / 100)}). `, globo));
  }
  siguiente.onclick = enviar;
}

// 5 · Listo
function pasoListo() {
  const r = E.resultado;
  pie.hidden = true;
  const fila = (k, v) => v ? [el("dt", {}, k), el("dd", {}, v)] : [];
  app.replaceChildren(el("div", { class: "tarjeta hecho" },
    el("div", { class: "check", "aria-hidden": "true" }, "✓"), el("h1", {}, "¡Cita reservada!"),
    el("p", {}, "Te esperamos en Calle Luis Montoto 24 (Nervión, Sevilla)."),
    el("dl", {}, fila("Cuándo", `${fechaLarga(r.fecha)}, ${r.hora}`), fila("Qué", r.servicio),
      fila("Con", r.profesional), fila("Duración", duracion(r.duracion_min)), fila("Precio", euros(r.precio)))),
    r.bienvenida_pct ? el("div", { class: "tarjeta" },
      el("p", {}, `🎁 Te hemos aplicado tu ${r.bienvenida_pct} % de bienvenida por darte de alta en la web: pagas ${euros(r.precio)} en vez de ${euros(r.precio_original)}.`),
      r.pago_opcional_enlace ? el("a", { class: "boton", href: r.pago_opcional_enlace }, `Pagar ya ${euros(r.precio)}`) : "") : "",
    r.pago_enlace ? el("div", { class: "tarjeta" },
      el("p", {}, r.pago_tipo === "senal"
        ? `Para confirmar esta cita hace falta una señal del 50 %. Te guardamos el hueco ${r.senal_retencion_min} minutos: si no la pagas en ese tiempo, la cita se libera.`
        : "Como en otra ocasión no pudiste asistir, esta cita se confirma pagando por adelantado el 50 % del servicio."),
      el("a", { class: "boton", href: r.pago_enlace }, r.pago_tipo === "senal" ? "Pagar la señal" : "Pagar ahora")) : "",
    el("p", { class: "nota" }, `Si necesitas cambiarla o anularla, avísanos con ${E.catalogo.horas_minimas_cambio} horas: 954 42 48 13.`),
    el("button", { class: "boton", type: "button", onclick: () => location.reload() }, "Reservar otra cita"));
}

(async function arrancar() {
  try {
    E.catalogo = await api("/catalogo");
    // Enlace directo desde la web: /reservar/?servicio=ID[,ID]
    const pre = new URLSearchParams(location.search).get("servicio");
    if (pre) for (const id of pre.split(",").map(Number)) if (todos().some((s) => s.id === id)) E.servicios.add(id);
    ir(0);
  } catch (e) {
    app.replaceChildren(el("p", { class: "error" }, "No podemos cargar las reservas ahora. Llámanos al 954 42 48 13."));
  }
})();
