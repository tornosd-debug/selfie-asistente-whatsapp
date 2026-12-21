// Catálogo › Productos › «Escanear factura» (solo administración): foto o PDF del proveedor → la IA lee las líneas →
// se revisan al lado del original → al confirmar entran en el stock, actualizan el coste y proponen el nuevo precio de venta.
// Control interno, no contabilidad oficial. Usa las utilidades de app.js y modulos.js ($, $$, esc, euros, numero, api, API).
"use strict";

const fa = { f: null, lista: [], productos: [], metodo: localStorage.getItem("olivia-coste-metodo") || "medio", urlOriginal: null };

(function montarFacturas() {
  const nuevo = $("#nuevo-producto");
  if (!nuevo) return;
  nuevo.insertAdjacentHTML("afterend", `<button id="escanear-factura" class="secundario" hidden>Escanear factura</button>`);
  $("#catalogo-resumen").insertAdjacentHTML("beforebegin", `<section id="facturas" class="tarjeta facturas" hidden></section>`);
  const boton = $("#escanear-factura");
  const sincronizar = () => { boton.hidden = nuevo.hidden; if (nuevo.hidden) cerrarFacturas(); };
  new MutationObserver(sincronizar).observe(nuevo, { attributes: true, attributeFilter: ["hidden"] });
  sincronizar();
  boton.addEventListener("click", abrirFacturas);
})();

function cerrarFacturas() {
  const p = $("#facturas");
  if (!p || p.hidden) return;
  p.hidden = true;
  $("#catalogo-resumen").hidden = false;
  $("#catalogo").hidden = false;
  liberarOriginal();
}
function liberarOriginal() { if (fa.urlOriginal) { URL.revokeObjectURL(fa.urlOriginal); fa.urlOriginal = null; } }

async function abrirFacturas() {
  $("#facturas").hidden = false;
  $("#catalogo-resumen").hidden = true;
  $("#catalogo").hidden = true;
  await pintarListaFacturas();
}

async function pintarListaFacturas() {
  const caja = $("#facturas");
  fa.f = null;
  liberarOriginal();
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try { fa.lista = await api("/facturas-proveedor"); } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  caja.innerHTML = `
    <div class="fa-cabecera"><h3>Facturas de proveedores</h3><span><button class="secundario" id="fa-provs">Proveedores</button> <button class="secundario" id="fa-banco">Conciliar con el banco</button> <button class="secundario" id="fa-cerrar">Volver a productos</button></span></div>
    <p class="nota">Sube la foto (o varias fotos de la misma factura) o el PDF. Claude lee las líneas y tú las revisas: nada entra en el inventario hasta que pulses «Confirmar».</p>
    <form id="fa-subir" class="fa-subir">
      <input type="file" name="archivos" accept="image/*,application/pdf" multiple required>
      <button type="submit">Leer factura</button>
      <span class="nota" id="fa-estado" role="status"></span>
    </form>
    ${fa.lista.length ? `<table class="tabla"><thead><tr><th>Fecha</th><th>Proveedor</th><th>Número</th><th>Total</th><th>Estado</th></tr></thead><tbody>
      ${fa.lista.map((x) => `<tr class="editable" data-factura="${x.id}"><td>${fechaCorta(x.fecha)}</td><td>${esc(x.proveedor)}</td><td>${esc(x.numero)}</td>
        <td>${x.total == null ? "" : euros(x.total)}</td><td>${x.estado === "confirmada" ? "Confirmada" : `<b>Por revisar</b>`}</td></tr>`).join("")}</tbody></table>`
      : `<p class="vacio">Aún no hay facturas escaneadas.</p>`}`;
  $("#fa-cerrar").addEventListener("click", cerrarFacturas);
  $("#fa-banco").addEventListener("click", () => abrirBanco());
  $("#fa-provs").addEventListener("click", pintarProveedores);
  $("#fa-subir").addEventListener("submit", subirFactura);
  $$("[data-factura]", caja).forEach((tr) => tr.addEventListener("click", () => abrirFactura(Number(tr.dataset.factura))));
}

// Las fotos del móvil pesan mucho: se reducen a 2200 px y JPEG antes de subirlas (la IA lee igual y el límite es 5 MB)
async function reducirFoto(archivo) {
  if (!archivo.type.startsWith("image/")) return archivo;
  try {
    const img = await createImageBitmap(archivo);
    const k = Math.min(1, 2200 / Math.max(img.width, img.height));
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.round(img.width * k); lienzo.height = Math.round(img.height * k);
    lienzo.getContext("2d").drawImage(img, 0, 0, lienzo.width, lienzo.height);
    const blob = await new Promise((ok) => lienzo.toBlob(ok, "image/jpeg", 0.85));
    return blob ? new File([blob], archivo.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : archivo;
  } catch { return archivo; }
}

async function subirFactura(e) {
  e.preventDefault();
  const estadoEl = $("#fa-estado");
  const boton = e.target.querySelector("button");
  boton.disabled = true;
  estadoEl.textContent = "Leyendo la factura… tarda unos segundos.";
  try {
    const datos = new FormData();
    for (const a of e.target.archivos.files) datos.append("archivos", await reducirFoto(a));
    const pase = localStorage.getItem("pase");
    const r = await fetch(`${API}/facturas-proveedor/leer`, { method: "POST", body: datos, headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "No se pudo leer la factura");
    fa.f = j;
    await cargarProductosFactura();
    pintarRevision();
  } catch (err) {
    estadoEl.textContent = "";
    estadoEl.insertAdjacentHTML("afterend", `<p class="error" role="alert">${esc(err.message)}</p>`);
    boton.disabled = false;
  }
}

async function cargarProductosFactura() {
  fa.productos = await api("/productos");
}

async function abrirFactura(id) {
  try {
    fa.f = await api(`/facturas-proveedor/${id}?metodo=${fa.metodo}`);
    await cargarProductosFactura();
    pintarRevision();
  } catch (err) { alert(err.message); }
}

function textoDestino(l) {
  if (l.accion === "crear") return "Crear producto nuevo";
  if (l.accion === "ignorar") return "No dar entrada";
  const p = fa.productos.find((x) => x.id === l.producto_id);
  return p ? `${p.nombre}${p.referencia ? ` · ${p.referencia}` : ""}` : "";
}

function opcionesProducto(l) {
  const sel = l.accion === "crear" ? "crear" : l.accion === "ignorar" ? "ignorar" : `p:${l.producto_id}`;
  const prod = fa.productos.map((p) => `<option value="p:${p.id}" ${sel === `p:${p.id}` ? "selected" : ""}>${esc(p.nombre)}${p.referencia ? ` · ${esc(p.referencia)}` : ""}${p.de_koibox ? " (Koibox)" : ""}</option>`).join("");
  return `<option value="crear" ${sel === "crear" ? "selected" : ""}>➕ Crear producto nuevo</option>
    <option value="ignorar" ${sel === "ignorar" ? "selected" : ""}>— No dar entrada (portes, descuentos…)</option>
    <optgroup label="Producto del inventario">${prod}</optgroup>`;
}

function filaLinea(l, i, solo) {
  const dis = solo ? "disabled" : "";
  const prop = l.propuesta_precio;
  const valorPrecio = l.precio_venta ?? prop;
  const marcado = l.precio_venta != null ? l.aplicar_precio : prop != null;
  return `<tr class="${l.dudosa ? "fa-dudosa" : ""}" data-i="${i}">
    <td><input name="descripcion" value="${esc(l.descripcion)}" title="${esc(l.descripcion)}" ${dis}><br><input name="referencia" class="fa-ref" placeholder="referencia" value="${esc(l.referencia)}" ${dis}>
      ${l.dudosa ? `<small class="fa-aviso">Revisa esta línea</small>` : ""}</td>
    <td><input name="unidades" type="number" min="0" step="1" value="${l.unidades ?? ""}" ${dis}></td>
    <td><input name="coste_unitario" type="number" min="0" step="0.0001" value="${l.coste_unitario ?? ""}" ${dis}><small class="nota"> sin IVA</small></td>
    <td><select name="destino" title="${esc(textoDestino(l))}" ${dis}>${opcionesProducto(l)}</select>
      ${l.producto ? `<small class="nota">Coste ${l.producto.precio_coste == null ? "—" : euros(l.producto.precio_coste)} → <b>${l.coste_resultante == null ? "—" : euros(l.coste_resultante)}</b>${l.subida_coste_pct ? ` (${l.subida_coste_pct > 0 ? "+" : ""}${numero(l.subida_coste_pct, 1)} %)` : ""} · stock ${l.producto.existencias ?? 0}</small>` : ""}</td>
    <td class="fa-precio">${l.producto && l.accion === "stock" ? `${euros(l.producto.precio)} →
      <input name="precio_venta" type="number" min="0" step="0.01" value="${valorPrecio ?? ""}" ${dis} data-propuesta="${prop ?? ""}">
      <label class="casilla nota"><input type="checkbox" name="aplicar_precio" ${marcado ? "checked" : ""} ${dis}> aplicar</label>
      ${prop != null ? `<small class="nota">Propuesta: mismo % de subida (${euros(prop)})</small>` : ""}` : l.accion === "crear" ? `<input name="precio_venta" type="number" min="0" step="0.01" value="${l.precio_venta ?? ""}" placeholder="precio de venta" ${dis}>
      <label class="casilla nota"><input type="checkbox" name="aplicar_precio" ${l.aplicar_precio ? "checked" : ""} ${dis}> aplicar</label>` : ""}</td>
    <td>${l.importe == null ? "" : euros(l.importe)}<input type="hidden" name="importe" value="${l.importe ?? ""}"><input type="hidden" name="iva" value="${l.iva ?? ""}"></td>
    <td>${solo ? "" : `<button type="button" class="enlace" data-quitar="${i}" title="Quitar línea">✕</button>`}</td>
  </tr>`;
}

function pintarRevision() {
  const f = fa.f;
  const solo = f.estado === "confirmada";
  const caja = $("#facturas");
  const dis = solo ? "disabled" : "";
  caja.innerHTML = `
    <div class="fa-cabecera"><h3>${solo ? "Factura confirmada" : "Revisar factura"}</h3><button class="secundario" id="fa-volver">← Facturas</button></div>
    ${[...(f.avisos || []), ...(f.avisos_ia || [])].map((a) => `<p class="fa-aviso" role="alert">⚠ ${esc(a)}</p>`).join("")}
    <div class="fa-columnas">
      <div class="fa-original" id="fa-original"><p class="nota">Cargando original…</p></div>
      <form id="fa-form" class="fa-form">
        <div class="fa-datos">
          <label>Proveedor <input name="proveedor" value="${esc(f.proveedor)}" maxlength="160" ${dis}></label>
          <label>Nº de factura <input name="numero" value="${esc(f.numero)}" maxlength="80" ${dis}></label>
          <label>CIF <input name="cif" value="${esc(f.cif || "")}" maxlength="20" ${dis}></label>
          <label>Fecha <input name="fecha" type="date" value="${f.fecha || ""}" ${dis}></label>
          <label>Base <input name="base" type="number" step="0.01" value="${f.base ?? ""}" ${dis}></label>
          <label>IVA <input name="iva_importe" type="number" step="0.01" value="${f.iva_importe ?? ""}" ${dis}></label>
          <label>Total <input name="total" type="number" step="0.01" value="${f.total ?? ""}" ${dis}></label>
          <label>Tipo de proveedor <select name="categoria" ${dis}>${Object.entries(f.categorias || {}).map(([k, n]) => `<option value="${k}" ${f.categoria === k ? "selected" : ""}>${k === "producto" ? "📦 Inventario (suma al stock)" : "💶 Gastos · " + esc(n)}</option>`).join("")}</select></label>
        </div>
        <p class="nota"><strong>${f.proveedor_tipo ? `Proveedor de ${f.proveedor_tipo === "inventario" ? "inventario (suma al stock)" : "gastos (solo gasto)"}.` : "Proveedor nuevo: elige si es de inventario o de gastos."}</strong> Lo que elijas aquí queda recordado para sus próximas facturas (lista en «Proveedores»).</p>
        ${f.categoria === "producto" ? "" : `<p class="nota">Esta factura es un gasto de «${esc(f.categoria_nombre)}»: no mueve el inventario. Al confirmarla se suma a ese gasto del mes en Caja (sustituye a la cifra mensual de esa categoría).</p>`}
        ${solo || f.categoria !== "producto" ? "" : `<label class="fa-metodo">Coste del producto:
          <select name="metodo"><option value="medio" ${fa.metodo === "medio" ? "selected" : ""}>Medio ponderado con el stock que queda</option>
          <option value="ultima" ${fa.metodo === "ultima" ? "selected" : ""}>El de esta factura (última compra)</option></select></label>`}
        <div class="fa-tabla" ${f.categoria === "producto" ? "" : "hidden"}><table class="tabla">
          <thead><tr><th>Línea</th><th>Uds.</th><th>Coste ud.</th><th>Producto</th><th>Precio de venta</th><th>Neto</th><th></th></tr></thead>
          <tbody>${f.lineas.map((l, i) => filaLinea(l, i, solo)).join("")}</tbody></table></div>
        ${solo ? `<p class="nota" id="fa-efectivo">${f.pago_efectivo ? `Pagada en efectivo ${f.pago_efectivo === "sobre" ? "desde un sobre de la caja 2" : "de la caja del día (no se ve en Caja; el arqueo la descuenta)"}. <button type="button" class="enlace" id="fa-efectivo-b">Deshacer</button>` : `<button type="button" class="secundario" id="fa-efectivo-b">Marcar como pagada en efectivo (sale de un sobre de la caja 2)</button>`}</p>` : ""}
        ${solo ? "" : `<label class="casilla"><input type="checkbox" name="efectivo"> Pagada en efectivo (sale de un sobre de la caja 2; el gasto no se cuenta dos veces)</label>
        ${f.categoria === "producto" ? `<p class="nota">Si el coste sube, se propone subir el precio de venta el mismo %, para mantener el margen. Cámbialo o desmarca «aplicar» si no quieres tocarlo.</p>` : ""}
        <div class="fa-botones"><button type="button" id="fa-guardar" class="secundario">Guardar borrador</button>
          <button type="submit" id="fa-confirmar">${f.categoria === "producto" ? "Confirmar y dar entrada al stock" : "Confirmar gasto"}</button>
          <button type="button" id="fa-borrar" class="enlace">Descartar</button></div>`}
        <p class="error" id="fa-error" role="alert"></p>
      </form>
    </div>`;
  $("#fa-volver").addEventListener("click", pintarListaFacturas);
  mostrarOriginal(f);
  const bEf = $("#fa-efectivo-b");
  if (bEf) bEf.addEventListener("click", async () => {
    try {
      const r = await api(`/facturas-proveedor/${f.id}/pago-efectivo`, { method: f.pago_efectivo ? "DELETE" : "POST" });
      fa.f = r.factura;
      pintarRevision();
      if (r.salio_de === "caja1") $("#fa-error").textContent = "No había ningún sobre con saldo: salió de la caja del día (el arqueo la descuenta, no se ve en Caja).";
    } catch (x) { $("#fa-error").textContent = x.message; }
  });
  if (solo) return;
  $$("[data-quitar]", caja).forEach((b) => b.addEventListener("click", async () => {
    fa.f.lineas.splice(Number(b.dataset.quitar), 1);
    await guardarFactura(false, true);
  }));
  $$("[name=precio_venta], [name=aplicar_precio]", caja).forEach((i) => i.addEventListener("change", () => { i.closest("tr").dataset.tocado = "1"; }));
  $$("[name=descripcion]", caja).forEach((i) => i.addEventListener("input", () => { i.title = i.value; }));
  $$("[name=destino]", caja).forEach((s) => s.addEventListener("change", async () => { await guardarFactura(false, true); }));
  $("#fa-form [name=categoria]").addEventListener("change", async () => { await guardarFactura(false, true); });
  const selMetodo = $("#fa-form [name=metodo]");
  if (selMetodo) selMetodo.addEventListener("change", async (e) => {
    fa.metodo = e.target.value;
    localStorage.setItem("olivia-coste-metodo", fa.metodo);
    await guardarFactura(false, true);
  });
  $("#fa-guardar").addEventListener("click", () => guardarFactura(false, false));
  $("#fa-form").addEventListener("submit", confirmarFactura);
  $("#fa-borrar").addEventListener("click", async () => {
    if (!confirm("¿Descartar este borrador? No se ha tocado el inventario.")) return;
    try { await api(`/facturas-proveedor/${f.id}`, { method: "DELETE" }); pintarListaFacturas(); } catch (err) { $("#fa-error").textContent = err.message; }
  });
}

async function mostrarOriginal(f) {
  const caja = $("#fa-original");
  if (!f.archivos?.length) { caja.innerHTML = ""; return; }
  try {
    const pase = localStorage.getItem("pase");
    const piezas = [];
    for (const a of f.archivos) {
      const r = await fetch(`${API}/facturas-proveedor/${f.id}/archivos/${a.id}`, { headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
      if (!r.ok) throw new Error("No se pudo cargar el original");
      const url = URL.createObjectURL(await r.blob());
      (fa.urls ||= []).push(url);
      piezas.push(a.tipo_mime === "application/pdf" ? `<iframe src="${url}" title="${esc(a.nombre)}"></iframe>` : `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="${esc(a.nombre)}"></a>`);
    }
    if (!$("#fa-original")) return;
    caja.innerHTML = piezas.join("");
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

// Lee el formulario. `todo` = confirmar: lo que se ve (precio propuesto marcado) es lo que se aplica.
function leerFormulario(todo) {
  const form = $("#fa-form");
  const num = (v) => (v === "" || v == null ? null : Number(v));
  const lineas = $$("tbody tr", form).map((tr) => {
    const g = (n) => tr.querySelector(`[name=${n}]`);
    const destino = g("destino").value;
    const precio = g("precio_venta");
    const aplicar = g("aplicar_precio");
    const tocado = todo || tr.dataset.tocado === "1";
    return {
      descripcion: g("descripcion").value, referencia: g("referencia").value, unidades: num(g("unidades").value) ?? 0,
      coste_unitario: num(g("coste_unitario").value), iva: num(g("iva").value), importe: num(g("importe").value),
      accion: destino.startsWith("p:") ? "stock" : destino, producto_id: destino.startsWith("p:") ? Number(destino.slice(2)) : null,
      precio_venta: precio && tocado ? num(precio.value) : null, aplicar_precio: !!(aplicar && tocado && aplicar.checked),
    };
  });
  const v = (n) => form.elements[n].value;
  return { proveedor: v("proveedor"), numero: v("numero"), cif: v("cif"), fecha: v("fecha") || null, base: num(v("base")), iva_importe: num(v("iva_importe")),
    total: num(v("total")), nota: fa.f.nota || "", categoria: v("categoria"), lineas };
}

async function guardarFactura(todo, repintar) {
  const err = $("#fa-error");
  err.textContent = "";
  try {
    fa.f = await api(`/facturas-proveedor/${fa.f.id}?metodo=${fa.metodo}`, { method: "PUT", body: JSON.stringify(leerFormulario(todo)) });
    if (repintar) pintarRevision();
    else err.textContent = "Borrador guardado.";
  } catch (e) { err.textContent = e.message; }
}

async function confirmarFactura(e) {
  e.preventDefault();
  const err = $("#fa-error");
  await guardarFactura(true, false);
  if (err.textContent && err.textContent !== "Borrador guardado.") return;
  err.textContent = "";
  const lanzar = async (forzar) => api(`/facturas-proveedor/${fa.f.id}/confirmar`, { method: "POST", body: JSON.stringify({ metodo: fa.metodo, forzar, efectivo: !!$("#fa-form [name=efectivo]")?.checked }) });
  try {
    let r;
    try { r = await lanzar(false); } catch (x) {
      if (x.status === 409 && x.datos?.duplicada_de && confirm(`${x.datos.mensaje}\n\n¿Confirmarla igualmente?`)) r = await lanzar(true); else throw x;
    }
    const s = r.resumen;
    fa.f = r.factura;
    const hecho = fa.f.categoria !== "producto" ? `Hecho: gasto de «${fa.f.categoria_nombre}» confirmado; ya suma en Caja.` : `Hecho: ${s.entradas} entradas de stock, ${s.creados} productos nuevos, ${s.costes_cambiados} costes y ${s.precios_cambiados} precios de venta actualizados.${s.sin_efecto_koibox ? ` ${s.sin_efecto_koibox} líneas de productos de Koibox no tocan su stock ni su coste (manda Koibox).` : ""}`;
    // Pasa solo a la siguiente factura por revisar (la anterior en la lista; si no hay, la más reciente)
    let sig = null;
    try {
      const pend = await api("/facturas-proveedor?estado=borrador");
      sig = pend.find((x) => x.id < fa.f.id) || pend[0] || null;
    } catch { /* si falla, se queda en la confirmada */ }
    if (sig) {
      await abrirFactura(sig.id);
      $("#fa-error").className = "nota";
      $("#fa-error").textContent = `${hecho} Siguiente factura por revisar.`;
      return;
    }
    pintarRevision();
    $("#fa-error").className = "nota";
    $("#fa-error").textContent = `${hecho} No quedan más facturas por revisar.`;
  } catch (x) { err.textContent = x.message; }
}

async function pintarProveedores() {
  const caja = $("#facturas");
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  let d;
  try { d = await api("/proveedores"); } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const cats = Object.entries(d.categorias).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("");
  caja.innerHTML = `
    <div class="fa-cabecera"><h3>Proveedores</h3><button class="secundario" id="pv-volver">← Facturas</button></div>
    <p class="nota"><b>Inventario</b>: sus facturas suman al stock y al gasto. <b>Gastos</b>: solo suman al gasto de la categoría elegida. Se aprenden solos al confirmar facturas; aquí los corriges.</p>
    <form id="pv-nuevo" class="fa-subir"><input name="nombre" placeholder="Nombre del proveedor" required maxlength="160">
      <select name="tipo"><option value="inventario">Inventario</option><option value="gastos">Gastos</option></select>
      <select name="categoria">${cats}</select><button type="submit">Añadir</button></form>
    ${d.proveedores.length ? `<table class="tabla"><thead><tr><th>Proveedor</th><th>Tipo</th><th>Gasto de</th><th>Facturas</th><th></th></tr></thead><tbody>
      ${d.proveedores.map((p) => `<tr data-id="${p.id}" data-nombre="${esc(p.nombre)}"><td>${esc(p.nombre)}</td>
        <td><select name="tipo"><option value="inventario" ${p.tipo === "inventario" ? "selected" : ""}>Inventario</option><option value="gastos" ${p.tipo === "gastos" ? "selected" : ""}>Gastos</option></select></td>
        <td><select name="categoria" ${p.tipo === "inventario" ? "disabled" : ""}>${Object.entries(d.categorias).map(([k, n]) => `<option value="${k}" ${p.categoria === k ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></td>
        <td>${p.facturas}</td><td><button type="button" class="enlace" data-borrar>Quitar</button></td></tr>`).join("")}</tbody></table>`
      : `<p class="vacio">Aún no hay proveedores: se crean al confirmar la primera factura.</p>`}
    <p class="error" id="pv-error" role="alert"></p>`;
  $("#pv-volver").addEventListener("click", pintarListaFacturas);
  const err = (x) => { $("#pv-error").textContent = x.message; };
  $("#pv-nuevo").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try { await api("/proveedores", { method: "POST", body: JSON.stringify({ nombre: f.nombre.value, tipo: f.tipo.value, categoria: f.categoria.value }) }); pintarProveedores(); } catch (x) { err(x); }
  });
  $$("#facturas tr[data-id]").forEach((tr) => {
    const guardar = async () => {
      try {
        await api(`/proveedores/${tr.dataset.id}`, { method: "PUT", body: JSON.stringify({ nombre: tr.dataset.nombre, tipo: tr.querySelector("[name=tipo]").value, categoria: tr.querySelector("[name=categoria]").value }) });
        pintarProveedores();
      } catch (x) { err(x); }
    };
    tr.querySelectorAll("select").forEach((s) => s.addEventListener("change", guardar));
    tr.querySelector("[data-borrar]").addEventListener("click", async () => {
      if (!confirm("¿Quitar este proveedor de la lista? Sus facturas no se tocan; se volverá a aprender en la próxima.")) return;
      try { await api(`/proveedores/${tr.dataset.id}`, { method: "DELETE" }); pintarProveedores(); } catch (x) { err(x); }
    });
  });
}
