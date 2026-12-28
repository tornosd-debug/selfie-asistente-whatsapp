// Escandallo (coste en producto): rellenar los servicios que no lo tienen y ver el escandallo de un producto.
// Todo lo que pone OlivIA es estimado y se enseña como tal (≈ y etiqueta «estimado»). Usa utilidades de app.js y modulos.js.
"use strict";

const ORIGEN_COSTE = { koibox: "de Koibox", propio: "puesto en OlivIA", factura: "media de las facturas", estimado: "estimado por OlivIA" };

async function vistaPreviaEscandallos() {
  const caja = $("#editor-servicio");
  caja.hidden = false;
  caja.innerHTML = `<p class="nota">Preparando la vista previa…</p>`;
  const cerrar = () => { caja.hidden = true; };
  try {
    const r = await api("/catalogo/escandallos/rellenar", { method: "POST" });
    const sinCoste = r.productos_con_coste_estimado.length;
    if (!r.servicios && !sinCoste) {
      caja.innerHTML = `<p class="nota">No hay nada que rellenar: los servicios con regla ya tienen escandallo (${r.ya_tenian}) y todos los productos tienen coste.</p>
        <button type="button" class="secundario" id="cerrar-escandallos">Cerrar</button>`;
      $("#cerrar-escandallos").addEventListener("click", cerrar);
      return;
    }
    caja.innerHTML = `<h3>Rellenar escandallos</h3>
      <p class="nota">Se pondrá escandallo a <b>${r.servicios}</b> servicios que no lo tienen${r.productos_nuevos ? ` (se crean ${r.productos_nuevos} consumibles internos de cabina)` : ""}
        y un coste estimado a <b>${sinCoste}</b> productos de venta sin ningún coste. <b>Todo queda marcado como estimado</b> para que lo revises; nunca se toca un escandallo ni un coste que ya existan.</p>
      <details><summary>Servicios (${r.servicios})</summary><ul class="lista-textos-web">${r.cambios.map((c) =>
        `<li><b>${esc(c.nombre)}</b> (${euros(c.precio)}): coste ≈ ${euros(c.coste)}${c.margen_pct == null ? "" : ` · margen ${numero(c.margen_pct, 1)} %`}
          <small class="nota">· ${c.lineas.map((l) => `${esc(l.producto.replace("Consumible · ", ""))} ×${numero(l.cantidad, 3)}`).join(", ")}</small></li>`).join("")}</ul></details>
      ${sinCoste ? `<details><summary>Productos sin coste (${sinCoste})</summary><ul class="lista-textos-web">${r.productos_con_coste_estimado.map((p) =>
        `<li>${esc(p.nombre)}: precio ${euros(p.precio)} → coste ≈ ${euros(p.coste_estimado)}</li>`).join("")}</ul></details>` : ""}
      ${r.sin_regla.length ? `<p class="nota">Sin regla (se quedan como están): ${r.sin_regla.map((x) => esc(x.nombre)).join(", ")}.</p>` : ""}
      <div><button type="button" id="aplicar-escandallos">Aplicar</button> <button type="button" class="secundario" id="cerrar-escandallos">Cancelar</button></div>
      <p class="error" role="alert"></p>`;
    $("#cerrar-escandallos").addEventListener("click", cerrar);
    $("#aplicar-escandallos").addEventListener("click", async (ev) => {
      ev.target.disabled = true;
      try {
        const a = await api("/catalogo/escandallos/rellenar?aplicar=true", { method: "POST" });
        caja.innerHTML = `<p class="nota">Hecho: escandallo en ${a.servicios} servicios y coste estimado en ${a.productos_con_coste_estimado.length} productos. Búscalos marcados con «≈».</p>
          <button type="button" class="secundario" id="cerrar-escandallos">Cerrar</button>`;
        $("#cerrar-escandallos").addEventListener("click", cerrar);
        await cargarCatalogo();
      } catch (err) {
        ev.target.disabled = false;
        $(".error", caja).textContent = err.message || "No se pudo aplicar";
      }
    });
  } catch (err) {
    caja.innerHTML = `<p class="error" role="alert">${esc(err.message || "No se pudo preparar la vista previa")}</p>`;
  }
}

async function abrirEscandalloProducto(id) {
  const fila = $(`#escandallo-${id}`);
  if (!fila.hidden) { fila.hidden = true; return; }
  fila.hidden = false;
  const celda = fila.firstElementChild;
  celda.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const e = await api(`/productos/${id}/escandallo`);
    const eur = (v) => (v == null ? "—" : euros(v));
    celda.innerHTML = `
      <p><b>Coste por ${e.unidades_por_envase ? "envase" : "unidad"}:</b> ${e.coste == null ? "sin dato" : `${e.estimado ? "≈ " : ""}${euros(e.coste)}`}
        ${e.origen ? `<small class="nota">· ${esc(ORIGEN_COSTE[e.origen] || e.origen)}</small>` : ""}
        ${e.estimado ? `<span class="etiqueta-estimado">estimado, sin comprobar</span>` : ""}
        ${e.coste_unidad != null ? `<small class="nota">· ${euros(e.coste_unidad)} por unidad suelta (${e.unidades_por_envase} por envase)</small>` : ""}</p>
      <p>Precio de venta ${euros(e.precio)} (${numero(e.iva, 0)} % IVA) → sin IVA <b>${euros(e.precio_sin_iva)}</b>
        ${e.beneficio == null ? "" : ` · beneficio <b>${euros(e.beneficio)}</b> · margen <b>${numero(e.margen_pct, 1)} %</b>`}
        ${e.valor_stock != null ? ` · stock valorado en ${euros(e.valor_stock)}` : ""}</p>
      <p class="nota">Ficha: ${eur(e.coste_ficha)} · media de facturas: ${eur(e.coste_facturas)}${e.ultima_factura ? ` · última factura (${esc(e.ultima_factura.proveedor || "proveedor")}${e.ultima_factura.fecha ? `, ${new Date(e.ultima_factura.fecha).toLocaleDateString("es-ES")}` : ""}): ${euros(e.ultima_factura.coste)}` : ""}</p>
      ${e.aviso ? `<p class="error">${esc(e.aviso)}</p>` : ""}
      ${e.servicios.length ? `<table class="tabla tabla-escandallo"><thead><tr><th>Lo gastan estos servicios</th><th>Cantidad</th><th>Coste</th><th>% del precio</th></tr></thead><tbody>${e.servicios.map((x) =>
        `<tr><td>${esc(x.nombre)} ${x.estimado ? `<span class="etiqueta-estimado">estimado</span>` : ""}</td><td>${numero(x.cantidad, 3)}</td><td>${euros(x.coste)}</td><td>${x.pct_precio == null ? "" : `${numero(x.pct_precio, 1)} %`}</td></tr>`).join("")}</tbody></table>`
        : `<p class="nota">Ningún servicio lo gasta todavía.</p>`}
      ${puedeCatalogo() && e.origen !== "koibox" && e.origen !== "propio" ? `
        <form class="form-stock form-coste-estimado"><label>Corregir la estimación (€ por ${e.unidades_por_envase ? "envase" : "unidad"})
          <input name="coste" type="number" step="0.01" min="0" value="${e.coste_estimado ?? ""}"></label>
          <button type="submit" class="secundario">Guardar estimación</button> <span class="error" role="alert"></span></form>
        <p class="nota">Para poner el coste real, sube la factura del proveedor o edítalo en la ficha del producto.</p>` : ""}`;
    $(".form-coste-estimado", celda)?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const v = new FormData(ev.target).get("coste");
      try {
        await api(`/productos/${id}`, { method: "PATCH", body: JSON.stringify({ coste_estimado: v === "" ? null : Number(v) }) });
        await cargarCatalogo();
        fila.hidden = true;
        abrirEscandalloProducto(id);
      } catch (err) { $(".error", ev.target).textContent = err.message; }
    });
  } catch (err) {
    celda.innerHTML = `<p class="error" role="alert">${esc(err.message || "No se pudo cargar")}</p>`;
  }
}
