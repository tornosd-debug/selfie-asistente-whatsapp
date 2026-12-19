"use strict";
// Mis citas: entrar con el móvil y un código por WhatsApp, ver las citas próximas, cambiarlas o anularlas.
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
  const pedir = el("button", { class: "boton", type: "button" }, "Enviarme el código por WhatsApp");
  const ir = el("button", { class: "boton", type: "submit", hidden: true }, "Entrar");
  const form = el("form", { class: "tarjeta", novalidate: true },
    el("label", { class: "campo" }, "Tu móvil", tel), pedir, campoCod, ir, msg);
  app.replaceChildren(el("h1", {}, "Mis citas"),
    el("p", { class: "nota" }, "Entra con tu móvil. Te mandamos un código por WhatsApp para comprobar que eres tú."), form);
  pedir.onclick = async () => {
    msg.className = "nota"; msg.textContent = "";
    if (!tel.value.trim()) { msg.className = "error"; msg.textContent = "Escribe tu móvil."; return; }
    pedir.disabled = true;
    try {
      await llamar("/api/clienta", "/codigo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ telefono: tel.value }) });
      campoCod.hidden = false; ir.hidden = false; cod.focus();
      pedir.textContent = "Enviar otro código";
      msg.textContent = "Si ese móvil está en nuestra agenda, te llega ahora un código por WhatsApp. Vale 10 minutos.";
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
      if (r.fichas.length === 1) { S.ficha = r.fichas[0].id; cargar(); } else elegirFicha();
    } catch (e) { msg.className = "error"; msg.textContent = e.message; }
    ir.disabled = false;
  });
}

function elegirFicha() {
  app.replaceChildren(el("h1", {}, "¿Quién eres?"), el("p", { class: "nota" }, "Este móvil está en varias fichas."),
    el("div", { class: "opciones" }, S.fichas.map((f) => el("button", { class: "opcion", type: "button",
      onclick: () => { S.ficha = f.id; cargar(); } }, f.nombre || "Sin nombre"))));
}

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
    el("div", { class: "nota" }, [c.profesional && `Con ${c.profesional}`, c.duracion_min && duracion(c.duracion_min)].filter(Boolean).join(" · ")),
    c.se_puede_cambiar
      ? el("div", { class: "acciones" },
          el("button", { class: "boton sec", type: "button", onclick: () => cambiar(c) }, "Cambiar"),
          el("button", { class: "boton peligro", type: "button", onclick: (ev) => confirmarAnular(c, ev.currentTarget.parentNode) }, "Anular"))
      : el("p", { class: "nota" }, c.motivo || "")));
  app.replaceChildren(...[el("h1", {}, "Mis citas"),
    aviso ? el("p", { class: "nota", role: "status", style: "color:var(--ok)" }, aviso) : null,
    tarjetas.length ? tarjetas : el("div", { class: "tarjeta" }, el("p", {}, "No tienes citas próximas."),
      el("a", { class: "boton", href: "./", style: "display:inline-block;text-decoration:none" }, "Reservar cita")),
    S.extras, el("button", { class: "salir", type: "button", onclick: salir }, "Salir")].flat().filter(Boolean));
  if (!S.extrasCargados) cargarExtras();
}

// Consentimientos por firmar y bonos: se piden aparte y, si fallan, simplemente no salen.
S.extras = el("div");
S.extrasCargados = false;
async function cargarExtras() {
  S.extrasCargados = true;
  const [cons, bonos] = await Promise.allSettled([api(`/consentimientos?ficha=${S.ficha}`), api(`/bonos?ficha=${S.ficha}`)]);
  const trozos = [];
  if (cons.status === "fulfilled" && (cons.value.por_firmar.length || cons.value.firmados.length)) {
    const error = el("p", { class: "error", role: "alert" });
    trozos.push(el("h2", {}, "Consentimientos"),
      cons.value.por_firmar.length ? el("p", { class: "nota" }, "Para tus próximas citas necesitamos que firmes esto antes de venir:") : null,
      ...cons.value.por_firmar.map((c) => el("div", { class: "tarjeta" }, el("b", {}, c.nombre), el("br"),
        el("span", { class: "nota" }, "Para tu cita del " + c.citas.map(fechaLarga).join(", ")), el("div", { class: "acciones" },
          el("button", { class: "boton", type: "button", onclick: async (ev) => {
            ev.currentTarget.disabled = true;
            try { location.href = (await post(`/consentimientos/${c.plantilla_id}/firmar`, { ficha: S.ficha })).url; }
            catch (e) { error.textContent = e.message; ev.currentTarget.disabled = false; }
          } }, "Leer y firmar")))),
      ...cons.value.firmados.map((c) => el("div", { class: "tarjeta" }, el("b", {}, c.nombre), el("br"),
        el("span", { class: "nota", style: "color:var(--ok)" }, "✓ Firmado el " + new Date(c.firmada + "T12:00:00").toLocaleDateString("es-ES")))), error);
  }
  if (bonos.status === "fulfilled" && bonos.value.bonos.length) {
    trozos.push(el("h2", {}, "Mis bonos"), ...bonos.value.bonos.map((b) => el("div", { class: "tarjeta" }, el("b", {}, b.nombre), el("br"),
      el("span", {}, `Te quedan ${b.sesiones_restantes} sesion${b.sesiones_restantes === 1 ? "" : "es"}`),
      b.servicios.length > 1 || b.servicios.some((x) => x.restantes != null)
        ? el("ul", { class: "nota" }, b.servicios.map((x) => el("li", {}, `${x.servicio}${x.restantes != null ? ": " + x.restantes : ""}`))) : null,
      b.caducidad ? el("div", { class: "nota" }, "Caduca el " + new Date(b.caducidad + "T12:00:00").toLocaleDateString("es-ES")) : null)),
      el("p", { class: "nota" }, "Si algo no cuadra, díselo a tu profesional."));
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
    el("div", { class: "tarjeta" }, el("b", {}, c.titulo), el("br"), `Ahora: ${fechaLarga(c.fecha)}, ${c.hora}`),
    dias, mas, el("h2", {}, "Horas libres"), aviso, horas, el("div", { style: "height:1rem" }), ok);
  const pintarDias = () => dias.replaceChildren(...st.dias.map((d) => {
    const f = new Date(d + "T12:00:00");
    return el("button", { class: "dia", type: "button", "aria-pressed": st.dia === d, onclick: () => elegirDia(d) },
      el("small", {}, f.toLocaleDateString("es-ES", { weekday: "short" })), el("b", {}, String(f.getDate())),
      el("small", {}, f.toLocaleDateString("es-ES", { month: "short" })));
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
      await cargar(`Cita cambiada al ${fechaLarga(r.fecha)}, ${r.hora}.`);
    } catch (e) { aviso.className = "error"; aviso.textContent = e.message; ok.disabled = false; ok.textContent = "Confirmar el cambio"; }
  };
  cargarDias();
}

// Con pase guardado se pide entrar de nuevo la primera vez (las fichas no se guardan en el navegador).
if (S.pase) {
  api("/fichas").then((r) => { S.fichas = r.fichas; if (r.fichas.length === 1) { S.ficha = r.fichas[0].id; cargar(); } else elegirFicha(); })
    .catch(() => entrar());
} else entrar();
