// Control de asistencia (registro de jornada, art. 34.9 ET). La trabajadora ficha al abrir la app o en su primer cobro:
// OlivIA le propone la hora prevista y ella la confirma o la cambia (nunca se rellena sola). Las correcciones las hace
// la propietaria con motivo y quedan en el historial; nada se borra. Configuración › Asistencia: resumen del mes.
(function montarAsistencia() {
  "use strict";
  const asis = { hoy: null, mes: new Date().toISOString().slice(0, 7), prof: null, abierto: false };
  const hhmm = (t) => t || "—";
  const horas = (min) => `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} min`;
  const dia = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "short" });
  const admin = () => estado.yo && estado.yo.rol === "admin";
  const ORIGEN = { app: "", cobro: "al cobrar", manual: "añadido por administración" };
  const AUS = { vacaciones: "Vacaciones", asuntos: "Asuntos propios", baja: "Baja", otro: "Ausente" };

  function caja() {
    let c = $("#asistencia-caja");
    if (!c) {
      c = document.createElement("div");
      c.id = "asistencia-caja";
      c.className = "ag-cita-fondo asis-fondo";
      document.body.appendChild(c);
    }
    c.hidden = false;
    return c;
  }
  const cerrar = () => { const c = $("#asistencia-caja"); if (c) { c.hidden = true; c.innerHTML = ""; } asis.abierto = false; };

  // --- La trabajadora ficha ------------------------------------------------------------

  async function cargarHoy(motivo = "app") {
    if (!estado.yo || !estado.yo.profesional_id) return null;
    try { asis.hoy = await api(`/asistencia/hoy?motivo=${motivo}`); } catch { return null; }
    pintarChip();
    return asis.hoy;
  }

  function pintarChip() {
    const chip = $("#asis-chip");
    const h = asis.hoy;
    chip.hidden = !(h && h.aplica);
    if (chip.hidden) return;
    chip.textContent = h.abierto ? `🟢 Desde ${h.abierto.entrada}` : "⚪ Sin fichar";
    chip.title = h.abierto ? "Estás fichada. Pulsa para terminar la jornada o ver tu registro." : "Pulsa para fichar o ver tu registro.";
  }

  // Devuelve true cuando ya está fichada (o no le toca). Si no, abre la ventana que no se puede cerrar hasta confirmar.
  async function exigir(motivo = "app") {
    const h = await cargarHoy(motivo);
    if (!h || !h.aplica) return true;
    if (!h.sin_cerrar.length && !h.debe_fichar) return true;
    if (asis.abierto) return false;
    asis.abierto = true;
    return new Promise((resolver) => ventanaFichar(h, motivo, resolver));
  }

  function ventanaFichar(h, motivo, resolver) {
    const c = caja();
    const olvidada = h.sin_cerrar[0];
    const entrada = !olvidada;
    c.innerHTML = `<form class="tarjeta asis-ficha" role="dialog" aria-label="Fichar" autocomplete="off">
      <h3>${entrada ? "Registro de jornada" : "Falta una salida"}</h3>
      ${entrada
        ? `<p>${motivo === "cobro" ? "Antes de cobrar, ficha tu entrada." : "Ficha tu entrada."} Tu horario de hoy: <b>${h.previsto.length ? h.previsto.map((t) => t.join("–")).join(" y ") : "sin turno"}</b>.
           Ahora son las <b>${h.ahora}</b>. Te proponemos <b>${h.propuesta}</b>, la hora de tu turno: confírmala solo si es cuando llegaste; si no, pon la hora real.</p>
           <label>Hora de entrada <input type="time" name="hora" value="${h.propuesta}" required></label>`
        : `<p>El <b>${dia(olvidada.fecha)}</b> fichaste la entrada a las <b>${olvidada.entrada}</b> pero no la salida. ¿A qué hora terminaste?</p>
           <label>Hora de salida <input type="time" name="hora" required></label>`}
      <p class="error" role="alert"></p>
      <div class="asis-botones"><button type="submit">${entrada ? "Confirmar entrada" : "Guardar salida"}</button>
      <button type="button" class="secundario" id="asis-salir">Cerrar sesión</button></div>
      <p class="nota">Es tu registro legal de jornada: pon la hora real. Si te equivocas, administración puede corregirlo y queda anotado.</p></form>`;
    $("input[name=hora]", c).focus();
    $("#asis-salir", c).addEventListener("click", () => { cerrar(); salir(); resolver(false); });
    $("form", c).addEventListener("submit", async (e) => {
      e.preventDefault();
      const hora = e.target.hora.value;
      try {
        if (entrada) await api("/asistencia/entrada", { method: "POST", body: JSON.stringify({ hora, origen: motivo === "cobro" ? "cobro" : "app" }) });
        else await api("/asistencia/salida", { method: "POST", body: JSON.stringify({ hora, fichaje_id: olvidada.id }) });
      } catch (err) { $(".error", c).textContent = err.message; return; }
      cerrar();
      const nuevo = await cargarHoy(motivo);
      if (nuevo && (nuevo.sin_cerrar.length || nuevo.debe_fichar)) { asis.abierto = true; ventanaFichar(nuevo, motivo, resolver); return; }
      resolver(true);
    });
  }

  // --- Mi registro (botón de la barra) --------------------------------------------------

  $(".barra #quien").insertAdjacentHTML("afterend", `<button type="button" id="asis-chip" class="secundario asis-chip" hidden></button>`);
  $("#asis-chip").addEventListener("click", abrirMiRegistro);

  async function abrirMiRegistro() {
    const h = await cargarHoy();
    if (!h || !h.aplica) return;
    const c = caja();
    const m = await api(`/asistencia/${h.profesional_id}/mes?mes=${asis.mes}`).catch(() => null);
    c.innerHTML = `<div class="tarjeta asis-mio" role="dialog" aria-label="Mi jornada"><header><h3>Mi jornada</h3><button type="button" class="enlace" id="asis-x" aria-label="Cerrar">✕</button></header>
      <p>Hoy: ${h.tramos.length ? h.tramos.map((t) => `<b>${t.entrada}–${hhmm(t.salida)}</b>`).join(" · ") : "sin fichar"}</p>
      ${h.abierto ? `<form id="asis-fin" class="pers-form"><label>Hora de salida <input type="time" name="hora" value="${h.ahora}" required></label>
        <button type="submit">Terminar jornada</button></form><p class="error" id="asis-err" role="alert"></p>`
        : `<p><button type="button" id="asis-entrar">Fichar entrada</button></p>`}
      <h4>Mi registro del mes</h4>
      <p><input type="month" id="asis-mes" value="${asis.mes}"></p>
      <div id="asis-detalle">${m ? detalle(m, false) : "<p class=\"error\">No se pudo cargar</p>"}</div></div>`;
    $("#asis-x", c).addEventListener("click", cerrar);
    $("#asis-mes", c).addEventListener("change", (e) => { asis.mes = e.target.value || asis.mes; abrirMiRegistro(); });
    $("#asis-entrar", c)?.addEventListener("click", () => { cerrar(); exigir("cobro"); });
    $("#asis-fin", c)?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("/asistencia/salida", { method: "POST", body: JSON.stringify({ hora: e.target.hora.value }) }); }
      catch (err) { $("#asis-err", c).textContent = err.message; return; }
      await abrirMiRegistro();
    });
  }

  // Lista de días y tramos de un mes (con botones de corrección solo para la propietaria)
  function detalle(m, edita) {
    if (!m.dias.length) return `<p class="nota">Sin datos este mes.</p>`;
    return `<p class="nota">Horas fichadas: <b>${horas(m.minutos)}</b> · previstas en tu horario: ${horas(m.minutos_previstos)}</p>
      <ul class="pers-ul asis-dias">${m.dias.map((d) => `<li class="asis-dia"><div><b>${dia(d.fecha)}</b>
        ${d.ausencia ? `<span class="nota"> · ${AUS[d.ausencia] || d.ausencia}</span>` : d.previsto.length ? `<span class="nota"> · turno ${d.previsto.map((t) => t.join("–")).join(" y ")}</span>` : ""}
        ${d.avisos.map((a) => `<span class="asis-aviso">${esc(a)}</span>`).join("")}
        ${d.tramos.map((t) => `<div class="asis-tramo${t.anulado ? " asis-anulado" : ""}">${t.entrada} – ${hhmm(t.salida)}
          <span class="nota">${ORIGEN[t.origen] || ""}${t.anulado ? " · anulado" : ""}${t.propuesta && t.propuesta !== t.entrada ? ` · se propuso ${t.propuesta}` : ""}</span>
          ${edita && !t.anulado ? `<button type="button" class="enlace" data-corregir="${t.id}" data-e="${t.entrada}" data-s="${t.salida || ""}">Corregir</button>
            <button type="button" class="enlace" data-anular="${t.id}">Anular</button>` : ""}
          ${t.cambios.length > 1 || t.anulado ? `<details><summary>Historial</summary>${t.cambios.map((x) => `<div class="nota">${esc(x.cuando)} · ${esc(x.quien)} · ${esc(x.accion)}${x.antes ? ` (antes ${x.antes.entrada}–${x.antes.salida || "—"})` : ""}${x.motivo ? ` — ${esc(x.motivo)}` : ""}</div>`).join("")}</details>` : ""}
        </div>`).join("")}</div>
        ${edita ? `<button type="button" class="enlace" data-anadir="${d.fecha}">+ Añadir tramo</button>` : ""}</li>`).join("")}</ul>`;
  }

  // --- Configuración › Asistencia (propietaria) ----------------------------------------------

  const CONFIG = [["equipo", "Equipo e importación"], ["catalogo", "Catálogo"], ["horarios", "Horarios"], ["tickets", "Tickets"], ["personal", "Personal"], ["control", "Control"], ["asistencia", "Asistencia"]];
  $("#app").insertAdjacentHTML("beforeend", `<section id="vista-asistencia" class="vista modulo personal asistencia" hidden>
    <div class="pestanas config-pestanas">${CONFIG.map(([v, t]) =>
      `<button class="secundario${v === "asistencia" ? " activa" : ""}" data-config="${v}" data-solo-propietaria>${t}</button>`).join("")}</div>
    <div id="asistencia-cuerpo"></div></section>`);
  $$("#vista-asistencia [data-config]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.config)));
  for (const v of ["equipo", "catalogo", "horarios", "tickets", "personal", "control"]) {
    const barra = $(`#vista-${v} .config-pestanas`);
    if (!barra || $("[data-config=asistencia]", barra)) continue;
    const b = document.createElement("button");
    b.className = "secundario"; b.dataset.config = "asistencia"; b.dataset.soloPropietaria = ""; b.textContent = "Asistencia";
    b.hidden = !admin();
    b.addEventListener("click", () => irA("asistencia"));
    barra.appendChild(b);
  }
  CARGAR_VISTA.asistencia = resumen;

  async function resumen() {
    const cuerpo = $("#asistencia-cuerpo");
    let r;
    try { r = await api(`/asistencia/informe?mes=${asis.mes}`); } catch (err) { cuerpo.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    cuerpo.innerHTML = `<h2>Asistencia</h2>
      <p class="nota">Registro de jornada: cada trabajadora ficha al abrir la app o en su primer cobro, con la hora que ella confirma. Aquí ves el mes, lo que falta por revisar y corriges con motivo (queda en el historial). Nada se borra: se conserva 4 años.</p>
      <div class="pers-form"><label>Mes <input type="month" id="asis-mes-admin" value="${asis.mes}"></label>
        <button type="button" class="secundario" id="asis-csv">⬇ Descargar CSV del mes</button></div>
      <table class="tabla pers-informe"><thead><tr><th>Trabajadora</th><th class="der">Fichadas</th><th class="der">Previstas</th><th class="der">Sin fichar</th><th class="der">Sin salida</th><th class="der">Hora distinta</th><th class="der">Corregidos</th><th>Ficha</th></tr></thead>
      <tbody>${r.profesionales.map((p) => `<tr class="${p.registra ? "" : "pers-inactiva"}"><td><button type="button" class="enlace" data-ver="${p.profesional_id}">${esc(p.profesional)}</button></td>
        <td class="der">${horas(p.minutos)}</td><td class="der">${horas(p.minutos_previstos)}</td>
        <td class="der${p.sin_fichar ? " pers-mal" : ""}">${p.sin_fichar}</td><td class="der${p.sin_salida ? " pers-mal" : ""}">${p.sin_salida}</td>
        <td class="der">${p.distinta}</td><td class="der">${p.corregidos}</td>
        <td><input type="checkbox" data-registra="${p.profesional_id}" ${p.registra ? "checked" : ""} aria-label="Ficha su jornada"></td></tr>`).join("")}</tbody></table>
      <div id="asis-trabajadora"></div>`;
    $("#asis-mes-admin", cuerpo).addEventListener("change", (e) => { asis.mes = e.target.value || asis.mes; asis.prof = null; resumen(); });
    $("#asis-csv", cuerpo).addEventListener("click", descargar);
    $$("[data-ver]", cuerpo).forEach((b) => b.addEventListener("click", () => { asis.prof = Number(b.dataset.ver); trabajadora(); }));
    $$("[data-registra]", cuerpo).forEach((b) => b.addEventListener("change", async () => {
      try { await api(`/asistencia/ajuste/${b.dataset.registra}`, { method: "PUT", body: JSON.stringify({ registra_jornada: b.checked }) }); resumen(); }
      catch (err) { b.checked = !b.checked; alerta(err.message); }
    }));
    if (asis.prof) trabajadora();
  }
  const alerta = (t) => { const e = $("#asis-trabajadora"); if (e) e.insertAdjacentHTML("afterbegin", `<p class="error">${esc(t)}</p>`); };

  async function descargar() {
    const r = await fetch(`${API}/asistencia/exportar?mes=${asis.mes}`, { headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    if (!r.ok) return alerta("No se pudo descargar");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = `asistencia-${asis.mes}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  async function trabajadora() {
    const caja_ = $("#asis-trabajadora");
    let m;
    try { m = await api(`/asistencia/${asis.prof}/mes?mes=${asis.mes}`); } catch (err) { caja_.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    caja_.innerHTML = `<div class="tarjeta"><h3>${esc(m.profesional)} · ${asis.mes}</h3>${detalle(m, true)}</div>`;
    $$("[data-corregir]", caja_).forEach((b) => b.addEventListener("click", () => formulario({ id: b.dataset.corregir, entrada: b.dataset.e, salida: b.dataset.s })));
    $$("[data-anular]", caja_).forEach((b) => b.addEventListener("click", () => formulario({ id: b.dataset.anular, anular: true })));
    $$("[data-anadir]", caja_).forEach((b) => b.addEventListener("click", () => formulario({ fecha: b.dataset.anadir })));
  }

  // Corregir, anular o añadir: siempre con motivo
  function formulario(o) {
    const c = caja();
    const titulo = o.anular ? "Anular tramo" : o.id ? "Corregir tramo" : "Añadir tramo";
    c.innerHTML = `<form class="tarjeta asis-ficha" role="dialog" aria-label="${titulo}" autocomplete="off"><h3>${titulo}</h3>
      ${o.anular ? `<p>No se borra: queda marcado como anulado y no cuenta horas.</p>` : `<label>Entrada <input type="time" name="entrada" value="${o.entrada || ""}" required></label>
        <label>Salida <input type="time" name="salida" value="${o.salida || ""}"></label>`}
      <label>Motivo (obligatorio) <input name="motivo" minlength="3" maxlength="300" required placeholder="Ej.: olvidó fichar la salida"></label>
      <p class="error" role="alert"></p>
      <div class="asis-botones"><button type="submit">Guardar</button><button type="button" class="secundario" id="asis-no">Cancelar</button></div></form>`;
    $("#asis-no", c).addEventListener("click", cerrar);
    $("form", c).addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        if (o.anular) await api(`/asistencia/fichajes/${o.id}/anular`, { method: "POST", body: JSON.stringify({ motivo: f.motivo.value }) });
        else if (o.id) await api(`/asistencia/fichajes/${o.id}`, { method: "PUT", body: JSON.stringify({ entrada: f.entrada.value, salida: f.salida.value || null, motivo: f.motivo.value }) });
        else await api("/asistencia/fichajes", { method: "POST", body: JSON.stringify({ profesional_id: asis.prof, fecha: o.fecha, entrada: f.entrada.value, salida: f.salida.value || null, motivo: f.motivo.value }) });
      } catch (err) { $(".error", c).textContent = err.message; return; }
      cerrar();
      resumen();
    });
  }

  // --- Cuándo se comprueba -------------------------------------------------------------------

  // Al entrar en la app (cuando ya se sabe quién es), al volver a ella y cada 5 minutos
  new MutationObserver(() => { if (estado.yo && !asis.visto) { asis.visto = true; exigir("app"); } if (!estado.yo) asis.visto = false; })
    .observe($("#quien"), { childList: true, characterData: true, subtree: true });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && estado.yo) exigir("app"); });
  setInterval(() => { if (!document.hidden && estado.yo && !asis.abierto) exigir("app"); }, 5 * 60 * 1000);

  window.exigirFichaje = exigir;  // «Tu día» (tareas.js) espera a que fiche antes de enseñarse: primero la asistencia, después el panel

  // Primer cobro del día: antes de abrir la venta o de cobrar una deuda, comprueba que ha fichado
  for (const nombre of ["abrirNuevaVenta", "tkCobrarDeuda"]) {
    const original = window[nombre];
    if (typeof original !== "function") continue;
    window[nombre] = async (...args) => { if (await exigir("cobro")) return original(...args); };
  }
})();
