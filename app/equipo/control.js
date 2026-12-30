// Configuración › Control (solo la propietaria): la contabilidad fácil de entender. Arriba, lo que entró, lo que salió y lo
// que queda este mes, trimestre o año; el IVA; los gastos por categoría; los últimos 12 meses y lo que falta por ordenar.
// Debajo, «Lo que te queda» día a día (antes en Caja). Es control interno para decidir, no contabilidad oficial.

const ct = { vista: "mes", fecha: "", sub: "resumen" };
bf.vista = "mes";  // «Lo que te queda» aquí arranca por mes

(function montarControl() {
  const CONFIG = [["equipo", "Equipo e importación"], ["catalogo", "Catálogo"], ["horarios", "Horarios"], ["tickets", "Tickets"], ["personal", "Personal"], ["control", "Control"]];
  $("#app").insertAdjacentHTML("beforeend", `<section id="vista-control" class="vista modulo control" hidden>
    <div class="pestanas config-pestanas">${CONFIG.map(([v, t]) =>
      `<button class="secundario${v === "control" ? " activa" : ""}" data-config="${v}"${v === "personal" || v === "control" ? " data-solo-propietaria" : ""}>${t}</button>`).join("")}</div>
    <div class="modulo-cuerpo">
      <nav class="ct-subtabs" id="ct-subtabs">${[["resumen", "Resumen"], ["gastos", "Gastos"], ["banco", "Banco"], ["proveedores", "Proveedores"], ["pagos", "Pagos"]]
        .map(([v, n]) => `<button type="button" class="secundario${v === ct.sub ? " activa" : ""}" data-sub="${v}">${n}</button>`).join("")}</nav>
      <div id="ct-p-resumen"><div id="ct-resumen"></div><section id="bf-panel" class="bf-panel ct-dia" hidden></section></div>
      <div id="ct-p-gastos" hidden></div>
      <div id="ct-p-banco" hidden></div>
      <div id="ct-p-proveedores" hidden></div>
      <div id="ct-p-pagos" hidden></div></div></section>`);
  $$("#ct-subtabs [data-sub]").forEach((b) => b.addEventListener("click", () => { ct.sub = b.dataset.sub; cargarSubControl(); }));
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
  CARGAR_VISTA.control = cargarSubControl;
})();

function cargarSubControl() {
  $$("#ct-subtabs [data-sub]").forEach((b) => b.classList.toggle("activa", b.dataset.sub === ct.sub));
  for (const v of ["resumen", "gastos", "banco", "proveedores", "pagos"]) $(`#ct-p-${v}`).hidden = v !== ct.sub;
  if (ct.sub === "resumen") { cargarControl(); cargarBeneficio(); }
  else if (ct.sub === "gastos") cargarGastosControl();
  else if (ct.sub === "banco") abrirBanco("#ct-p-banco");
  else if (ct.sub === "pagos") abrirPagos("#ct-p-pagos");
  else cargarProveedoresControl();
}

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
  cargarSubControl();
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
  $$("[data-ir]", caja).forEach((b) => b.addEventListener("click", async () => {
    // «facturas» y «banco» no son pestañas: viven dentro de Configuración › Catálogo
    const d = b.dataset.ir;
    if (d === "facturas" || d === "banco") {
      irA("catalogo");
      await new Promise((r) => setTimeout(r, 500));  // deja que Catálogo termine de pintarse
      await abrirFacturas();
      if (d === "banco") await abrirBanco();
    }
    else irA(d);
  }));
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


// --- Gastos: todas las facturas del periodo (Buzón y escáner) ---------------------------------------------------

const PAGO = { banco: ["✓ banco", "ok"], efectivo: ["✓ efectivo", "ok"], sin_cargo: ["sin pago localizado", "aviso"] };

async function cargarGastosControl() {
  const caja = $("#ct-p-gastos");
  if (!caja.innerHTML) caja.innerHTML = `<p class="nota">Cargando…</p>`;
  let r;
  try { r = await api(`/control/gastos?${new URLSearchParams({ vista: ct.vista, ...(ct.fecha ? { fecha: ct.fecha } : {}) })}`); }
  catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const cab = { desde: r.desde, vista: r.vista };
  caja.innerHTML = `
    <div class="ct-cabecera"><div><h3>Gastos</h3><p class="nota">Las facturas que llegan del Buzón y las que escaneas, con lo que cuestan sin IVA, el IVA y cómo se pagaron. Pulsa una para abrirla.</p></div>
      <div class="ct-controles"><button type="button" class="secundario ct-ant" aria-label="Anterior">‹</button><b class="ct-periodo">${esc(textoPeriodo(cab))}</b>
        <button type="button" class="secundario ct-sig" aria-label="Siguiente">›</button>
        <div class="bf-vistas" role="group">${Object.entries(NOMBRE_VISTA).map(([v, n]) => `<button type="button" data-vista="${v}" class="${ct.vista === v ? "" : "secundario"}">${n}</button>`).join("")}</div></div></div>
    <p class="ct-totales">Sin IVA <b>${euros(r.totales.base)}</b> · IVA <b>${euros(r.totales.iva)}</b> · Total <b>${euros(r.totales.total)}</b>${r.totales.por_revisar ? ` · <span class="ct-origen aviso">${r.totales.por_revisar} por revisar (no cuentan hasta confirmarlas)</span>` : ""}</p>
    ${r.facturas.length ? `<div class="fa-tabla"><table class="tabla ct-lista"><thead><tr><th>Fecha</th><th>Proveedor</th><th>Nº</th><th>Categoría</th><th class="num">Sin IVA</th><th class="num">IVA</th><th class="num">Total</th><th>Pago</th><th>Viene de</th></tr></thead><tbody>
      ${r.facturas.map((f) => { const [txt, cl] = PAGO[f.pago]; return `<tr class="editable" data-factura="${f.id}"><td>${f.fecha ? fechaCorta(f.fecha) : ""}</td><td>${esc(f.proveedor)}${f.estado !== "confirmada" ? ` <span class="ct-origen aviso">por revisar</span>` : ""}</td>
        <td>${esc(f.numero)}</td><td>${esc(f.categoria_nombre)}</td><td class="num">${euros(f.base)}</td><td class="num">${euros(f.iva)}</td><td class="num">${euros(f.total)}</td>
        <td><span class="ct-origen ${cl === "ok" ? "" : "aviso"}">${txt}</span></td><td>${esc(f.origen)}</td></tr>`; }).join("")}</tbody></table></div>`
      : `<p class="vacio">No hay facturas en este periodo. Sube documentos al Buzón o escanea una factura en Catálogo › Productos.</p>`}
    ${(r.nominas?.filas || []).length ? `<h4>Nóminas del personal · <b>${euros(r.nominas.total)}</b></h4>
      <p class="nota">Una fila por empleada y mes (sueldo bruto + Seguridad Social de la empresa). No entra en los totales de facturas de arriba. El importe se pone en Personal; el PDF viene del Buzón.</p>
      <div class="fa-tabla"><table class="tabla ct-lista"><thead><tr><th>Mes</th><th>Empleada</th><th>Concepto</th><th class="num">Bruto</th><th class="num">SS empresa</th><th class="num">Coste</th></tr></thead><tbody>
      ${r.nominas.filas.map((n) => `<tr><td>${esc(n.mes)}</td><td>${esc(n.nombre)}</td><td>Nómina${n.tiene_documento ? " 📄" : ""}</td>
        ${n.sin_importe ? `<td class="num" colspan="3"><span class="ct-origen aviso">sin importe: ponlo en Personal</span></td>` : `<td class="num">${euros(n.bruto)}</td><td class="num">${euros(n.ss_empresa)}</td><td class="num">${euros(n.coste)}</td>`}</tr>`).join("")}</tbody></table></div>` : ""}`;
  $$(".bf-vistas button", caja).forEach((b) => b.addEventListener("click", () => { ct.vista = b.dataset.vista; cargarGastosControl(); }));
  $(".ct-ant", caja).addEventListener("click", () => moverPeriodo(cab, -1));
  $(".ct-sig", caja).addEventListener("click", () => moverPeriodo(cab, 1));
  $$("[data-factura]", caja).forEach((tr) => tr.addEventListener("click", async () => {
    irA("catalogo");
    await abrirFacturas();
    abrirFactura(Number(tr.dataset.factura));
  }));
}

// --- Proveedores ↔ banco: cada proveedor con el nombre con que sale en el extracto ----------------------------------

async function cargarProveedoresControl() {
  const caja = $("#ct-p-proveedores");
  if (!caja.innerHTML) caja.innerHTML = `<p class="nota">Cargando…</p>`;
  let d, sin;
  try { [d, sin] = await Promise.all([api("/proveedores"), api("/proveedores/banco-sin-asignar")]); }
  catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const opciones = (sel) => `<option value="">— elige proveedor —</option>` + d.proveedores.map((p) => `<option value="${p.id}" ${p.id === sel ? "selected" : ""}>${esc(p.nombre)}</option>`).join("");
  caja.innerHTML = `
    <h3>Proveedores y su nombre en el banco</h3>
    <p class="nota">El banco no siempre llama a un proveedor como su factura («PAYPAL ALIPAY EUR» es AliExpress). Aquí unes cada proveedor con los nombres con que sale en el extracto: así los cargos se casan solos con sus facturas. También se aprende solo cuando unes un cargo a mano.</p>
    <h4>Cargos del banco sin proveedor (${sin.length})</h4>
    ${sin.length ? `<table class="tabla ct-lista"><thead><tr><th>Nombre en el banco</th><th class="num">Cargos</th><th class="num">Total</th><th>Es el proveedor…</th><th></th></tr></thead><tbody>
      ${sin.map((g) => `<tr data-clave="${esc(g.clave)}" data-nombre="${esc(g.contraparte)}"><td>${esc(g.contraparte)}</td><td class="num">${g.cargos}</td><td class="num">${euros(g.total)}</td>
        <td><select>${opciones(g.sugerido ? g.sugerido.id : null)}</select>${g.sugerido ? ` <span class="nota">sugerido por el nombre</span>` : ""}</td>
        <td><button type="button" class="secundario" data-unir>Unir</button> <button type="button" class="enlace" data-nuevo title="Crear un proveedor con este nombre">+ nuevo</button></td></tr>`).join("")}</tbody></table>`
      : `<p class="ct-bien-txt">✓ Todos los cargos del banco con nombre tienen ya proveedor o factura.</p>`}
    <h4>Proveedores (${d.proveedores.length})</h4>
    <p class="nota">Cada proveedor es de <strong>inventario</strong> (sus facturas suman al stock) o de <strong>gastos</strong> (luz, teléfono, gestoría…: solo gasto). «Estable» = compras recurrentes; «de paso» = una compra puntual. El gasto elegido manda sobre lo que opine la IA al leer sus facturas. Cámbialo aquí o al confirmar su factura.</p>
    ${d.proveedores.length ? `<table class="tabla ct-lista"><thead><tr><th>Proveedor</th><th>Tipo y gasto</th><th>Frecuencia</th><th>CIF</th><th>Nombres en el banco</th><th class="num">Facturas</th><th class="num">Cargos unidos</th></tr></thead><tbody>
      ${d.proveedores.map((p) => `<tr data-id="${p.id}"><td>${esc(p.nombre)}</td><td><select data-tipo class="ct-tipo"><option value="inventario" ${p.tipo === "inventario" ? "selected" : ""}>📦 Inventario</option><option value="gastos" ${p.tipo === "gastos" ? "selected" : ""}>💶 Gastos</option></select>
          <select data-cat class="ct-tipo" ${p.tipo === "inventario" ? "hidden" : ""}>${Object.entries(d.categorias).map(([k, n]) => `<option value="${k}" ${p.categoria === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></td>
        <td><select data-frec class="ct-tipo"><option value="estable" ${p.frecuencia !== "paso" ? "selected" : ""}>Estable (recurrente)</option><option value="paso" ${p.frecuencia === "paso" ? "selected" : ""}>De paso (puntual)</option></select></td>
        <td><input data-cif class="ct-cif" value="${esc(p.cif || "")}" maxlength="20" placeholder="CIF" size="10"></td><td>${p.alias.map((a) => `<span class="ct-alias">${esc(a)} <button type="button" class="enlace" data-quitar="${esc(a)}" aria-label="Quitar">✕</button></span>`).join(" ")}
        <input class="ct-nuevo-alias" placeholder="+ nombre del banco" maxlength="200"></td><td class="num">${p.facturas}</td><td class="num">${p.cargos}</td></tr>`).join("")}</tbody></table>`
      : `<p class="vacio">Aún no hay proveedores: se crean al confirmar la primera factura.</p>`}
    <p class="nota" id="ct-prov-msg" role="status"></p>`;
  const aviso = (x) => { $("#ct-prov-msg", caja).textContent = x; };
  caja.querySelectorAll("select[data-tipo], select[data-cat], select[data-frec], input[data-cif]").forEach((sel) => sel.addEventListener("change", async () => {
    const tr = sel.closest("tr"), tipo = tr.querySelector("[data-tipo]").value, cat = tr.querySelector("[data-cat]");
    cat.hidden = tipo === "inventario";
    const nombre = tr.children[0].textContent;
    try {
      await api(`/proveedores/${tr.dataset.id}`, { method: "PUT", body: JSON.stringify({ nombre, tipo, categoria: cat.value, frecuencia: tr.querySelector("[data-frec]").value, cif: tr.querySelector("[data-cif]").value }) });
      aviso(`Guardado: ${nombre}.`);
    } catch (x) { aviso(x.message || "No se pudo guardar"); }
  }));
  const unir = async (id, nombre) => {
    try { const r = await api(`/proveedores/${id}/alias`, { method: "POST", body: JSON.stringify({ contraparte: nombre }) }); await cargarProveedoresControl(); $("#ct-prov-msg").textContent = `Unido. ${r.emparejados} cargos casados con su factura.`; }
    catch (err) { aviso(err.message); }
  };
  $$("[data-unir]", caja).forEach((b) => b.addEventListener("click", () => {
    const tr = b.closest("tr"), id = tr.querySelector("select").value;
    if (!id) return aviso("Elige primero el proveedor.");
    unir(id, tr.dataset.nombre);
  }));
  $$("[data-nuevo]", caja).forEach((b) => b.addEventListener("click", async () => {
    const tr = b.closest("tr");
    const nombre = prompt("Nombre del proveedor nuevo:", tr.dataset.nombre.replace(/\s+\d+$/, ""));
    if (!nombre) return;
    try { const p = await api("/proveedores", { method: "POST", body: JSON.stringify({ nombre, tipo: "gastos", categoria: "otros" }) }); await unir(p.id, tr.dataset.nombre); }
    catch (err) { aviso(err.message); }
  }));
  $$(".ct-nuevo-alias", caja).forEach((i) => i.addEventListener("keydown", (e) => { if (e.key === "Enter" && i.value.trim()) unir(i.closest("tr").dataset.id, i.value.trim()); }));
  $$("[data-quitar]", caja).forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/proveedores/${b.closest("tr").dataset.id}/alias?${new URLSearchParams({ valor: b.dataset.quitar })}`, { method: "DELETE" }); cargarProveedoresControl(); }
    catch (err) { aviso(err.message); }
  }));
}
