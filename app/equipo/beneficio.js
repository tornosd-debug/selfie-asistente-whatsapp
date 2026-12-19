// Caja › Lo que te queda (solo administración): el camino del dinero paso a paso, de lo facturado a lo que queda
// antes de impuestos, por día, semana o mes, y la marcha del mes. Estimación para decidir: no es contabilidad.
// Los gastos se meten a mano por categoría; cuando llegue la fase de gastos, las facturas y el banco los sustituyen.

const bf = { vista: "dia", fecha: "" };
const DIAS_SEMANA = ["L", "M", "X", "J", "V", "S", "D"];

(function montarBeneficio() {
  const principal = $("#cj-principal");
  if (!principal) return;
  $("#cj-dias").insertAdjacentHTML("beforebegin", `<section id="bf-panel" class="bf-panel" hidden></section>`);
  const cargarCaja = CARGAR_VISTA.caja;
  CARGAR_VISTA.caja = () => {
    cargarCaja();
    if (estado.yo?.rol === "admin") cargarBeneficio();
    else $("#bf-panel").hidden = true;
  };
})();

function textoFechaBf(r) {
  const f = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });
  return r.desde === r.hasta ? f(r.hasta) : `del ${f(r.desde)} al ${f(r.hasta)}`;
}

async function cargarBeneficio() {
  const panel = $("#bf-panel");
  panel.hidden = false;
  if (!panel.innerHTML) panel.innerHTML = `<p class="nota">Cargando…</p>`;
  let r;
  try {
    r = await api(`/caja/beneficio?${new URLSearchParams({ vista: bf.vista, ...(bf.fecha ? { fecha: bf.fecha } : {}) })}`);
  } catch (err) { panel.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const coste = r.coste_abrir;
  panel.innerHTML = `
    <div class="bf-cabecera">
      <div><h3>Lo que te queda</h3><p class="nota">De lo facturado a lo que es tuyo, ${esc(textoFechaBf(r))}. Solo lo ve administración.</p></div>
      <div class="bf-controles">
        <input type="date" class="bf-fecha" value="${r.fecha}" aria-label="Fecha">
        <div class="bf-vistas" role="group">${[["dia", "Día"], ["semana", "Semana"], ["mes", "Mes"]].map(([v, t]) =>
          `<button type="button" data-vista="${v}" class="${bf.vista === v ? "" : "secundario"}">${t}</button>`).join("")}</div>
        <button type="button" class="secundario bf-gastos">⚙ Gastos del negocio</button>
        <button type="button" class="secundario bf-calendario">📅 Festivos y medias jornadas</button>
      </div>
    </div>
    <div class="bf-dos">
      <div class="tarjeta bf-camino">
        ${!r.configurado ? `<p class="bf-aviso">Aún no has metido tus gastos: lo que sale «sin contar» no se resta. Pulsa «Gastos del negocio».</p>` : ""}
        ${coste.total ? `<p class="bf-coste">🕐 En estas fechas te cuesta abrir <b>${euros(coste.total)}</b>: equipo ${euros(coste.equipo)} · fijos ${euros(coste.fijos)} · marketing ${euros(coste.marketing)}
          <span class="nota">(lo del mes repartido entre los ${coste.dias_mes} días que abres; aquí entran ${coste.dias})</span></p>` : ""}
        <div class="bf-filas">${filasCamino(r.camino)}</div>
        <p class="nota bf-pie">${r.de_cada_100 != null ? `De cada 100 € facturados te quedan <b>${Math.round(r.de_cada_100)} €</b>. ` : ""}Antes del impuesto sobre el beneficio. Es una estimación para decidir, no la contabilidad: tu gestoría tiene la última palabra.</p>
      </div>
      ${marchaMes(r.mes_en_curso, r.punto_equilibrio_dia, r.vista === "dia" ? r.cobrado : null)}
    </div>`;
  $(".bf-fecha", panel).addEventListener("change", (e) => { bf.fecha = e.target.value; cargarBeneficio(); });
  $$(".bf-vistas button", panel).forEach((b) => b.addEventListener("click", () => { bf.vista = b.dataset.vista; cargarBeneficio(); }));
  $(".bf-gastos", panel).addEventListener("click", abrirGastosNegocio);
  $(".bf-calendario", panel).addEventListener("click", abrirCalendario);
}

function filasCamino(camino) {
  const tope = Math.max(...camino.map((x) => Math.abs(x.importe || 0)), 1);
  let corriendo = 0;
  return camino.map((x) => {
    const v = x.importe || 0;
    let izq, ancho;
    if (x.total || x.clave === "facturado") { izq = 0; ancho = Math.abs(v); corriendo = v; }
    else if (v < 0) { izq = corriendo + v; ancho = -v; corriendo += v; }
    else { izq = corriendo; ancho = v; corriendo += v; }
    const pct = (n) => `${Math.max(0, Math.min(100, (n / tope) * 100)).toFixed(2)}%`;
    const clase = x.total ? (x.clave === "queda" ? (v < 0 ? "bf-queda bf-perdida" : "bf-queda") : "bf-subtotal")
      : x.sin_contar ? "bf-sinc" : (v < 0 ? "bf-resta" : "bf-suma");
    const importe = x.sin_contar ? `<span class="bf-sin">sin contar</span>`
      : `${x.clave === "queda" && camino.some((y) => y.sin_contar) ? "como mucho " : ""}${euros(v)}`;
    const extra = [x.nota ? `<p class="nota">${esc(x.nota)}</p>` : "",
      x.detalle.length ? `<table class="bf-detalle">${x.detalle.map(([t, n]) => `<tr><td>${esc(t)}</td><td class="num">${euros(-n)}</td></tr>`).join("")}</table>` : ""].join("");
    return `<details class="bf-fila ${clase}${x.total ? " bf-total" : ""}">
      <summary><span class="bf-nombre">${esc(x.nombre)}</span>
        <span class="bf-barra">${x.sin_contar ? `<i class="bf-rayas"></i>` : `<i style="left:${pct(izq)};width:${pct(ancho)}"></i>`}</span>
        <span class="bf-importe">${importe}${x.estimado && !x.sin_contar ? `<small class="bf-estimado">≈ estimado</small>` : ""}</span></summary>
      ${extra || `<p class="nota">Sin más detalle.</p>`}
    </details>`;
  }).join("");
}

function marchaMes(m, equilibrio, cobradoHoy) {
  const mes = new Date(m.mes + "T12:00:00").toLocaleDateString("es-ES", { month: "long" });
  const va = m.prevision != null && m.mes_normal != null ? m.prevision - m.mes_normal : null;
  return `<div class="tarjeta bf-mes">
    <h4>Cómo va ${esc(mes)}</h4>
    <p class="nota">Día abierto ${m.dia_abierto} de ${m.dias_abiertos} · quedan ${m.dias_restantes}${m.medias_restantes ? ` (${m.medias_restantes} de media jornada)` : ""}</p>
    ${m.dias_especiales.length ? `<p class="nota bf-especiales">${m.dias_especiales.map((d) => `${d.tipo === "festivo" ? "🔒" : "◐"} ${new Date(d.fecha + "T12:00:00").getDate()}: ${esc(d.nombre)}${d.tipo === "media" ? " (media jornada)" : ""}`).join(" · ")}</p>` : ""}
    <div class="bf-cifra"><span class="nota">Vendido este mes</span><b>${euros(m.vendido)}</b></div>
    <div class="bf-cifra"><span class="nota">Tu mes normal ${m.mes_normal_origen === "a mano" ? "(puesto a mano)" : m.mes_normal ? `(${esc(m.mes_normal_origen)})` : ""}</span><b>${m.mes_normal != null ? euros(m.mes_normal) : "sin datos"}</b></div>
    <div class="bf-cifra"><span class="nota">Si sigues así</span><b class="${va == null ? "" : va < 0 ? "bf-mal" : "bf-bien"}">${m.prevision != null ? "≈ " + euros(m.prevision) : "—"}</b></div>
    ${va == null ? `<p class="nota">Para comparar hace falta el mes normal: sale de los meses anteriores con ventas o lo pones en «Gastos del negocio».</p>`
      : va < 0 ? `<p class="bf-mal-caja">Cerrarías ${euros(-va)} por debajo de tu mes normal. Te faltan <b>${m.citas_que_faltan} citas</b> de ${euros(m.ticket_medio)} en ${m.dias_restantes} días${m.citas_al_dia ? ` (unas ${String(m.citas_al_dia).replace(".", ",")} al día)` : ""}.</p>`
      : `<p class="bf-bien-caja">Vas ${euros(va)} por encima de tu mes normal.</p>`}
    <p class="nota">La previsión cuenta cada día según lo que suele facturar ese día de la semana${Object.keys(m.pesos).length ? ` (${Object.entries(m.pesos).map(([d, p]) => `${d.slice(0, 3)} ${Math.round(p * 100)} %`).join(", ")} de un día medio)` : ""}, sin festivos y con las medias jornadas a la mitad.</p>
    ${equilibrio ? `<p class="nota">Un día cubre sus gastos a partir de <b>${euros(equilibrio)}</b> facturados${cobradoHoy != null ? (cobradoHoy >= equilibrio ? ": <b class='bf-bien'>este día ya los cubre</b>." : `: a este día le faltan ${euros(equilibrio - cobradoHoy)}.`) : "."}</p>` : ""}
  </div>`;
}

async function abrirGastosNegocio() {
  const caja = ventanaCaja("Gastos del negocio", `<p class="nota">Cargando…</p>`, `<button type="submit" form="bf-form">💾 Guardar</button>`);
  let g;
  try { g = await api("/caja/gastos"); } catch (err) { $(".cj-cuerpo", caja).innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const opciones = (sel) => Object.entries(g.categorias).map(([k, c]) => `<option value="${k}" ${k === sel ? "selected" : ""}>${esc(c.nombre)}</option>`).join("");
  const fila = (x = { categoria: "alquiler", concepto: "", importe_mensual: 0 }) => `<tr>
    <td><select name="categoria">${opciones(x.categoria)}</select></td>
    <td><input name="concepto" maxlength="120" value="${esc(x.concepto)}" placeholder="Opcional"></td>
    <td><input name="importe" type="number" min="0" step="0.01" value="${x.importe_mensual}"></td>
    <td><button type="button" class="secundario bf-quitar" title="Quitar">✕</button></td></tr>`;
  $(".cj-cuerpo", caja).innerHTML = `
    <form id="bf-form" class="bf-form">
      <p class="nota">Lo que te cuesta el negocio <b>al mes</b>, por categoría. OlivIA lo reparte entre los días que abres. Son las mismas categorías que tendrán las facturas y el extracto del banco: cuando los metamos, sustituirán a estas cifras.</p>
      <table class="tabla"><thead><tr><th>Categoría</th><th>Concepto</th><th>€ al mes</th><th></th></tr></thead>
        <tbody>${(g.gastos.length ? g.gastos : [{ categoria: "alquiler", concepto: "", importe_mensual: 0 }, { categoria: "personal", concepto: "", importe_mensual: 0 }]).map(fila).join("")}</tbody></table>
      <button type="button" class="secundario bf-anadir">+ Añadir gasto</button>
      <div class="bf-ajustes">
        <label>% de producto sobre ventas sin IVA <input name="pct_producto" type="number" min="0" max="100" step="0.1" value="${g.pct_producto}">
          <span class="nota">Si pones «Productos y consumibles» arriba, se usa eso en su lugar.</span></label>
        <label>% de comisiones sobre ventas sin IVA <input name="pct_comisiones" type="number" min="0" max="100" step="0.1" value="${g.pct_comisiones}">
          <span class="nota">Aproximado: los tramos reales con el gatillo del centro van en el informe mensual.</span></label>
        <fieldset><legend>Días que abres</legend>${DIAS_SEMANA.map((d, i) => `<label class="casilla"><input type="checkbox" name="dia" value="${i}" ${g.dias_abiertos.includes(i) ? "checked" : ""}> ${d}</label>`).join("")}</fieldset>
        <label>Tu mes normal (opcional) <input name="mes_normal" type="number" min="0" step="1" value="${g.mes_normal ?? ""}" placeholder="Si lo dejas vacío, la media de los 3 meses anteriores">
          <span class="nota">Facturación de un mes normal, con IVA.</span></label>
      </div>
      <p class="error" role="alert"></p>
    </form>`;
  const form = $("#bf-form", caja);
  const cuerpo = $("tbody", form);
  cuerpo.addEventListener("click", (e) => { if (e.target.closest(".bf-quitar")) e.target.closest("tr").remove(); });
  $(".bf-anadir", form).addEventListener("click", () => cuerpo.insertAdjacentHTML("beforeend", fila()));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const gastos = $$("tbody tr", form).map((tr) => ({ categoria: $("[name=categoria]", tr).value, concepto: $("[name=concepto]", tr).value.trim(),
      importe_mensual: Number($("[name=importe]", tr).value || 0) })).filter((x) => x.importe_mensual > 0);
    const dias = $$("[name=dia]:checked", form).map((x) => Number(x.value));
    if (!dias.length) { $(".error", form).textContent = "Marca al menos un día que abras."; return; }
    try {
      await api("/caja/gastos", { method: "PUT", body: JSON.stringify({ gastos, dias_abiertos: dias,
        pct_producto: Number(form.pct_producto.value || 0), pct_comisiones: Number(form.pct_comisiones.value || 0),
        mes_normal: form.mes_normal.value === "" ? null : Number(form.mes_normal.value) }) });
      cerrarNueva();
      cargarBeneficio();
    } catch (err) { $(".error", form).textContent = err.message; }
  });
}

async function abrirCalendario() {
  const caja = ventanaCaja("Festivos y medias jornadas", `<p class="nota">Cargando…</p>`, `<button type="submit" form="bf-cal">💾 Guardar</button>`);
  let r;
  try { r = await api("/caja/calendario"); } catch (err) { $(".cj-cuerpo", caja).innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const fila = (d = { fecha: "", mes_dia: "", tipo: "festivo", nombre: "", hora_apertura: "", hora_cierre: "" }) => `<tr>
    <td><select name="cuando"><option value="anual" ${d.mes_dia ? "selected" : ""}>Todos los años</option><option value="fecha" ${d.mes_dia ? "" : "selected"}>Solo ese día</option></select></td>
    <td><input type="date" name="fecha" value="${d.fecha || (d.mes_dia ? `2026-${d.mes_dia}` : "")}" required></td>
    <td><select name="tipo"><option value="festivo" ${d.tipo === "festivo" ? "selected" : ""}>Festivo (cerrado)</option><option value="media" ${d.tipo === "media" ? "selected" : ""}>Media jornada</option></select></td>
    <td><input name="nombre" maxlength="120" value="${esc(d.nombre)}"></td>
    <td><input type="time" name="hora_apertura" value="${esc(d.hora_apertura || "")}" title="Abre a las (vacío = hora normal)"> – <input type="time" name="hora_cierre" value="${esc(d.hora_cierre || "")}" title="Cierra a las (vacío = hora normal)"></td>
    <td><button type="button" class="secundario bf-quitar" title="Quitar">✕</button></td></tr>`;
  $(".cj-cuerpo", caja).innerHTML = `
    <form id="bf-cal" class="bf-form">
      <p class="nota">Los festivos se copiaron de Koibox (Configuración › Festivos). Semana Santa, Feria y Corpus cambian cada año: añade los del año que viene cuando se publiquen y marca como «media jornada» los días que abráis menos horas (24 y 31 de diciembre, días de Feria o Semana Santa) y pon la hora de cierre (o de apertura): esa hora recorta los turnos de todo el equipo, los huecos que ofrece OlivIA y la agenda. Los sábados no hace falta: la previsión ya sabe lo que suele facturar un sábado.</p>
      <table class="tabla"><thead><tr><th>Se repite</th><th>Fecha</th><th>Tipo</th><th>Nombre</th><th>Horario (solo media jornada)</th><th></th></tr></thead>
        <tbody>${r.dias.map(fila).join("")}</tbody></table>
      <button type="button" class="secundario bf-anadir">+ Añadir día</button>
      <p class="error" role="alert"></p>
    </form>`;
  const form = $("#bf-cal", caja);
  const cuerpo = $("tbody", form);
  cuerpo.addEventListener("click", (e) => { if (e.target.closest(".bf-quitar")) e.target.closest("tr").remove(); });
  $(".bf-anadir", form).addEventListener("click", () => cuerpo.insertAdjacentHTML("beforeend", fila()));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const dias = $$("tbody tr", form).map((tr) => {
      const f = $("[name=fecha]", tr).value, anual = $("[name=cuando]", tr).value === "anual";
      return { fecha: anual ? null : f, mes_dia: anual ? f.slice(5) : "", tipo: $("[name=tipo]", tr).value, nombre: $("[name=nombre]", tr).value.trim(), hora_apertura: $("[name=hora_apertura]", tr).value, hora_cierre: $("[name=hora_cierre]", tr).value };
    });
    try {
      await api("/caja/calendario", { method: "PUT", body: JSON.stringify({ dias }) });
      cerrarNueva();
      cargarBeneficio();
    } catch (err) { $(".error", form).textContent = err.message; }
  });
}
