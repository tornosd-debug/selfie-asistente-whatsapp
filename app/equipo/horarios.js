// Editor de horarios por semana (turnos partidos, repetir varias semanas) y de vacaciones/ausencias.
// Va aparte de modulos.js: lo llama cargarHorarios() cuando pinta la tabla. Solo administración.
"use strict";

const DIAS_ED = [["lunes", "Lunes"], ["martes", "Martes"], ["miercoles", "Miércoles"], ["jueves", "Jueves"],
  ["viernes", "Viernes"], ["sabado", "Sábado"], ["domingo", "Domingo"]];
const TIPOS_AUSENCIA = { vacaciones: "Vacaciones", asuntos: "Asuntos propios", baja: "Baja", otro: "Ausente" };
const REPETIR_HORARIO = [[1, "Solo esta semana"], [4, "Las próximas 4 semanas"], [8, "Las próximas 8 semanas"],
  [13, "Las próximas 13 semanas (3 meses)"], [26, "Las próximas 26 semanas (6 meses)"], [52, "Todo un año"]];
let plantillasH = [];
let edH = null; // { id, nombre, dias: {lunes: [[ini, fin], ...]} }

// Festivos y medias jornadas: viven en Horarios (antes en Caja › Lo que te queda)
(function montarFestivos() {
  const cab = $("#vista-horarios .modulo-cabecera");
  if (!cab) return;
  cab.insertAdjacentHTML("beforeend", `<button type="button" id="hr-festivos" class="secundario">📅 Festivos y medias jornadas</button>`);
  $("#hr-festivos").addEventListener("click", abrirCalendario);
})();

function montarEdicionHorarios(caja) {
  $$("[data-editar-horario]", caja).forEach((b) => b.addEventListener("click", () => abrirEditorHorario(+b.dataset.editarHorario)));
  if (edH && !$("#editor-horario").hidden && !(mod.datosSemana.profesionales || []).some((p) => p.profesional_id === edH.id)) cerrarEditorHorario();
  cargarAusencias();
}

function tramosBase(p) {
  const dias = {};
  DIAS_ED.forEach(([k], i) => { dias[k] = (p.dias[i].tramos_base || []).map((t) => [t[0], t[1]]); });
  return dias;
}

function abrirEditorHorario(id) {
  const p = mod.datosSemana.profesionales.find((x) => x.profesional_id === id);
  if (!p) return;
  edH = { id, nombre: p.profesional, dias: tramosBase(p) };
  api("/horarios/plantillas").then((l) => { plantillasH = l; pintarEditorHorario(); }).catch(() => {});
  pintarEditorHorario();
  $("#editor-horario").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function cerrarEditorHorario() { edH = null; $("#editor-horario").hidden = true; }

function leerEditor() {
  $$("#editor-horario [data-dia]").forEach((fila) => {
    edH.dias[fila.dataset.dia] = $$(".turno", fila).map((t) => { const i = $$("input", t); return [i[0].value, i[1].value]; })
      .filter((t) => t[0] || t[1]);
  });
}

function pintarEditorHorario() {
  const caja = $("#editor-horario");
  const d = mod.datosSemana;
  const otras = d.profesionales.filter((p) => p.profesional_id !== edH.id);
  caja.hidden = false;
  caja.innerHTML = `
    <h4>Horario de ${esc(edH.nombre)} · semana ${d.semana} (${esc(fechaCorta(d.dias[0]))} – ${esc(fechaCorta(d.dias[6]))})</h4>
    <p class="nota">Un día sin turnos es día libre. Para un horario partido añade un segundo turno (mañana y tarde).</p>
    ${DIAS_ED.map(([k, nombre]) => `
      <div class="fila-dia" data-dia="${k}">
        <b>${nombre}</b>
        <div>
          <div class="turnos">${edH.dias[k].map((t, i) => turnoHtml(t, i)).join("") || `<small class="nota">Libra</small>`}</div>
          <div class="rapidos">
            <button type="button" class="secundario" data-rapido="9:00-14:00">Mañana</button>
            <button type="button" class="secundario" data-rapido="16:00-20:00">Tarde</button>
            <button type="button" class="secundario" data-rapido="9:00-14:00,16:00-20:00">Partido</button>
            <button type="button" class="secundario" data-mas>+ turno</button>
            <button type="button" class="secundario" data-libra>Libra</button>
          </div>
        </div>
      </div>`).join("")}
    <div class="barra-acciones">
      <button type="button" class="secundario" id="ed-lv">Lunes a viernes como el lunes</button>
      <button type="button" class="secundario" id="ed-anterior">Copiar semana pasada</button>
      ${otras.length ? `<select id="ed-copiar"><option value="">Copiar de otra…</option>${otras.map((p) => `<option value="${p.profesional_id}">${esc(p.profesional)}</option>`).join("")}</select>` : ""}
    </div>
    <div class="barra-acciones">
      ${plantillasH.length ? `<select id="ed-plantilla"><option value="">Usar un horario guardado…</option>${plantillasH.map((x) => `<option value="${x.id}">${esc(x.nombre)}</option>`).join("")}</select>
        <button type="button" class="secundario" id="ed-borrar-plantilla" hidden>Borrar este guardado</button>` : ""}
      <input id="ed-nombre-plantilla" maxlength="80" placeholder="Nombre (p. ej. Partido L-V)">
      <button type="button" class="secundario" id="ed-guardar-plantilla">Guardar para repetir a futuro</button>
    </div>
    <div class="barra-acciones">
      <label>Repetir <select id="ed-repetir">${REPETIR_HORARIO.map(([n, t]) => `<option value="${n}">${esc(t)}</option>`).join("")}<option value="concretas">Solo en las semanas que elija…</option></select></label>
      <label id="ed-concretas" hidden>Semanas nº <input id="ed-numeros" placeholder="1, 3, 8" size="14" inputmode="numeric"></label>
      <small class="nota" id="ed-concretas-nota" hidden>Número de semana del año (1–53): se aplica a la próxima vez que llegue cada una, y a la semana que estás editando.</small>
      <button type="button" id="ed-guardar">Guardar horario</button>
      <button type="button" class="secundario" id="ed-cerrar">Cancelar</button>
    </div>
    <p class="error" id="ed-error" role="alert"></p>`;
  const ligar = () => {
    $$("[data-dia]", caja).forEach((fila) => {
      const k = fila.dataset.dia;
      $$("[data-rapido]", fila).forEach((b) => b.addEventListener("click", () => {
        leerEditor();
        edH.dias[k] = b.dataset.rapido.split(",").map((x) => x.split("-").map((h) => h.padStart(5, "0")));
        pintarEditorHorario();
      }));
      $("[data-mas]", fila).addEventListener("click", () => {
        leerEditor();
        const ult = edH.dias[k][edH.dias[k].length - 1];
        edH.dias[k].push(ult ? [ult[1], ""] : ["09:00", "14:00"]);
        pintarEditorHorario();
      });
      $("[data-libra]", fila).addEventListener("click", () => { leerEditor(); edH.dias[k] = []; pintarEditorHorario(); });
      $$("[data-quitar]", fila).forEach((b) => b.addEventListener("click", () => {
        leerEditor();
        edH.dias[k].splice(+b.dataset.quitar, 1);
        pintarEditorHorario();
      }));
    });
  };
  ligar();
  $("#ed-lv").addEventListener("click", () => {
    leerEditor();
    for (const k of ["martes", "miercoles", "jueves", "viernes"]) edH.dias[k] = edH.dias.lunes.map((t) => [...t]);
    pintarEditorHorario();
  });
  $("#ed-anterior").addEventListener("click", async () => {
    const antes = new Date(d.dias[0] + "T12:00:00");
    antes.setDate(antes.getDate() - 7);
    try {
      const r = await api(`/horarios/semana?fecha=${antes.toISOString().slice(0, 10)}`);
      const p = r.profesionales.find((x) => x.profesional_id === edH.id);
      if (p) { edH.dias = tramosBase(p); pintarEditorHorario(); }
    } catch (err) { $("#ed-error").textContent = err.message; }
  });
  const otra = $("#ed-copiar");
  if (otra) otra.addEventListener("change", () => {
    const p = d.profesionales.find((x) => String(x.profesional_id) === otra.value);
    if (p) { edH.dias = tramosBase(p); pintarEditorHorario(); }
  });
  $("#ed-repetir").addEventListener("change", (ev) => {
    const c = ev.target.value === "concretas";
    $("#ed-concretas").hidden = !c;
    $("#ed-concretas-nota").hidden = !c;
  });
  const sel = $("#ed-plantilla");
  if (sel) sel.addEventListener("change", () => {
    const x = plantillasH.find((q) => String(q.id) === sel.value);
    $("#ed-borrar-plantilla").hidden = !x;
    if (!x) return;
    leerEditor();
    edH.dias = Object.fromEntries(DIAS_ED.map(([k]) => [k, (x.tramos[k] || []).map((tr) => [...tr])]));
    pintarEditorHorario();
  });
  const borrar = $("#ed-borrar-plantilla");
  if (borrar) borrar.addEventListener("click", async () => {
    const x = plantillasH.find((q) => String(q.id) === sel.value);
    if (!x) return;
    try { await api(`/horarios/plantillas/${x.id}`, { method: "DELETE" }); plantillasH = plantillasH.filter((q) => q.id !== x.id); leerEditor(); pintarEditorHorario(); }
    catch (err) { $("#ed-error").textContent = err.message; }
  });
  $("#ed-guardar-plantilla").addEventListener("click", async () => {
    leerEditor();
    const nombre = $("#ed-nombre-plantilla").value.trim();
    if (!nombre) { $("#ed-error").textContent = "Ponle un nombre al horario para guardarlo."; return; }
    try {
      await api("/horarios/plantillas", { method: "POST", body: JSON.stringify({ nombre, tramos: edH.dias }) });
      plantillasH = await api("/horarios/plantillas");
      pintarEditorHorario();
      $("#ed-error").textContent = `Guardado como «${nombre}». Lo encontrarás en «Usar un horario guardado».`;
    } catch (err) { $("#ed-error").textContent = err.message; }
  });
  $("#ed-cerrar").addEventListener("click", cerrarEditorHorario);
  $("#ed-guardar").addEventListener("click", async (ev) => {
    leerEditor();
    const boton = ev.currentTarget;
    boton.disabled = true;
    $("#ed-error").textContent = "";
    try {
      const cuerpo = { fecha: d.dias[0], tramos: edH.dias, semanas: 1 };
      if ($("#ed-repetir").value === "concretas") {
        const nums = ($("#ed-numeros").value.match(/\d+/g) || []).map(Number);
        if (!nums.length) throw new Error("Escribe los números de semana, por ejemplo 1, 3, 8.");
        cuerpo.numeros_semana = nums;
      } else cuerpo.semanas = +$("#ed-repetir").value;
      const r = await api(`/horarios/profesional/${edH.id}`, { method: "PUT", body: JSON.stringify(cuerpo) });
      cerrarEditorHorario();
      await cargarHorarios(false);
      $("#titulo-semana").title = `Guardado: ${r.desde} a ${r.hasta}`;
    } catch (err) { $("#ed-error").textContent = err.message; }
    boton.disabled = false;
  });
}

function turnoHtml(t, i) {
  return `<span class="turno"><input type="time" value="${esc(t[0])}" step="900" aria-label="Entrada"> – <input type="time" value="${esc(t[1])}" step="900" aria-label="Salida"> <button type="button" class="secundario" data-quitar="${i}" aria-label="Quitar turno">×</button></span>`;
}

// --- Vacaciones y ausencias ------------------------------------------------------

async function cargarAusencias() {
  const caja = $("#ausencias");
  if (!puedeHorarios()) { caja.hidden = true; return; }
  caja.hidden = false;
  let lista;
  try { lista = await api("/ausencias"); } catch (err) { caja.hidden = false; return error(caja, err); }
  const profs = mod.datosSemana.profesionales;
  caja.innerHTML = `
    <h4>Vacaciones y ausencias</h4>
    <p class="nota">Quita a la profesional de la agenda, de WhatsApp y de las reservas web esos días. Las citas que ya tenga no se mueven solas: te aviso para que las pases a otra persona. No rellena el registro de jornada.</p>
    <form id="form-ausencia">
      <label>Quién <select name="profesional_id" required>${profs.map((p) => `<option value="${p.profesional_id}">${esc(p.profesional)}</option>`).join("")}</select></label>
      <label>Desde <input type="date" name="desde" required value="${esc(mod.semana)}"></label>
      <label>Hasta <input type="date" name="hasta" required value="${esc(mod.semana)}"></label>
      <label>Tipo <select name="tipo">${Object.entries(TIPOS_AUSENCIA).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
      <label>Nota <input name="nota" maxlength="200" placeholder="opcional"></label>
      <button type="submit">Añadir</button>
    </form>
    <p class="error" id="error-ausencia" role="alert">${esc(mod.avisoAusencia || "")}</p>
    <ul>${lista.map((a) => `<li><span><b>${esc(a.profesional)}</b> · ${esc(TIPOS_AUSENCIA[a.tipo] || a.tipo)} · ${a.desde === a.hasta ? esc(fechaCorta(a.desde)) : `${esc(fechaCorta(a.desde))} – ${esc(fechaCorta(a.hasta))}`}${a.nota ? ` · ${esc(a.nota)}` : ""}</span>
      <button type="button" class="secundario pequeno" data-quitar-ausencia="${a.id}">Quitar</button></li>`).join("") || `<li class="nota">Sin ausencias próximas.</li>`}</ul>`;
  const desde = $("[name=desde]", caja), hasta = $("[name=hasta]", caja);
  desde.addEventListener("change", () => { if (hasta.value < desde.value) hasta.value = desde.value; });
  $("#form-ausencia").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.currentTarget);
    $("#error-ausencia").textContent = "";
    try {
      const r = await api("/ausencias", { method: "POST", body: JSON.stringify({
        profesional_id: +f.get("profesional_id"), desde: f.get("desde"), hasta: f.get("hasta"), tipo: f.get("tipo"), nota: f.get("nota") || "" }) });
      mod.avisoAusencia = "";
      if (r.citas_afectadas) {
        mod.avisoAusencia = `Ojo: tiene ${r.citas_afectadas} cita${r.citas_afectadas === 1 ? "" : "s"} en esas fechas (${r.fechas_con_citas.map(fechaCorta).join(", ")}). Hay que pasarlas a otra persona o avisar a la clienta.`;
      }
      await cargarHorarios(false);
    } catch (err) { $("#error-ausencia").textContent = err.message; }
  });
  $$("[data-quitar-ausencia]", caja).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api(`/ausencias/${b.dataset.quitarAusencia}`, { method: "DELETE" }); await cargarHorarios(false); }
    catch (err) { $("#error-ausencia").textContent = err.message; b.disabled = false; }
  }));
}
