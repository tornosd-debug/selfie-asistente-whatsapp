// Editor de servicios: fases de trabajo y de espera (la profesional queda libre en la espera), texto de la web y
// escandallo (productos que gasta el servicio, con su coste y margen). Se abre desde Catálogo › Servicios.
// Usa utilidades de app.js y modulos.js (api, esc, euros, $, $$, duracion, numero, esAdmin, mod).
"use strict";

const edServ = { ficha: null, productos: [], profesionales: [], recursos: [], familias: [] };

async function abrirEditorServicio(id) {
  const caja = $("#editor-servicio");
  caja.hidden = false;
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const [productos, profesionales, recursos, familias, ficha] = await Promise.all([
      api("/productos"), api("/profesionales"), api("/recursos"), api("/categorias"),
      id ? api(`/catalogo/servicios/${id}`) : Promise.resolve(null)]);
    Object.assign(edServ, {
      productos, profesionales: profesionales.filter((p) => p.activa), recursos: recursos.filter((r) => r.activo !== false), familias,
      ficha: ficha || { id: null, nombre: "", categoria_id: null, precio: 0, online: false, descuento_online: 0, activo: true, de_koibox: false,
        texto_web: "", profesional_ids: [], recurso_ids: [], escandallo: [],
        fases: [{ tipo: "trabajo", nombre: "", duracion_min: 30 }] },
    });
  } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message || err)}</p>`; return; }
  pintarEditorServicio();
  caja.scrollIntoView({ behavior: "smooth", block: "start" });
}

function pintarEditorServicio() {
  const f = edServ.ficha, caja = $("#editor-servicio"), admin = esAdmin();
  const lock = admin ? "" : "disabled";
  caja.innerHTML = `
    <form class="tarjeta form-servicio">
      <h3>${f.id ? esc(f.nombre) : "Nuevo servicio"}</h3>
      ${f.de_koibox ? `<p class="nota">Se importó de Koibox. Lo que cambies aquí manda en OlivIA: la copia de Koibox ya no lo pisa${f.gestion_local ? "" : " (desde que guardes)"}.</p>` : ""}
      <label>Nombre <input name="nombre" required maxlength="200" value="${esc(f.nombre)}" ${lock}></label>
      <label>Familia <select name="categoria_id" ${lock}><option value="">Sin familia</option>
        ${edServ.familias.map((c) => `<option value="${c.id}" ${c.id === f.categoria_id ? "selected" : ""}>${esc(c.nombre)}</option>`).join("")}</select></label>
      <label>Precio (€) <input name="precio" type="number" step="0.01" min="0" value="${f.precio}" ${lock}></label>
      <label class="casilla"><input type="checkbox" name="online" ${f.online ? "checked" : ""} ${lock}> Se puede reservar en la web</label>
      <fieldset><legend>Fases</legend>
        <p class="nota">Durante una <b>espera</b> la clienta espera y la profesional queda libre para atender a otra. La espera va entre dos fases de trabajo.</p>
        <div id="fases-servicio"></div>
        ${admin ? `<button type="button" class="secundario" data-nueva-fase="trabajo">+ Trabajo</button>
        <button type="button" class="secundario" data-nueva-fase="espera">+ Espera</button>` : ""}
        <p class="nota" id="resumen-fases"></p>
      </fieldset>
      <fieldset><legend>Quién lo hace y con qué</legend>
        <div class="casillas">${edServ.profesionales.map((p) => `<label class="casilla"><input type="checkbox" data-prof="${p.id}" ${f.profesional_ids.includes(p.id) ? "checked" : ""} ${lock}> ${esc(p.nombre)}</label>`).join("")}</div>
        <div class="casillas">${edServ.recursos.map((r) => `<label class="casilla"><input type="checkbox" data-rec="${r.id}" ${f.recurso_ids.includes(r.id) ? "checked" : ""} ${lock}> ${esc(r.nombre)}</label>`).join("")}</div>
      </fieldset>
      <label>Texto para la web (lo que verá la clienta al elegir el servicio)
        <textarea name="texto_web" rows="5" maxlength="10000" ${admin ? "" : "disabled"}>${esc(f.texto_web)}</textarea></label>
      <fieldset><legend>Escandallo (productos que gasta)</legend>
        <div id="escandallo-servicio"></div>
        ${admin ? `<button type="button" class="secundario" id="nueva-linea-escandallo">+ Producto</button>` : ""}
        <p id="resumen-escandallo"></p>
      </fieldset>
      <div>${admin ? `<button type="submit">Guardar</button> ` : ""}<button type="button" class="secundario" id="cerrar-editor">Cerrar</button></div>
      <p class="error" role="alert"></p>
    </form>`;
  pintarFases(); pintarEscandallo();
  $("#cerrar-editor", caja).addEventListener("click", () => { caja.hidden = true; caja.innerHTML = ""; });
  $$("[data-nueva-fase]", caja).forEach((b) => b.addEventListener("click", () => {
    edServ.ficha.fases.push({ tipo: b.dataset.nuevaFase, nombre: "", duracion_min: b.dataset.nuevaFase === "espera" ? 30 : 15 });
    pintarFases();
  }));
  const nueva = $("#nueva-linea-escandallo", caja);
  if (nueva) nueva.addEventListener("click", () => {
    const libre = edServ.productos.find((p) => !edServ.ficha.escandallo.some((e) => e.producto_id === p.id));
    if (!libre) return;
    edServ.ficha.escandallo.push({ producto_id: libre.id, cantidad: 1, estimado: false });
    pintarEscandallo();
  });
  $("form", caja).addEventListener("submit", guardarServicio);
}

function pintarFases() {
  const f = edServ.ficha, koibox = !esAdmin();
  $("#fases-servicio").innerHTML = f.fases.map((x, i) => `
    <div class="fase fase-${x.tipo}">
      <span>${x.tipo === "espera" ? "Espera" : "Trabajo"}</span>
      <input data-i="${i}" data-campo="nombre" placeholder="${x.tipo === "espera" ? "Espera" : "Qué se hace"}" value="${esc(x.nombre)}" maxlength="200" ${koibox ? "disabled" : ""}>
      <input data-i="${i}" data-campo="duracion_min" type="number" min="1" max="600" value="${x.duracion_min}" ${koibox ? "disabled" : ""}> min
      ${koibox ? "" : `<button type="button" class="secundario" data-quitar-fase="${i}">×</button>`}
    </div>`).join("");
  $$("#fases-servicio input").forEach((el) => el.addEventListener("input", () => {
    const fase = edServ.ficha.fases[Number(el.dataset.i)];
    fase[el.dataset.campo] = el.dataset.campo === "duracion_min" ? Number(el.value) || 0 : el.value;
    resumenFases();
  }));
  $$("[data-quitar-fase]").forEach((b) => b.addEventListener("click", () => { edServ.ficha.fases.splice(Number(b.dataset.quitarFase), 1); pintarFases(); }));
  resumenFases();
}

function resumenFases() {
  const fases = edServ.ficha.fases;
  const total = fases.reduce((t, x) => t + (x.duracion_min || 0), 0);
  const trabajo = fases.filter((x) => x.tipo === "trabajo").reduce((t, x) => t + (x.duracion_min || 0), 0);
  $("#resumen-fases").textContent = `Dura ${duracion(total) || "0 min"} en total; la profesional está ocupada ${duracion(trabajo) || "0 min"}` +
    (total > trabajo ? ` y libre ${duracion(total - trabajo)}.` : ".");
}

function pintarEscandallo() {
  const f = edServ.ficha, admin = esAdmin();
  $("#escandallo-servicio").innerHTML = f.escandallo.map((e, i) => `
    <div class="fase">
      <select data-e="${i}" data-campo="producto_id" ${admin ? "" : "disabled"}>${edServ.productos.map((p) =>
        `<option value="${p.id}" ${p.id === e.producto_id ? "selected" : ""}>${esc(p.nombre)}</option>`).join("")}</select>
      <input data-e="${i}" data-campo="cantidad" type="number" min="0.001" step="0.001" value="${e.cantidad}" ${admin ? "" : "disabled"}> uds
      ${e.estimado ? `<span class="etiqueta-estimado" title="Cantidad estimada por OlivIA, sin comprobar">estimado</span>
        ${admin ? `<button type="button" class="secundario" data-revisado-esc="${i}" title="Dar la cantidad por buena">✓ revisado</button>` : ""}` : ""}
      ${admin ? `<button type="button" class="secundario" data-quitar-esc="${i}">×</button>` : ""}
    </div>`).join("") || `<p class="nota">Sin productos apuntados.</p>`;
  $$("#escandallo-servicio [data-e]").forEach((el) => el.addEventListener("change", () => {
    const e = edServ.ficha.escandallo[Number(el.dataset.e)];
    e[el.dataset.campo] = Number(el.value);
    e.estimado = false;  // tocarla es revisarla
    if (el.dataset.campo === "producto_id") pintarEscandallo(); else resumenEscandallo();
  }));
  $$("[data-revisado-esc]").forEach((b) => b.addEventListener("click", () => { edServ.ficha.escandallo[Number(b.dataset.revisadoEsc)].estimado = false; pintarEscandallo(); }));
  $$("[data-quitar-esc]").forEach((b) => b.addEventListener("click", () => { edServ.ficha.escandallo.splice(Number(b.dataset.quitarEsc), 1); pintarEscandallo(); }));
  resumenEscandallo();
}

function resumenEscandallo() {
  const f = edServ.ficha;
  if (!f.escandallo.length) { $("#resumen-escandallo").textContent = ""; return; }
  const prod = (e) => edServ.productos.find((p) => p.id === e.producto_id);
  const coste = f.escandallo.reduce((t, e) => t + e.cantidad * (prod(e)?.coste ?? prod(e)?.precio_coste ?? 0), 0);
  const aprox = f.escandallo.some((e) => e.estimado || prod(e)?.coste_origen === "estimado" || prod(e)?.coste == null);
  const precio = Number($("form.form-servicio [name=precio]")?.value ?? f.precio) || 0;
  $("#resumen-escandallo").innerHTML = `Coste de producto: <b>${aprox ? "≈ " : ""}${euros(coste)}</b>` +
    (precio ? ` · margen sobre el precio: <b>${numero((precio - coste) / precio * 100, 1)} %</b>` : "") +
    (aprox ? ` <small class="nota">· incluye estimaciones de OlivIA: revísalas con «✓ revisado» o corrige el coste del producto</small>`
      : ` <small class="nota">(los productos sin ningún coste cuentan 0)</small>`);
}

async function guardarServicio(ev) {
  ev.preventDefault();
  const form = ev.target, f = edServ.ficha, err = $(".error", form);
  err.textContent = "";
  const cuerpo = { texto_web: form.texto_web.value, escandallo: f.escandallo.map((e) => ({ producto_id: e.producto_id, cantidad: e.cantidad, estimado: !!e.estimado })) };
  {
    Object.assign(cuerpo, {
      nombre: form.nombre.value, categoria_id: form.categoria_id.value ? Number(form.categoria_id.value) : null,
      precio: Number(form.precio.value) || 0, online: form.online.checked,
      profesional_ids: $$("[data-prof]:checked", form).map((x) => Number(x.dataset.prof)),
      recurso_ids: $$("[data-rec]:checked", form).map((x) => Number(x.dataset.rec)),
      fases: f.fases.map((x) => ({ tipo: x.tipo, nombre: x.nombre, duracion_min: x.duracion_min })),
    });
  }
  try {
    const r = await api(f.id ? `/catalogo/servicios/${f.id}` : "/catalogo/servicios", { method: f.id ? "PATCH" : "POST", body: JSON.stringify(cuerpo) });
    edServ.ficha = r;
    await cargarCatalogo();
    pintarEditorServicio();
  } catch (e) { err.textContent = e.message || String(e); }
}


// Rellenar textos web: primero vista previa de lo que se escribiría (solo en servicios con el texto vacío), luego aplicar.
async function vistaPreviaTextosWeb() {
  const caja = $("#editor-servicio");
  caja.hidden = false;
  caja.innerHTML = `<p class="nota">Preparando la vista previa…</p>`;
  try {
    const r = await api("/catalogo/textos-web/rellenar", { method: "POST" });
    if (!r.servicios) {
      caja.innerHTML = `<p class="nota">No hay servicios con el texto web vacío que encajen con un texto de la web nueva.</p>
        <button type="button" class="secundario" id="cerrar-textos-web">Cerrar</button>`;
    } else {
      caja.innerHTML = `<h3>Rellenar textos web</h3>
        <p class="nota">Se escribirá en ${r.servicios} servicios que ahora no tienen texto. No se toca ninguno que ya tenga uno.</p>
        <ul class="lista-textos-web">${r.cambios.map((c) => `<li><b>${esc(c.nombre)}</b>: ${esc(c.texto)}</li>`).join("")}</ul>
        <div><button type="button" id="aplicar-textos-web">Aplicar a ${r.servicios} servicios</button>
        <button type="button" class="secundario" id="cerrar-textos-web">Cancelar</button></div><p class="error" role="alert"></p>`;
      $("#aplicar-textos-web").addEventListener("click", async (ev) => {
        ev.target.disabled = true;
        try {
          const a = await api("/catalogo/textos-web/rellenar?aplicar=true", { method: "POST" });
          caja.innerHTML = `<p class="nota">Hecho: ${a.servicios} servicios con texto web.</p><button type="button" class="secundario" id="cerrar-textos-web">Cerrar</button>`;
          $("#cerrar-textos-web").addEventListener("click", () => { caja.hidden = true; });
        } catch (err) {
          ev.target.disabled = false;
          $(".error", caja).textContent = err.message || "No se pudo aplicar";
        }
      });
    }
    $("#cerrar-textos-web").addEventListener("click", () => { caja.hidden = true; });
  } catch (err) {
    caja.innerHTML = `<p class="error" role="alert">${esc(err.message || "No se pudo preparar la vista previa")}</p>`;
  }
}
