// Nueva cita y Nueva venta (como las ventanas de Koibox), guardadas SOLO en OlivIA: Koibox no cambia.
// Las citas llevan la marca «OlivIA» y avisan si chocan con otra; las ventas son registro interno, no ticket.

const nv = { servicios: null, productos: null, estados: null };

async function datosNuevas() {
  const pedidos = [];
  if (!nv.servicios) pedidos.push(api("/catalogo/servicios").then((r) => {
    nv.servicios = r.categorias.flatMap((c) => c.servicios.map((s) => ({ ...s, color: c.color })));
  }).catch(() => { nv.servicios = []; }));
  if (!nv.productos) pedidos.push(api("/productos").then((r) => { nv.productos = r; }).catch(() => { nv.productos = []; }));
  if (!nv.estados) pedidos.push(api("/estados-cita").then((r) => { nv.estados = r; }).catch(() => { nv.estados = []; }));
  if (!estado.recursos) pedidos.push(api("/recursos").then((r) => { estado.recursos = r; }).catch(() => { estado.recursos = []; }));
  if (!estado.profesionales?.length) pedidos.push(api("/profesionales").then((r) => { estado.profesionales = r; }).catch(() => {}));
  await Promise.all(pedidos);
}

function cajaNueva() {
  let caja = $("#nueva-caja");
  if (!caja) {
    caja = document.createElement("div");
    caja.id = "nueva-caja";
    caja.className = "ag-cita-fondo nueva-fondo";
    document.body.appendChild(caja);
  }
  caja.hidden = false;
  return caja;
}

function cerrarNueva() {
  const caja = $("#nueva-caja");
  if (caja) { caja.hidden = true; caja.innerHTML = ""; }
}

// Buscador de clienta reutilizable: escribe y elige; guarda el id en input[name=clienta_id]
function buscadorClienta(raiz, inicial) {
  const entrada = $(".nv-clienta", raiz);
  const lista = $(".nv-clienta-lista", raiz);
  const oculto = $("[name=clienta_id]", raiz);
  if (inicial) { oculto.value = inicial.id; entrada.value = inicial.nombre; }
  // «Sin ficha»: para quien no quiere crearse ficha (cita o venta a nombre de la ficha genérica «Anónimo»)
  const sinFicha = document.createElement("button");
  sinFicha.type = "button";
  sinFicha.className = "enlace nv-sin-ficha";
  sinFicha.textContent = "Sin ficha (Anónimo)";
  entrada.insertAdjacentElement("afterend", sinFicha);
  sinFicha.addEventListener("click", async () => {
    try {
      const a = await api("/clientas/anonima");
      oculto.value = a.id;
      entrada.value = a.nombre_completo;
      lista.innerHTML = "";
      oculto.dispatchEvent(new Event("change"));
    } catch (err) { lista.innerHTML = `<li class="error">${esc(err.message)}</li>`; }
  });
  let espera;
  entrada.addEventListener("input", () => {
    oculto.value = "";
    clearTimeout(espera);
    const q = entrada.value.trim();
    if (q.length < 2) { lista.innerHTML = ""; return; }
    espera = setTimeout(async () => {
      try {
        const r = await api(`/clientas-lista?q=${encodeURIComponent(q)}&activa=todas&orden=nombre`);
        lista.innerHTML = r.clientas.slice(0, 12).map((c) => `<li data-id="${c.id}" data-nombre="${esc(c.nombre_completo)}">${esc(c.etiqueta || c.nombre_completo)} <small>${esc(c.movil || "")}</small></li>`).join("")
          || `<li class="vacio">Sin resultados.</li>`;
        $$("li[data-id]", lista).forEach((li) => li.addEventListener("click", () => {
          oculto.value = li.dataset.id;
          entrada.value = li.dataset.nombre;
          lista.innerHTML = "";
          oculto.dispatchEvent(new Event("change"));
        }));
      } catch (err) { lista.innerHTML = `<li class="error">${esc(err.message)}</li>`; }
    }, 250);
  });
}

function opcionesProfesionales(elegida) {
  return `<option value="">—</option>` + (estado.profesionales || []).filter((p) => p.activa)
    .map((p) => `<option value="${p.id}" ${String(p.id) === String(elegida) ? "selected" : ""}>${esc(p.nombre)}</option>`).join("");
}

// --- Nueva cita ---------------------------------------------------------------------------

async function abrirNuevaCita(o = {}) {
  await datosNuevas();
  const editar = o.cita || null;  // solo citas de OlivIA
  const caja = cajaNueva();
  const hora = (editar?.hora_inicio || o.hora || "10:00").slice(0, 5);
  const elegidos = new Set();
  if (editar) {
    for (const nombre of editar.servicios) {
      const s = nv.servicios.find((x) => x.nombre === nombre);
      if (s) elegidos.add(s.id);
    }
  }
  const recursosElegidos = new Set(editar?.recurso_ids || (o.recurso_id ? [o.recurso_id] : []));
  caja.innerHTML = `
    <form class="ag-cita-tarjeta tarjeta nv-cita" role="dialog" aria-label="Nueva cita" autocomplete="off">
      <header><h3>${editar ? "Cambiar cita" : "Nueva cita"} <span class="marca-olivia">OlivIA</span></h3><button type="button" class="enlace nv-cerrar" aria-label="Cerrar">✕</button></header>
      <p class="nota">Se guarda solo en OlivIA: Koibox no la verá. Si el hueco está ocupado te aviso antes de guardar.</p>
      <div class="nv-campo nv-con-lista"><label>Cliente</label>
        <input class="nv-clienta" placeholder="Nombre, apellidos o móvil"><input type="hidden" name="clienta_id">
        <ul class="nv-clienta-lista resultados"></ul></div>
      <label class="nv-campo">Empleada <select name="profesional_id">${opcionesProfesionales(editar?.profesional_id ?? o.profesional_id)}</select></label>
      <label class="nv-fijar"><input type="checkbox" name="profesional_pedida" ${editar?.profesional_pedida ? "checked" : ""}> 📌 La clienta pidió expresamente a esta empleada (fijarla: la cita no se mueve)</label>
      <p class="nota nv-aptas"></p>
      <div class="nv-campo nv-con-lista"><label>Servicios</label>
        <div class="nv-chips"></div>
        <input class="nv-buscar-servicio" placeholder="Escribe para añadir un servicio">
        <ul class="nv-servicios-lista resultados"></ul></div>
      <div class="nv-fila">
        <label>Fecha <input type="date" name="fecha" required value="${editar?.fecha || o.fecha || estado.dia || hoyISO()}"></label>
        <label>Hora inicio <input type="time" name="hora_inicio" step="300" required value="${hora}"></label>
        <label>Hora fin <input type="time" name="hora_fin" step="300" value="${(editar?.hora_fin || "").slice(0, 5)}"></label>
      </div>
      <label class="nv-campo">Título <input name="titulo" maxlength="300" value="${esc(editar?.titulo || "")}"></label>
      <label class="nv-campo">Observaciones <textarea name="observaciones" rows="2" maxlength="4000">${esc(editar?.observaciones || "")}</textarea></label>
      <label class="nv-campo">Estado <select name="estado_id">${nv.estados.filter((e) => !/sin confirm|bonificad|en proceso/i.test(e.nombre) || (editar && e.nombre === editar.estado)).map((e) => `<option value="${e.id}" ${(editar ? e.nombre === editar.estado : /^pendiente$/i.test(e.nombre)) ? "selected" : ""}>${esc(e.nombre)}</option>`).join("")}</select></label>
      <p class="nv-total nota"></p>
      <div class="nv-choques" hidden></div>
      <p class="error nv-error" role="alert"></p>
      <footer>
        ${editar ? `<button type="button" class="enlace peligro nv-borrar">Borrar cita</button>` : `<button type="button" class="enlace peligro nv-bloquear">⊘ Bloquear franja</button>`}
        <span class="nv-botones"><button type="button" class="secundario nv-cerrar">Cancelar</button><button type="submit">Guardar</button></span>
      </footer>
    </form>`;
  const f = $(".nv-cita", caja);
  buscadorClienta(f, editar?.clienta_id ? { id: editar.clienta_id, nombre: editar.clienta } : o.clienta);

  const pintarChips = () => {
    const lista = [...elegidos].map((id) => nv.servicios.find((s) => s.id === id)).filter(Boolean);
    $(".nv-chips", f).innerHTML = lista.map((s) => `<span class="chip" style="${/^#[0-9a-f]{6}$/i.test(s.color || "") ? `background:${s.color}` : ""}">${esc(s.nombre)} <button type="button" class="enlace" data-quitar="${s.id}" aria-label="Quitar">✕</button></span>`).join("");
    $$("[data-quitar]", f).forEach((b) => b.addEventListener("click", () => { elegidos.delete(Number(b.dataset.quitar)); pintarChips(); filtrarEmpleadas(); }));
    const minutos = lista.reduce((t, s) => t + (s.duracion_min || 0), 0);
    const precio = lista.reduce((t, s) => t + (s.precio || 0), 0);
    $(".nv-total", f).textContent = lista.length ? `${minutos} min · ${euros(precio)}` : "";
    if (lista.length && !editar) {
      const [h, m] = f.hora_inicio.value.split(":").map(Number);
      const fin = h * 60 + m + (minutos || 30);
      f.hora_fin.value = `${String(Math.floor(fin / 60)).padStart(2, "0")}:${String(fin % 60).padStart(2, "0")}`;
    }
  };
  // Solo salen las empleadas que hacen TODOS los servicios elegidos (un servicio sin nadie asignado no limita)
  const filtrarEmpleadas = () => {
    const lista = [...elegidos].map((id) => nv.servicios.find((s) => s.id === id)).filter(Boolean);
    let aptas = null;
    for (const s of lista) {
      const ids = s.profesional_ids || [];
      if (ids.length) aptas = aptas === null ? new Set(ids) : new Set([...aptas].filter((i) => ids.includes(i)));
    }
    const sel = f.profesional_id;
    const actual = sel.value;
    sel.innerHTML = `<option value="">—</option>` + (estado.profesionales || [])
      .filter((p) => p.activa && (aptas === null || aptas.has(p.id)))
      .map((p) => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("");
    if ([...sel.options].some((o) => o.value === actual)) sel.value = actual;
    $(".nv-aptas", f).textContent = aptas === null ? "" : aptas.size
      ? "Solo salen las empleadas que hacen todos los servicios elegidos."
      : "Ninguna empleada hace todos esos servicios juntos: sepáralos en citas distintas.";
  };
  pintarChips();
  filtrarEmpleadas();
  const buscar = $(".nv-buscar-servicio", f);
  buscar.addEventListener("input", () => {
    const t = buscar.value.trim().toLowerCase();
    const lista = $(".nv-servicios-lista", f);
    if (t.length < 2) { lista.innerHTML = ""; return; }
    lista.innerHTML = nv.servicios.filter((s) => s.nombre.toLowerCase().includes(t) || (s.categoria || "").toLowerCase().includes(t)).slice(0, 15)
      .map((s) => `<li data-id="${s.id}">${esc(s.nombre)} <small>${esc(s.categoria)} · ${s.duracion_min} min · ${euros(s.precio)}</small></li>`).join("")
      || `<li class="vacio">Ningún servicio.</li>`;
    $$("li[data-id]", lista).forEach((li) => li.addEventListener("click", () => {
      elegidos.add(Number(li.dataset.id));
      buscar.value = "";
      lista.innerHTML = "";
      pintarChips();
      filtrarEmpleadas();
    }));
  });

  const leer = (extra = {}) => ({
    clienta_id: Number(f.clienta_id.value) || null,
    profesional_id: Number(f.profesional_id.value) || null,
    profesional_pedida: f.profesional_pedida.checked,
    servicio_ids: [...elegidos],
    recurso_ids: [...recursosElegidos],
    fecha: f.fecha.value,
    hora_inicio: f.hora_inicio.value,
    hora_fin: f.hora_fin.value || null,
    titulo: f.titulo.value.trim(),
    observaciones: f.observaciones.value.trim(),
    estado_id: Number(f.estado_id.value) || null,
    ...extra,
  });

  const guardar = async (extra = {}) => {
    $(".nv-error", f).textContent = "";
    try {
      const cuerpo = leer(extra);
      if (editar) { delete cuerpo.bloqueo; }
      await api(editar ? `/citas-olivia/${editar.id}` : "/citas-olivia", { method: editar ? "PATCH" : "POST", body: JSON.stringify(cuerpo) });
      cerrarNueva();
      if (estado.vista === "agenda" || vistaDerecha() === "agenda") cargarAgenda();
    } catch (err) {
      if (err.status === 409 && err.datos?.choques) {
        const ch = $(".nv-choques", f);
        ch.hidden = false;
        ch.innerHTML = `<p><b>⚠ Ese hueco ya está ocupado:</b></p>${err.datos.choques.map((c) => `<div>${esc(c.hora_inicio)}–${esc(c.hora_fin || "")} · ${esc(c.profesional || "")} · ${esc(c.clienta || c.titulo || "")} · ${esc(c.servicios.join(", "))} <small>(${c.koibox_id ? "Koibox" : "OlivIA"})</small></div>`).join("")}
          <button type="button" class="secundario nv-forzar">Guardar igualmente</button>`;
        $(".nv-forzar", ch).addEventListener("click", () => guardar({ ...extra, forzar: true }));
      } else {
        $(".nv-error", f).textContent = err.message;
      }
    }
  };
  f.addEventListener("submit", (e) => { e.preventDefault(); guardar(); });
  $(".nv-bloquear", f)?.addEventListener("click", () => {
    const v = leer();
    cerrarNueva();
    abrirBloqueo({ profesional_id: v.profesional_id, fecha: v.fecha, hora_inicio: v.hora_inicio, hora_fin: v.hora_fin, titulo: v.titulo });
  });
  $(".nv-borrar", f)?.addEventListener("click", async () => {
    if (!confirm("¿Borrar esta cita de OlivIA?")) return;
    try {
      await api(`/citas-olivia/${editar.id}`, { method: "DELETE" });
      cerrarNueva();
      cargarAgenda();
    } catch (err) { $(".nv-error", f).textContent = err.message; }
  });
  $$(".nv-cerrar", f).forEach((b) => b.addEventListener("click", cerrarNueva));
  caja.onclick = (e) => { if (e.target === caja) cerrarNueva(); };
  (o.clienta || editar ? buscar : $(".nv-clienta", f)).focus();
}

// --- Bloquear franja (comida, médico…), como en Koibox: empleada, fecha, horas, repetir y título ----

const REPETIR_BLOQUEO = [["nunca", "Nunca"], ["dia", "Cada día"], ["semana", "Cada semana"], ["2semanas", "Cada dos semanas"], ["mes", "Cada mes"]];

async function abrirBloqueo(o = {}) {
  await datosNuevas();
  const editar = o.cita || null;  // un bloqueo ya creado en OlivIA
  const caja = cajaNueva();
  const v = editar || o;
  const tituloInicial = (editar ? editar.titulo : o.titulo) || "";
  caja.innerHTML = `
    <form class="ag-cita-tarjeta tarjeta nv-cita nv-bloqueo" role="dialog" aria-label="Bloqueo" autocomplete="off">
      <header><h3>${editar ? "Cambiar bloqueo" : "Bloqueo"} <span class="marca-olivia">OlivIA</span></h3><button type="button" class="enlace nv-cerrar" aria-label="Cerrar">✕</button></header>
      <label class="nv-campo">Empleada <select name="profesional_id" required>${opcionesProfesionales(v.profesional_id)}</select></label>
      <div class="nv-fila">
        <label>Fecha <input type="date" name="fecha" required value="${v.fecha || estado.dia || hoyISO()}"></label>
        <label>Hora inicio <input type="time" name="hora_inicio" step="300" required value="${(v.hora_inicio || "14:00").slice(0, 5)}"></label>
        <label>Hora fin <input type="time" name="hora_fin" step="300" required value="${(v.hora_fin || "15:00").slice(0, 5)}"></label>
      </div>
      ${editar ? "" : `<div class="nv-fila">
        <label>Repetir <select name="repetir">${REPETIR_BLOQUEO.map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select></label>
        <label class="nv-hasta" hidden>Hasta <input type="date" name="hasta"></label>
      </div>
      <p class="nota nv-hasta-nota" hidden></p>`}
      <label class="nv-campo">Título <input name="titulo" maxlength="300" placeholder="Comida" value="${esc(tituloInicial === "Bloqueo" ? "" : tituloInicial)}"></label>
      <div class="nv-choques" hidden></div>
      <p class="error nv-error" role="alert"></p>
      <footer>
        ${editar ? `<span><button type="button" class="enlace peligro nv-quitar">Quitar bloqueo</button>${editar.serie ? ` <button type="button" class="enlace peligro nv-quitar-serie">Quitar este y los siguientes</button>` : ""}</span>` : "<span></span>"}
        <span class="nv-botones"><button type="button" class="secundario nv-cerrar">Cancelar</button><button type="submit">Guardar</button></span>
      </footer>
    </form>`;
  const f = $(".nv-bloqueo", caja);
  const refrescar = () => { cerrarNueva(); if (estado.vista === "agenda" || vistaDerecha() === "agenda") cargarAgenda(); };
  if (!editar) {
    const nota = $(".nv-hasta-nota", f);
    f.repetir.addEventListener("change", () => {
      const r = f.repetir.value;
      $(".nv-hasta", f).hidden = r === "nunca";
      nota.hidden = r === "nunca";
      nota.textContent = r === "nunca" ? "" : `Sin «Hasta» se repite durante ${r === "dia" ? "3 meses" : "1 año"}. Se puede quitar entero desde cualquier día del bloqueo.`;
    });
  }
  const guardar = async (forzar = false) => {
    $(".nv-error", f).textContent = "";
    const cuerpo = {
      profesional_id: Number(f.profesional_id.value) || null,
      fecha: f.fecha.value, hora_inicio: f.hora_inicio.value, hora_fin: f.hora_fin.value,
      titulo: f.titulo.value.trim() || "Bloqueo", forzar,
    };
    if (!cuerpo.profesional_id) { $(".nv-error", f).textContent = "Elige la empleada"; return; }
    try {
      if (editar) await api(`/citas-olivia/${editar.id}`, { method: "PATCH", body: JSON.stringify(cuerpo) });
      else await api("/citas-olivia", { method: "POST", body: JSON.stringify({ ...cuerpo, bloqueo: true, servicio_ids: [], recurso_ids: [],
        repetir: f.repetir.value, hasta: f.hasta.value || null }) });
      refrescar();
    } catch (err) {
      if (err.status === 409 && err.datos?.choques) {
        const ch = $(".nv-choques", f);
        ch.hidden = false;
        ch.innerHTML = `<p><b>⚠ En ese rato ya hay citas:</b></p>${err.datos.choques.map((c) => `<div>${esc(c.hora_inicio)}–${esc(c.hora_fin || "")} · ${esc(c.clienta || c.titulo || "")} · ${esc(c.servicios.join(", "))}</div>`).join("")}
          <button type="button" class="secundario nv-forzar">Bloquear igualmente</button>`;
        $(".nv-forzar", ch).addEventListener("click", () => guardar(true));
      } else $(".nv-error", f).textContent = err.message;
    }
  };
  f.addEventListener("submit", (e) => { e.preventDefault(); guardar(); });
  const quitar = (serie) => async () => {
    if (!window.confirm(serie ? "¿Quitar este bloqueo y todos los siguientes de la serie?" : "¿Quitar este bloqueo?")) return;
    try { await api(`/citas-olivia/${editar.id}${serie ? "?serie=true" : ""}`, { method: "DELETE" }); refrescar(); }
    catch (err) { $(".nv-error", f).textContent = err.message; }
  };
  $(".nv-quitar", f)?.addEventListener("click", quitar(false));
  $(".nv-quitar-serie", f)?.addEventListener("click", quitar(true));
  $$(".nv-cerrar", f).forEach((b) => b.addEventListener("click", cerrarNueva));
  caja.onclick = (e) => { if (e.target === caja) cerrarNueva(); };
}

// --- Nueva venta (registro interno) -------------------------------------------------------

async function abrirNuevaVenta(o = {}) {
  await datosNuevas();
  const tk = await tkEstado();
  const caja = cajaNueva();
  const lineas = [];
  const cita = o.cita || null;
  if (cita) {
    for (const nombre of cita.servicios) {
      const s = nv.servicios.find((x) => x.nombre === nombre);
      if (s) lineas.push({ servicio_id: s.id, concepto: s.nombre, precio: s.precio, cantidad: 1, descuento_pct: 0, profesional_id: cita.profesional_id || null });
    }
  }
  caja.innerHTML = `
    <form class="tarjeta nv-venta" role="dialog" aria-label="Nueva venta" autocomplete="off">
      <section class="nv-ticket">
        <header><h3>${tk.activo ? "Cobrar" : `Nueva venta <span class="marca-olivia">OlivIA · No es ticket</span>`}</h3><button type="button" class="enlace nv-cerrar" aria-label="Cerrar">✕</button></header>
        <p class="nota">${tk.activo ? "Al cobrar se emite el ticket (factura simplificada) con su número. Sin datos del cliente: no es una factura completa."
          : "Registro interno de OlivIA. El ticket legal y el cobro siguen en Koibox (hasta que OlivIA cobre con Verifactu). No suma en Estadísticas."}</p>
        <div class="nv-fila">
          <div class="nv-campo nv-con-lista"><label>Cliente</label><input class="nv-clienta" placeholder="Nombre, apellidos o móvil"><input type="hidden" name="clienta_id"><ul class="nv-clienta-lista resultados"></ul></div>
          <label>Fecha <input type="date" name="fecha" value="${cita?.fecha || hoyISO()}"></label>
          <label>Empleada <select name="vendedora_id">${opcionesProfesionales(cita?.profesional_id ?? estado.yo?.profesional_id)}</select></label>
        </div>
        <div class="nv-lineas-caja"><table class="tabla nv-lineas"><thead><tr><th>Concepto</th><th>Hecho por</th><th class="num">Cant.</th><th class="num">Precio</th><th class="num">Dto. %</th><th class="num">Total</th><th></th></tr></thead><tbody></tbody></table></div>
        <div class="nv-pie">
          <div class="nv-fila">
            <label>Descuento <input type="number" name="descuento" min="0" step="0.01" value="0"></label>
            <label>Tipo descuento <select name="tipo_descuento"><option value="porcentaje">Porcentaje</option><option value="importe">Importe (€)</option></select></label>
            <label class="nv-ancho">Observaciones <input name="observaciones" maxlength="2000"></label>
          </div>
          <div class="nv-cobro">
            <div><span class="nota">Total</span><b class="nv-suma">0,00 €</b></div>
            <button type="button" class="nv-usar-bono" hidden>Usar sesión del bono</button>
            <button type="button" class="secundario" data-pago="Efectivo">Efectivo</button>
            <button type="button" class="secundario" data-pago="Tarjeta">Tarjeta</button>
            <select class="nv-otros" aria-label="Otras formas de pago"><option value="">Otros ▾</option><option>Bizum</option><option>Transferencia</option><option>Bono</option><option>Tarjeta regalo</option><option>Mixto</option>${tk.activo ? "<option>A deber</option>" : ""}</select>
          </div>
          <p class="error nv-error" role="alert"></p>
        </div>
      </section>
      <section class="nv-catalogo">
        <nav class="cl-pestanas"><button type="button" class="activa" data-cat="servicios">Servicios</button><button type="button" data-cat="productos">Productos</button><button type="button" data-cat="libre">Concepto libre</button>${tk.activo ? `<button type="button" data-cat="bono">Bono / pack</button><button type="button" data-cat="tarjeta">Tarjeta regalo</button>` : ""}</nav>
        <input class="nv-buscar-cat" placeholder="Buscar">
        <div class="nv-cat-lista"></div>
      </section>
    </form>`;
  const f = $(".nv-venta", caja);
  buscadorClienta(f, cita?.clienta_id ? { id: cita.clienta_id, nombre: cita.clienta } : o.clienta);
  let pestana = "servicios";

  const totalLinea = (l) => l.bono_servicio_id ? 0 : Math.round(l.precio * l.cantidad * (1 - l.descuento_pct / 100) * 100) / 100;
  // Bonos vigentes del cliente elegido: la estrella de cada línea gasta una sesión (como Koibox)
  let bonosCli = [];
  const bonoDeLinea = (l) => {
    if (!l.servicio_id) return null;
    for (const b of bonosCli) {
      const x = b.servicios.find((y) => y.servicio_id === l.servicio_id && (y.restantes == null || y.restantes > 0));
      if (x) return { b, x };
    }
    return null;
  };
  const cargarBonos = async () => {
    const id = Number(f.clienta_id.value);
    bonosCli = [];
    if (id) { try { bonosCli = (await api(`/clientas/${id}/bonos`)).filter((b) => b.vigente); } catch { /* sin bonos */ } }
    lineas.forEach((l) => { if (l.bono_servicio_id && !bonosCli.some((b) => b.servicios.some((x) => x.id === l.bono_servicio_id))) delete l.bono_servicio_id; });
    pintarLineas();
  };
  // Descuento de bienvenida (alta por la web): se pone solo en los servicios de su primera visita
  let bienvenidaPct = 0;
  const aplicarBienvenida = () => {
    for (const l of lineas) {
      if (bienvenidaPct && l.servicio_id && !l.bono_servicio_id && !l.tipo && !l._bienv && (l.descuento_pct || 0) < bienvenidaPct) { l._bienv = (l.descuento_pct || 0) + 1; l.descuento_pct = bienvenidaPct; }
      else if (!bienvenidaPct && l._bienv) { l.descuento_pct = l._bienv - 1; delete l._bienv; }
    }
  };
  const cargarBienvenida = async () => {
    const id = Number(f.clienta_id.value);
    bienvenidaPct = 0;
    if (id) { try { bienvenidaPct = (await api(`/clientas/${id}/bienvenida`)).pct || 0; } catch { /* sin descuento */ } }
    pintarLineas();
  };
  const pintarLineas = () => {
    aplicarBienvenida();
    $(".nv-lineas tbody", f).innerHTML = lineas.map((l, i) => { const bn = bonoDeLinea(l); const usado = l.bono_servicio_id ? bonosCli.flatMap((b) => b.servicios.map((x) => ({ b, x }))).find((y) => y.x.id === l.bono_servicio_id) : null;
      return `<tr>
      <td>${esc(l.concepto)} ${l._bienv ? `<span class="etiqueta" title="Alta por la web: se aplica una sola vez">🎁 Bienvenida −${bienvenidaPct} %</span>` : ""} ${usado ? `<span class="etiqueta nv-sello-bono" title="${esc(usado.b.nombre)}">BONO · quedan ${usado.x.restantes ?? "?"}</span>` : ""}
        ${bn || usado ? `<button type="button" class="enlace nv-bono${usado ? " activa" : ""}" data-bono="${i}" title="${usado ? "Quitar el bono" : `Pagar con el bono «${esc(bn.b.nombre)}» (quedan ${bn.x.restantes ?? "?"})`}" aria-label="Bono">★</button>` : ""}</td>
      <td><select data-i="${i}" data-campo="profesional_id">${opcionesProfesionales(l.profesional_id)}</select></td>
      <td class="num"><input type="number" min="1" step="1" value="${l.cantidad}" data-i="${i}" data-campo="cantidad"></td>
      <td class="num"><input type="number" min="0" step="0.01" value="${l.precio}" data-i="${i}" data-campo="precio"></td>
      <td class="num"><input type="number" min="0" max="100" step="1" value="${l.descuento_pct}" data-i="${i}" data-campo="descuento_pct"></td>
      <td class="num">${euros(totalLinea(l))}</td>
      <td><button type="button" class="enlace" data-quitar="${i}" aria-label="Quitar">✕</button></td></tr>`; }).join("")
      || `<tr><td colspan="7" class="vacio">Añade servicios o productos desde la derecha.</td></tr>`;
    $$("[data-campo]", f).forEach((x) => x.addEventListener("change", () => {
      const l = lineas[Number(x.dataset.i)];
      l[x.dataset.campo] = x.dataset.campo === "profesional_id" ? (Number(x.value) || null) : Math.max(0, Number(x.value) || 0);
      pintarLineas();
    }));
    $$("[data-quitar]", f).forEach((b) => b.addEventListener("click", () => { lineas.splice(Number(b.dataset.quitar), 1); pintarLineas(); }));
    $$("[data-bono]", f).forEach((b) => b.addEventListener("click", () => {
      const l = lineas[Number(b.dataset.bono)];
      if (l.bono_servicio_id) { delete l.bono_servicio_id; pintarLineas(); return; }
      const bn = bonoDeLinea(l);
      if (!bn) return;
      if (bn.x.restantes != null && l.cantidad > bn.x.restantes) { $(".nv-error", f).textContent = `Al bono solo le quedan ${bn.x.restantes} sesiones de ese servicio.`; return; }
      $(".nv-error", f).textContent = "";
      l.bono_servicio_id = bn.x.id;
      pintarLineas();
    }));
    sumar();
  };
  const sumar = () => {
    const bruto = lineas.reduce((t, l) => t + totalLinea(l), 0);
    const d = Number(f.descuento.value) || 0;
    const total = f.tipo_descuento.value === "porcentaje" ? bruto * (1 - Math.min(d, 100) / 100) : Math.max(0, bruto - d);
    $(".nv-suma", f).textContent = euros(total);
    const todoBono = lineas.length > 0 && lineas.every((l) => l.bono_servicio_id);
    $(".nv-usar-bono", f).hidden = !todoBono;
    $$("[data-pago], .nv-otros", f).forEach((x) => { x.hidden = todoBono; });
  };
  f.descuento.addEventListener("input", sumar);
  f.tipo_descuento.addEventListener("change", sumar);

  const pintarCatalogo = () => {
    const t = $(".nv-buscar-cat", f).value.trim().toLowerCase();
    const lista = $(".nv-cat-lista", f);
    if (pestana === "libre") {
      lista.innerHTML = `<div class="nv-libre"><label>Concepto <input class="nv-libre-concepto" maxlength="300"></label>
        <label>Precio (€) <input class="nv-libre-precio" type="number" min="0" step="0.01"></label>
        <button type="button" class="secundario nv-libre-anadir">Añadir</button></div>`;
      $(".nv-libre-anadir", lista).addEventListener("click", () => {
        const concepto = $(".nv-libre-concepto", lista).value.trim();
        const precio = Number($(".nv-libre-precio", lista).value);
        if (!concepto || !(precio >= 0)) return;
        lineas.push({ concepto, precio, cantidad: 1, descuento_pct: 0, profesional_id: Number(f.vendedora_id.value) || null });
        pintarLineas();
      });
      return;
    }
    if (pestana === "bono") {
      const incluidos = [];
      lista.innerHTML = `<div class="nv-libre"><p class="nota">Se crea para el cliente elegido al cobrar. Hace falta cliente.</p>
        <label>Nombre <input class="nb-nombre" maxlength="200" placeholder="Bono 5 sesiones láser axilas"></label>
        <label>Precio (€) <input class="nb-precio" type="number" min="0" step="0.01"></label>
        <label>Caduca <input class="nb-caduca" type="date"></label>
        <label>Tipo <select class="nb-tipo"><option value="bono">Bono</option><option value="pack">Pack</option></select></label>
        <div class="nb-servicios"></div>
        <div class="nv-fila"><select class="nb-servicio">${nv.servicios.map((x) => `<option value="${x.id}">${esc(x.nombre)}</option>`).join("")}</select>
          <input class="nb-sesiones" type="number" min="1" value="5" aria-label="Sesiones"><button type="button" class="secundario nb-mas">+ Servicio</button></div>
        <button type="button" class="secundario nb-anadir">Añadir al cobro</button></div>`;
      const pintarInc = () => { $(".nb-servicios", lista).innerHTML = incluidos.map((x) => `<p>${x.sesiones} × ${esc(x.nombre)}</p>`).join("") || `<p class="nota">Añade los servicios que incluye.</p>`; };
      pintarInc();
      $(".nb-mas", lista).addEventListener("click", () => {
        const sel = $(".nb-servicio", lista);
        incluidos.push({ servicio_id: Number(sel.value), nombre: sel.selectedOptions[0].textContent, sesiones: Math.max(1, Number($(".nb-sesiones", lista).value) || 1) });
        pintarInc();
      });
      $(".nb-anadir", lista).addEventListener("click", () => {
        const concepto = $(".nb-nombre", lista).value.trim(), precio = Number($(".nb-precio", lista).value);
        if (!concepto || !(precio > 0) || !incluidos.length) return;
        lineas.push({ concepto, precio, cantidad: 1, descuento_pct: 0, tipo: $(".nb-tipo", lista).value,
          bono_servicios: incluidos.map((x) => ({ servicio_id: x.servicio_id, sesiones: x.sesiones })), bono_caducidad: $(".nb-caduca", lista).value || null });
        pintarLineas();
      });
      return;
    }
    if (pestana === "tarjeta") {
      lista.innerHTML = `<div class="nv-libre"><label>Importe (€) <input class="nt-importe" type="number" min="1" step="0.01"></label>
        <label>Para <input class="nt-para" maxlength="200"></label><label>De <input class="nt-de" maxlength="200"></label>
        <label>Móvil de quien la recibe <input class="nt-movil" maxlength="30"></label><label>Mensaje <input class="nt-mensaje" maxlength="500"></label>
        <label>Caduca (vacío = un año) <input class="nt-caduca" type="date"></label>
        <button type="button" class="secundario nt-anadir">Añadir al cobro</button></div>`;
      $(".nt-anadir", lista).addEventListener("click", () => {
        const precio = Number($(".nt-importe", lista).value);
        if (!(precio > 0)) return;
        lineas.push({ concepto: `Tarjeta regalo ${euros(precio)}`, precio, cantidad: 1, descuento_pct: 0, tipo: "tarjeta_regalo",
          tarjeta: { para: $(".nt-para", lista).value, de: $(".nt-de", lista).value, movil_para: $(".nt-movil", lista).value,
            mensaje: $(".nt-mensaje", lista).value, caduca: $(".nt-caduca", lista).value || null } });
        pintarLineas();
      });
      return;
    }
    const fuente = pestana === "servicios" ? nv.servicios : nv.productos;
    const filas = fuente.filter((x) => !t || x.nombre.toLowerCase().includes(t) || (x.categoria || "").toLowerCase().includes(t)).slice(0, 80);
    lista.innerHTML = `<table class="tabla"><thead><tr><th>Nombre</th><th>Categoría</th><th class="num">Precio</th><th class="num">${pestana === "servicios" ? "Duración" : "Stock"}</th></tr></thead><tbody>
      ${filas.map((x) => `<tr data-id="${x.id}"><td>${esc(x.nombre)}</td><td>${esc(x.categoria || "")}</td><td class="num">${euros(x.precio || 0)}</td>
        <td class="num">${pestana === "servicios" ? `${x.duracion_min || 0} min` : (x.existencias ?? "")}</td></tr>`).join("") || `<tr><td colspan="4" class="vacio">Nada con esa búsqueda.</td></tr>`}
      </tbody></table>`;
    $$("tr[data-id]", lista).forEach((tr) => tr.addEventListener("click", () => {
      const x = fuente.find((y) => y.id === Number(tr.dataset.id));
      lineas.push({ [pestana === "servicios" ? "servicio_id" : "producto_id"]: x.id, concepto: x.nombre, precio: x.precio || 0,
        cantidad: 1, descuento_pct: 0, profesional_id: pestana === "servicios" ? (Number(f.vendedora_id.value) || null) : null });
      pintarLineas();
    }));
  };
  $$(".nv-catalogo [data-cat]", f).forEach((b) => b.addEventListener("click", () => {
    pestana = b.dataset.cat;
    $$(".nv-catalogo [data-cat]", f).forEach((x) => x.classList.toggle("activa", x === b));
    pintarCatalogo();
  }));
  $(".nv-buscar-cat", f).addEventListener("input", pintarCatalogo);

  const registrar = async (forma) => {
    $(".nv-error", f).textContent = "";
    if (!lineas.length) { $(".nv-error", f).textContent = "Añade al menos un servicio o producto."; return; }
    const soloBono = lineas.every((l) => l.bono_servicio_id);
    if (tk.activo && !soloBono) {
      const bruto = lineas.reduce((t, l) => t + totalLinea(l), 0);
      const d = Number(f.descuento.value) || 0;
      const total = Math.round((f.tipo_descuento.value === "porcentaje" ? bruto * (1 - Math.min(d, 100) / 100) : Math.max(0, bruto - d)) * 100) / 100;
      const payload = {
        clienta_id: Number(f.clienta_id.value) || null, vendedora_id: Number(f.vendedora_id.value) || null,
        descuento: d, tipo_descuento: f.tipo_descuento.value, observaciones: f.observaciones.value.trim(),
        cita_id: cita?.origen === "olivia" ? cita.id : null,
        lineas: lineas.map((l) => ({ servicio_id: l.servicio_id || null, producto_id: l.producto_id || null, concepto: l.concepto,
          cantidad: l.cantidad || 1, precio: l.precio, descuento_pct: l.descuento_pct || 0, profesional_id: l.profesional_id,
          tipo: l.tipo || "", bono_servicios: l.bono_servicios || [], bono_caducidad: l.bono_caducidad || null, tarjeta: l.tarjeta || null,
          bono_servicio_id: l.bono_servicio_id || null })),
      };
      const volver = () => { cerrarNueva(); abrirNuevaVenta({ ...o, cita }); };
      await tkCobrar(payload, forma, total, caja, volver, () => { if (cita && (estado.vista === "agenda" || vistaDerecha() === "agenda")) cargarAgenda(); });
      return;
    }
    try {
      const r = await api("/ventas-olivia", { method: "POST", body: JSON.stringify({
        clienta_id: Number(f.clienta_id.value) || null, fecha: f.fecha.value || null, vendedora_id: Number(f.vendedora_id.value) || null,
        forma_pago: forma, descuento: Number(f.descuento.value) || 0, tipo_descuento: f.tipo_descuento.value,
        observaciones: f.observaciones.value.trim(), cita_id: cita?.origen === "olivia" ? cita.id : null,
        lineas: lineas.map((l) => ({ servicio_id: l.servicio_id || null, producto_id: l.producto_id || null, concepto: l.concepto,
          cantidad: l.cantidad || 1, precio: l.precio, descuento_pct: l.descuento_pct || 0, profesional_id: l.profesional_id,
          bono_servicio_id: l.bono_servicio_id || null })),
      }) });
      caja.innerHTML = `<div class="ag-cita-tarjeta tarjeta"><header><h3>${soloBono ? "Sesión de bono descontada" : "Venta registrada en OlivIA"}</h3></header>
        <p><b>${esc(r.ticket)}</b> · ${euros(r.total)} · ${esc(r.forma_pago)}</p>
        <p class="nota">${soloBono ? "Se ha restado del bono y queda apuntada en «Ver sesiones» de la ficha. Si en Koibox también se gasta, no la descuentes dos veces."
          : "No es un ticket: cóbrala y emite el ticket en Koibox."}</p>
        <footer><span></span><button type="button" class="nv-cerrar">Cerrar</button></footer></div>`;
      $(".nv-cerrar", caja).addEventListener("click", () => {
        cerrarNueva();
        if (cita && (estado.vista === "agenda" || vistaDerecha() === "agenda")) cargarAgenda();
      });
    } catch (err) { $(".nv-error", f).textContent = err.message; }
  };
  $$("[data-pago]", f).forEach((b) => b.addEventListener("click", () => registrar(b.dataset.pago)));
  $(".nv-otros", f).addEventListener("change", (e) => { if (e.target.value) registrar(e.target.value); e.target.value = ""; });
  $(".nv-usar-bono", f).addEventListener("click", () => registrar("Bono"));
  f.clienta_id.addEventListener("change", cargarBonos);
  f.clienta_id.addEventListener("change", cargarBienvenida);
  f.addEventListener("submit", (e) => e.preventDefault());
  $$(".nv-cerrar", f).forEach((b) => b.addEventListener("click", cerrarNueva));
  pintarLineas();
  pintarCatalogo();
  if (f.clienta_id.value) { cargarBonos(); cargarBienvenida(); }
}
