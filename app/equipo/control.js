// Configuración › Control (solo la propietaria): la contabilidad fácil de entender. Arriba, lo que entró, lo que salió y lo
// que queda este mes, trimestre o año; el IVA; los gastos por categoría; los últimos 12 meses y lo que falta por ordenar.
// Debajo, «Lo que te queda» día a día (antes en Caja). Es control interno para decidir, no contabilidad oficial.

const ct = { vista: "mes", fecha: "" };
bf.vista = "mes";  // «Lo que te queda» aquí arranca por mes

(function montarControl() {
  const CONFIG = [["equipo", "Equipo e importación"], ["catalogo", "Catálogo"], ["horarios", "Horarios"], ["tickets", "Tickets"], ["personal", "Personal"], ["control", "Control"]];
  $("#app").insertAdjacentHTML("beforeend", `<section id="vista-control" class="vista modulo control" hidden>
    <div class="pestanas config-pestanas">${CONFIG.map(([v, t]) =>
      `<button class="secundario${v === "control" ? " activa" : ""}" data-config="${v}"${v === "personal" || v === "control" ? " data-solo-propietaria" : ""}>${t}</button>`).join("")}</div>
    <div class="modulo-cuerpo"><div id="ct-resumen"></div>
      <section id="bf-panel" class="bf-panel ct-dia" hidden></section></div></section>`);
  $$("#vista-control [data-config]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.config)));
  // «Control» en las pestañas de las demás pantallas de Configuración
  for (const v of ["equipo", "catalogo", "horarios", "tickets", "personal"]) {
    const barra = $(`#vista-${v} .config-pestanas`);
    if (!barra) continue;
    const b = document.createElement("button");
    b.className = "secundario"; b.dataset.config = "control"; b.dataset.soloPropietaria = ""; b.textContent = "Control";
    b.hidden = !(estado.yo && estado.yo.rol === "admin");
    b.addEventListener("click", () => irA("control"));
    barra.appendChild(b);
  }
  CARGAR_VISTA.control = () => { cargarControl(); cargarBeneficio(); };
})();

const NOMBRE_VISTA = { mes: "Mes", trimestre: "Trimestre", año: "Año" };

function textoPeriodo(r) {
  const f = (iso, o) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", o);
  if (r.vista === "mes") { const m = f(r.desde, { month: "long", year: "numeric" }).replace(" de ", " "); return m[0].toUpperCase() + m.slice(1); }
  if (r.vista === "trimestre") return `${Math.floor(new Date(r.desde + "T12:00:00").getMonth() / 3) + 1}.º trimestre de ${new Date(r.desde + "T12:00:00").getFullYear()}`;
  return `Año ${new Date(r.desde + "T12:00:00").getFullYear()}`;
}

function moverPeriodo(r, sentido) {
  const d = new Date(r.desde + "T12:00:00");
  d.setMonth(d.getMonth() + sentido * ({ mes: 1, trimestre: 3, año: 12 }[r.vista]));
  ct.fecha = d.toISOString().slice(0, 10);
  cargarControl();
}

const ORIGEN = {
  facturas: ["facturas", "ok", "Sale de tus facturas confirmadas"],
  estimado: ["a mano", "aviso", "Cifra mensual puesta a mano en «Gastos del negocio»: sube las facturas para que sea real"],
  mixto: ["mixto", "aviso", "Algunos meses con facturas y otros con la cifra a mano"],
  porcentaje: ["%", "aviso", "Un porcentaje de las ventas sin IVA (se cambia en «Gastos del negocio»)"],
  caja: ["efectivo", "ok", "Salidas de dinero en efectivo de la caja y de los sobres"],
};

async function cargarControl() {
  const caja = $("#ct-resumen");
  if (!caja.innerHTML) caja.innerHTML = `<p class="nota">Cargando…</p>`;
  let r;
  try { r = await api(`/control?${new URLSearchParams({ vista: ct.vista, ...(ct.fecha ? { fecha: ct.fecha } : {}) })}`); }
  catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const bien = r.resultado >= 0;
  const tope = Math.max(...r.gastos.map((g) => g.importe), 1);
  caja.innerHTML = `
    <div class="ct-cabecera">
      <div><h2>Control</h2><p class="nota">Lo que entra, lo que sale y lo que te queda, explicado sin números raros. Control interno para decidir: la gestoría hace la contabilidad oficial.</p></div>
      <div class="ct-controles">
        <button type="button" class="secundario ct-ant" aria-label="Anterior">‹</button>
        <b class="ct-periodo">${esc(textoPeriodo(r))}</b>
        <button type="button" class="secundario ct-sig" aria-label="Siguiente">›</button>
        <div class="bf-vistas" role="group">${Object.entries(NOMBRE_VISTA).map(([v, t]) =>
          `<button type="button" data-vista="${v}" class="${ct.vista === v ? "" : "secundario"}">${t}</button>`).join("")}</div>
      </div>
    </div>
    ${r.en_curso ? `<p class="nota">Este periodo aún no ha terminado: las cifras son las de hoy.</p>` : ""}
    <div class="ct-tarjetas">
      <div class="tarjeta ct-t"><span class="nota">Entra (ventas sin IVA)</span><b>${euros(r.ingresos)}</b><span class="nota">${r.tickets} tickets · cobrado con IVA ${euros(r.cobrado)}</span></div>
      <div class="tarjeta ct-t"><span class="nota">Sale (gastos)</span><b>${euros(r.gastos_total)}</b><span class="nota">${r.gastos.length} ${r.gastos.length === 1 ? "categoría" : "categorías"}</span></div>
      <div class="tarjeta ct-t ${bien ? "ct-bien" : "ct-mal"}"><span class="nota">Te queda (antes de impuestos)</span><b>${euros(r.resultado)}</b>
        <span class="nota">${r.margen != null ? `De cada 100 € vendidos, ${bien ? "te quedan" : "pierdes"} ${Math.abs(Math.round(r.margen))} €` : "Sin ventas en este periodo"}</span></div>
      <div class="tarjeta ct-t"><span class="nota">IVA a pagar (aprox.)</span><b>${euros(r.iva.a_pagar)}</b>
        <span class="nota">Cobrado ${euros(r.iva.repercutido)} − pagado ${euros(r.iva.soportado)}</span></div>
    </div>
    <div class="ct-dos">
      <div class="tarjeta">
        <h3>En qué se va el dinero</h3>
        ${r.gastos.length ? `<table class="ct-gastos"><tbody>${r.gastos.map((g) => {
          const [txt, clase, ayuda] = ORIGEN[g.origen] || ["", "", ""];
          return `<tr><td>${esc(g.nombre)}<span class="ct-origen ${clase}" title="${esc(ayuda)}">${esc(txt)}${g.facturas ? ` · ${g.facturas}` : ""}</span>
            <div class="ct-barra"><i style="width:${Math.max(2, g.importe / tope * 100).toFixed(1)}%"></i></div></td>
            <td class="num">${euros(g.importe)}<div class="nota">${Math.round(g.pct)} %</div></td></tr>`;
        }).join("")}</tbody></table>` : `<p class="nota">Aún no hay gastos en este periodo. Sube facturas al Buzón o rellena «Gastos del negocio» más abajo.</p>`}
        <p class="nota">Si hay facturas confirmadas de una categoría, mandan ellas; si no, se usa la cifra mensual de «Gastos del negocio».</p>
      </div>
      <div class="tarjeta">
        <h3>Para ordenar</h3>
        ${r.para_ordenar.length ? `<ul class="ct-tareas">${r.para_ordenar.map((t) =>
          `<li><span>${esc(t.texto)}</span><button type="button" class="secundario" data-ir="${t.ir}">Ir</button></li>`).join("")}</ul>`
          : `<p class="ct-bien-txt">✓ Todo en orden: facturas confirmadas, cargos del banco emparejados.</p>`}
        <h3>Últimos 12 meses</h3>
        ${grafica(r.serie)}
      </div>
    </div>`;
  $$(".bf-vistas button", caja).forEach((b) => b.addEventListener("click", () => { ct.vista = b.dataset.vista; cargarControl(); }));
  $(".ct-ant", caja).addEventListener("click", () => moverPeriodo(r, -1));
  $(".ct-sig", caja).addEventListener("click", () => moverPeriodo(r, 1));
  $$("[data-ir]", caja).forEach((b) => b.addEventListener("click", () => irA(b.dataset.ir)));
}

function grafica(serie) {
  const tope = Math.max(...serie.map((m) => Math.max(m.ingresos, m.gastos)), 1);
  const mes = (iso) => new Date(iso + "-01T12:00:00").toLocaleDateString("es-ES", { month: "short" }).replace(".", "");
  return `<div class="ct-grafica" role="img" aria-label="Ingresos y gastos de los últimos 12 meses">${serie.map((m) => `
    <div class="ct-col" title="${esc(mes(m.mes))}: entra ${euros(m.ingresos)}, sale ${euros(m.gastos)}, queda ${euros(m.resultado)}">
      <div class="ct-pares"><i class="ct-in" style="height:${(m.ingresos / tope * 100).toFixed(1)}%"></i><i class="ct-out" style="height:${(m.gastos / tope * 100).toFixed(1)}%"></i></div>
      <span class="${m.resultado < 0 ? "ct-mal-txt" : ""}">${esc(mes(m.mes))}</span></div>`).join("")}</div>
    <p class="nota"><i class="ct-leyenda ct-in"></i> Entra <i class="ct-leyenda ct-out"></i> Sale. Pasa el ratón por un mes para ver lo que queda.</p>`;
}
