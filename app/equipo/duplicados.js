// Duplicados y vínculos entre clientes. Nada se une solo: el sistema deja todo prefijado y alguien del equipo lo confirma.
// Unir es reversible (la ficha unida queda oculta con sus datos originales). La IA solo da una segunda opinión.

const dup = { nivel: "fuerte", pagina: 1, datos: null };
const NIVELES = { fuerte: "Seguras", dudosa: "Dudosas", vinculo: "Posible familia" };
let TIPOS_VINCULO = [];

(function prepararDuplicados() {
  const barra = $(".cl-barra");
  barra.insertAdjacentHTML("beforeend", `<button type="button" id="cl-duplicados-abrir" class="secundario">Duplicados</button>`);
  $("#cl-duplicados-abrir").addEventListener("click", abrirDuplicados);
  $("#cl-lista").insertAdjacentHTML("afterend", `<div id="cl-duplicados" class="dup" hidden>
      <div class="cl-barra"><button type="button" id="dup-volver" class="secundario">‹ Clientes</button>
        <h2>Fichas duplicadas y familias</h2>
        <button type="button" id="dup-historial-abrir" class="secundario">Uniones hechas</button></div>
      <p class="nota dup-ayuda">Email igual o mismo nombre con misma fecha de nacimiento: seguras. Un teléfono compartido no basta
        (suele ser de una familia) y el nombre solo nunca une. Todo viene prefijado: revísalo y confirma.</p>
      <nav class="cl-pestanas" id="dup-niveles"></nav>
      <div id="dup-lista"></div>
      <div class="cl-paginas"><button type="button" id="dup-ant" class="secundario">‹ Anterior</button> <span id="dup-pagina"></span> <button type="button" id="dup-sig" class="secundario">Siguiente ›</button></div>
      <div id="dup-historial" hidden></div>
    </div>`);
  $("#dup-volver").addEventListener("click", () => { $("#cl-duplicados").hidden = true; $("#cl-lista").hidden = false; });
  $("#dup-historial-abrir").addEventListener("click", () => {
    const h = $("#dup-historial");
    h.hidden = !h.hidden;
    if (!h.hidden) cargarUniones();
  });
  $("#dup-ant").addEventListener("click", () => { if (dup.pagina > 1) { dup.pagina--; cargarDuplicados(); } });
  $("#dup-sig").addEventListener("click", () => {
    if (dup.datos && dup.pagina * dup.datos.por_pagina < dup.datos.total) { dup.pagina++; cargarDuplicados(); }
  });
  $("#dup-niveles").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-nivel]");
    if (!b) return;
    dup.nivel = b.dataset.nivel;
    dup.pagina = 1;
    cargarDuplicados();
  });
  // Pestaña Vinculados en la ficha
  $("#cl-pestanas").insertAdjacentHTML("beforeend", `<button type="button" data-pestana="vinculos">Vinculados</button>`);
  $("#cl-ficha .cl-panel[data-panel=ventas]").insertAdjacentHTML("afterend", `<div class="cl-panel" data-panel="vinculos" hidden></div>`);
  $("#cl-pestanas [data-pestana=vinculos]").addEventListener("click", () => pestanaClienta("vinculos"));
})();

function abrirDuplicados() {
  $("#cl-lista").hidden = true;
  $("#cl-ficha").hidden = true;
  $("#cl-duplicados").hidden = false;
  dup.pagina = 1;
  cargarDuplicados();
}

function textoNivelVacio() {
  return { fuerte: "No hay duplicados seguros pendientes.", dudosa: "No hay casos dudosos pendientes.",
    vinculo: "No hay teléfonos compartidos sin vincular." }[dup.nivel];
}

async function cargarDuplicados() {
  const lista = $("#dup-lista");
  lista.innerHTML = `<p class="nota">Buscando…</p>`;
  try {
    const d = await api(`/duplicados?nivel=${dup.nivel}&pagina=${dup.pagina}`);
    dup.datos = d;
    $("#dup-niveles").innerHTML = Object.entries(NIVELES).map(([k, t]) =>
      `<button type="button" data-nivel="${k}" class="${k === dup.nivel ? "activa" : ""}">${t} (${d.cuentas[k]})</button>`).join("");
    $("#dup-pagina").textContent = d.total ? `Página ${dup.pagina} de ${Math.ceil(d.total / d.por_pagina)}` : "";
    lista.innerHTML = d.propuestas.length ? "" : `<p class="nota">${textoNivelVacio()}</p>`;
    if (d.grupos_omitidos) lista.insertAdjacentHTML("beforeend", `<p class="nota">${d.grupos_omitidos} grupo(s) con demasiadas fichas en el mismo dato (probablemente un teléfono o email de la tienda) no se proponen.</p>`);
    d.propuestas.forEach((p) => lista.appendChild(tarjetaDuplicado(p)));
  } catch (e) { lista.innerHTML = `<p class="nota error">${esc(e.message)}</p>`; }
}

function columnaFicha(f, principal, nombreRadio, sinRadio) {
  const dato = (t, v) => (v ? `<div><span>${t}</span> ${esc(v)}</div>` : `<div class="vacio"><span>${t}</span> —</div>`);
  return `<label class="dup-ficha"><span class="dup-titulo">${sinRadio ? "" : `<input type="radio" name="${nombreRadio}" value="${f.id}" ${principal === f.id ? "checked" : ""}>`}
    <strong>${esc(f.nombre)}</strong>${sinRadio ? "" : " <small>(se queda como principal)</small>"}</span>
    ${dato("Móvil", f.movil || f.fijo)}${dato("Email", f.email)}${dato("Nacimiento", f.fecha_nacimiento)}${dato("Código", f.codigo)}${dato("Última visita", fechaCorta(f.ultima_visita))}
    <div class="dup-cifras">${f.citas} citas · ${f.ventas} ventas · ${f.bonos} bonos · ${f.consentimientos} consentimientos</div>
    <a href="#" class="dup-abrir" data-id="${f.id}">Abrir ficha</a>
    <button type="button" class="secundario dup-no-activa" data-id="${f.id}">Poner no activa</button></label>`;
}

function fechaCorta(iso) {
  return iso ? iso.slice(0, 10).split("-").reverse().join("/") : "";
}

// Aparta a la clienta de búsquedas, duplicados, familias y cifras (se puede volver a activar desde su ficha)
async function ponerNoActiva(id, nombre) {
  if (!confirm(`«${nombre}» pasará a no activa: dejará de salir en búsquedas, duplicados, familias y cifras. Solo se ve en Clientes con el filtro «No activas», y allí se puede volver a activar.`)) return false;
  try { await api(`/clientas/${id}/no-activa`, { method: "POST" }); return true; }
  catch (e) { alert(e.message); return false; }
}

function tarjetaDuplicado(p) {
  const el = document.createElement("article");
  el.className = `dup-tarjeta dup-${p.nivel}`;
  const nombre = `p${p.a.id}-${p.b.id}`;
  const esFamilia = p.nivel === "vinculo";
  el.innerHTML = `<div class="dup-motivos">${p.motivos.map((m) => `<span>${esc(m)}</span>`).join("")}</div>
    <div class="dup-cols">${columnaFicha(p.a, p.principal_sugerida, nombre, esFamilia)}${columnaFicha(p.b, p.principal_sugerida, nombre, esFamilia)}</div>
    ${p.parentesco ? `<p class="dup-parentesco">Sugerencia: <strong>${esc(p.parentesco.texto)}</strong> (${esc(p.parentesco.pistas.join(", "))}). Solo una pista: confírmalo tú.</p>` : ""}
    <div class="dup-ia" hidden></div>
    <div class="dup-acciones">
      ${esFamilia ? "" : `<button type="button" class="dup-unir">Unir (queda la marcada)…</button>`}
      <button type="button" class="secundario dup-familia">Es familia…</button>
      <button type="button" class="secundario dup-no">${esFamilia ? "Ignorar" : "No es la misma"}</button>
      ${p.nivel === "dudosa" ? `<button type="button" class="secundario dup-ia-boton">Segunda opinión (IA)</button>` : ""}
    </div><div class="dup-form" hidden></div>`;
  $$(".dup-abrir", el).forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    $("#cl-duplicados").hidden = true;
    abrirFichaClienta(Number(a.dataset.id));
  }));
  const quitar = () => { el.remove(); dup.datos.cuentas[p.nivel]--; cargarDuplicadosSiVacio(); };
  $$(".dup-no-activa", el).forEach((b) => b.addEventListener("click", async (ev) => {
    ev.preventDefault();
    const f = Number(b.dataset.id) === p.a.id ? p.a : p.b;
    if (await ponerNoActiva(f.id, f.nombre)) { quitar(); cargarDuplicados(); }
  }));
  const unirBoton = $(".dup-unir", el);
  if (unirBoton) {
    unirBoton.addEventListener("click", () => formularioUnion(el, p, nombre, quitar));
    // Si cambia cuál es la principal con el formulario abierto, se recalcula lo propuesto
    $$("input[type=radio]", el).forEach((r) => r.addEventListener("change", () => {
      const caja = $(".dup-form", el);
      if (!caja.hidden && caja.dataset.tipo === "union") { caja.hidden = true; formularioUnion(el, p, nombre, quitar); }
    }));
  }
  $(".dup-no", el).addEventListener("click", async () => {
    try {
      await api("/duplicados/no-es-la-misma", { method: "POST", body: JSON.stringify({ a_id: p.a.id, b_id: p.b.id }) });
      quitar();
    } catch (e) { alert(e.message); }
  });
  $(".dup-familia", el).addEventListener("click", () => formularioFamilia(el, p, quitar));
  const ia = $(".dup-ia-boton", el);
  if (ia) ia.addEventListener("click", async () => {
    const caja = $(".dup-ia", el);
    caja.hidden = false;
    caja.textContent = "Consultando…";
    try {
      const r = await api(`/duplicados/${p.a.id}/${p.b.id}/ia`);
      const t = { misma: "Parece la misma persona", familia: "Parece familia", distintas: "Parecen personas distintas", no_se: "No lo tiene claro" }[r.veredicto];
      caja.innerHTML = `<strong>IA: ${t}.</strong> ${esc(r.razon)} <small>(solo opinión: decide el equipo)</small>`;
    } catch (e) { caja.textContent = e.message; }
  });
  return el;
}

// Lo que propone la regla para la ficha final: la principal manda, los huecos se rellenan con la otra,
// y un móvil distinto pasa a teléfono secundario (campo «fijo»). Todo se puede editar antes de confirmar.
function propuestaUnion(prin, otra) {
  const v = (x) => (x == null ? "" : String(x));
  const d = {
    nombre: v(prin.nombre_pila) || v(otra.nombre_pila), apellido1: v(prin.apellido1) || v(otra.apellido1),
    apellido2: v(prin.apellido2) || v(otra.apellido2), movil: v(prin.movil) || v(otra.movil),
    fijo: v(prin.fijo) || v(otra.fijo), email: v(prin.email) || v(otra.email),
    fecha_nacimiento: v(prin.fecha_nacimiento) || v(otra.fecha_nacimiento),
  };
  const digitos = (s) => s.replace(/\D/g, "").slice(-9);
  if (v(prin.movil) && v(otra.movil) && digitos(prin.movil) !== digitos(otra.movil) && !d.fijo) d.fijo = otra.movil;
  return d;
}

const CAMPOS_UNION = [["nombre", "Nombre"], ["apellido1", "Primer apellido"], ["apellido2", "Segundo apellido"],
  ["movil", "Móvil"], ["fijo", "Teléfono secundario"], ["email", "Email"], ["fecha_nacimiento", "Nacimiento"]];

function formularioUnion(el, p, nombreRadio, quitar) {
  const caja = $(".dup-form", el);
  if (!caja.hidden && caja.dataset.tipo === "union") { caja.hidden = true; return; }
  const principal = Number($(`input[name="${nombreRadio}"]:checked`, el).value);
  const prin = principal === p.a.id ? p.a : p.b;
  const otra = principal === p.a.id ? p.b : p.a;
  const d = propuestaUnion(prin, otra);
  caja.dataset.tipo = "union";
  caja.innerHTML = `<p class="nota">Así quedará la ficha final de <strong>${esc(prin.nombre)}</strong> (con lo que propone la regla ya puesto).
      Cámbialo si hace falta; el historial de la otra ficha pasa a esta y se puede deshacer en «Uniones hechas».</p>
    ${CAMPOS_UNION.map(([k, t]) => `<label>${t} <input data-campo="${k}" ${k === "fecha_nacimiento" ? 'type="date"' : k === "email" ? 'type="email"' : ""} value="${esc(d[k])}" maxlength="200"></label>`).join("")}
    <button type="button" class="dup-confirmar">Confirmar unión</button>`;
  caja.hidden = false;
  $(".dup-confirmar", caja).addEventListener("click", async () => {
    const datos = {};
    $$("input[data-campo]", caja).forEach((i) => { datos[i.dataset.campo] = i.value.trim(); });
    try {
      await api("/duplicados/unir", { method: "POST", body: JSON.stringify({ principal_id: prin.id, absorbida_id: otra.id, motivo: p.motivos.join(", "), datos }) });
      quitar();
    } catch (e) { alert(e.message); }
  });
}

async function cargarDuplicadosSiVacio() {
  if (!$("#dup-lista .dup-tarjeta")) cargarDuplicados();
}

function opcionesTipo(sel) {
  return TIPOS_VINCULO.map((t) => `<option value="${t.tipo}" ${t.tipo === sel ? "selected" : ""}>${esc(t.texto)}</option>`).join("");
}

async function asegurarTipos() {
  if (TIPOS_VINCULO.length) return;
  const d = await api(`/clientas/${cl.abierta || dup.datos.propuestas?.[0]?.a?.id || 1}/vinculos`).catch(() => null);
  TIPOS_VINCULO = d?.tipos || [];
}

async function formularioFamilia(el, p, hecho) {
  const caja = $(".dup-form", el);
  if (!caja.hidden) { caja.hidden = true; return; }
  await asegurarTipos();
  const s = p.parentesco;
  // Prefijado con la sugerencia: «el mayor es <tipo> del menor»; sin sugerencia, A es «otro familiar» de B
  const a = s ? (s.mayor_id === p.a.id ? p.a : p.b) : p.a;
  const b = a.id === p.a.id ? p.b : p.a;
  caja.innerHTML = `<strong>${esc(a.nombre)}</strong> es
    <select class="dup-tipo">${opcionesTipo(s ? s.tipo : "familiar")}</select> de <strong>${esc(b.nombre)}</strong>
    <input class="dup-nota" placeholder="Nota (opcional)" maxlength="300">
    <button type="button" class="dup-crear">Crear vínculo</button>`;
  caja.hidden = false;
  $(".dup-crear", caja).addEventListener("click", async () => {
    try {
      await api(`/clientas/${a.id}/vinculos`, { method: "POST", body: JSON.stringify({ otra_id: b.id, tipo: $(".dup-tipo", caja).value, nota: $(".dup-nota", caja).value }) });
      if (p.nivel !== "vinculo") await api("/duplicados/no-es-la-misma", { method: "POST", body: JSON.stringify({ a_id: p.a.id, b_id: p.b.id }) });
      hecho();
    } catch (e) { alert(e.message); }
  });
}

async function cargarUniones() {
  const h = $("#dup-historial");
  h.innerHTML = `<p class="nota">Cargando…</p>`;
  const u = await api("/duplicados/uniones");
  h.innerHTML = `<h3>Uniones hechas</h3>` + (u.length ? "" : `<p class="nota">Todavía no se ha unido ninguna ficha.</p>`);
  u.forEach((x) => {
    const fila = document.createElement("div");
    fila.className = "dup-union" + (x.deshecha ? " deshecha" : "");
    const o = x.originales;
    fila.innerHTML = `<span><strong>${esc(x.absorbida.nombre || "?")}</strong> → ${esc(x.principal.nombre || "?")}
      <small>${esc(x.por)} · ${esc(x.creada.slice(0, 10))}${x.deshecha ? " · deshecha" : ""}</small>
      <small>Datos originales: ${esc([o.movil, o.email, o.fecha_nacimiento].filter(Boolean).join(" · ") || "—")}</small></span>`;
    if (!x.deshecha) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "secundario"; b.textContent = "Deshacer";
      b.addEventListener("click", async () => {
        if (!confirm("¿Deshacer esta unión? El historial vuelve a la ficha original.")) return;
        try { await api(`/duplicados/uniones/${x.id}/deshacer`, { method: "POST" }); cargarUniones(); cargarDuplicados(); }
        catch (e) { alert(e.message); }
      });
      fila.appendChild(b);
    }
    h.appendChild(fila);
  });
}

// --- Pestaña «Vinculados» de la ficha ----------------------------------------------------------------

async function cargarVinculos() {
  const caja = $('#cl-ficha [data-panel="vinculos"]');
  const id = cl.abierta;
  caja.innerHTML = `<p class="nota">Cargando…</p>`;
  try {
    const d = await api(`/clientas/${id}/vinculos`);
    if (cl.abierta !== id) return;
    TIPOS_VINCULO = d.tipos;
    caja.innerHTML = `<h3>Vinculados</h3>` + (d.vinculos.length ? `<ul class="vin-lista"></ul>` : `<p class="nota">Sin vínculos.</p>`) +
      (d.sugeridas.length ? `<h4>Podrían ser familia (mismo teléfono o email)</h4><ul class="vin-sug"></ul>` : "") +
      `<form class="vin-nuevo"><input type="search" placeholder="Buscar cliente para vincular…" class="vin-q">
        <select class="vin-res"></select> es <select class="vin-tipo">${opcionesTipo("familiar")}</select> de esta clienta
        <input class="vin-nota" placeholder="Nota (opcional)" maxlength="300"><button type="submit">Vincular</button></form>`;
    d.vinculos.forEach((v) => {
      const li = document.createElement("li");
      li.innerHTML = `<strong>${esc(v.texto)}:</strong> <a href="#" data-id="${v.otra_id}">${esc(v.otra)}</a> ${v.movil ? `<small>${esc(v.movil)}</small>` : ""}
        <small>Última visita: ${esc(fechaCorta(v.ultima_visita) || "—")}</small>
        ${v.nota ? `<small>— ${esc(v.nota)}</small>` : ""} <button type="button" class="secundario vin-borrar">Quitar</button>
        <button type="button" class="secundario vin-no-activa">Poner no activa</button>`;
      $(".vin-no-activa", li).addEventListener("click", async () => { if (await ponerNoActiva(v.otra_id, v.otra)) cargarVinculos(); });
      $("a", li).addEventListener("click", (e) => { e.preventDefault(); abrirFichaClienta(v.otra_id); });
      $(".vin-borrar", li).addEventListener("click", async () => {
        if (!confirm("¿Quitar este vínculo?")) return;
        await api(`/vinculos/${v.id}`, { method: "DELETE" });
        cargarVinculos();
      });
      $(".vin-lista", caja).appendChild(li);
    });
    d.sugeridas.forEach((o) => {
      const li = document.createElement("li");
      const s = o.parentesco;
      // «o es <tipo> de esta clienta»: si la sugerencia dice que la otra es la mayor, es madre/padre de esta
      const tipoPara = s ? (s.mayor_id === o.id ? s.tipo : ({ progenitor: "hijo", abuelo: "nieto" }[s.tipo] || s.tipo)) : "familiar";
      li.innerHTML = `<a href="#">${esc(o.nombre)}</a> <small>${esc(o.motivo)}</small> <small>Última visita: ${esc(fechaCorta(o.ultima_visita) || "—")}</small>
        ${s ? `<em>${esc(s.texto)} (${esc(s.pistas.join(", "))})</em>` : ""}
        <select>${opcionesTipo(tipoPara)}</select> <button type="button" class="vin-confirmar">Confirmar vínculo</button>
        <button type="button" class="secundario vin-no-activa">Poner no activa</button>`;
      $(".vin-no-activa", li).addEventListener("click", async () => { if (await ponerNoActiva(o.id, o.nombre)) cargarVinculos(); });
      $("a", li).addEventListener("click", (e) => { e.preventDefault(); abrirFichaClienta(o.id); });
      $(".vin-confirmar", li).addEventListener("click", async () => {
        try {
          await api(`/clientas/${o.id}/vinculos`, { method: "POST", body: JSON.stringify({ otra_id: id, tipo: $("select", li).value }) });
          cargarVinculos();
        } catch (e) { alert(e.message); }
      });
      $(".vin-sug", caja).appendChild(li);
    });
    let espera;
    $(".vin-q", caja).addEventListener("input", (ev) => {
      clearTimeout(espera);
      espera = setTimeout(async () => {
        const q = ev.target.value.trim();
        if (q.length < 2) return;
        const r = await api(`/clientas?q=${encodeURIComponent(q)}`);
        $(".vin-res", caja).innerHTML = r.filter((c) => c.id !== id).map((c) =>
          `<option value="${c.id}">${esc([c.nombre, c.apellido1, c.apellido2].filter(Boolean).join(" "))}${c.movil ? " · " + esc(c.movil) : ""}</option>`).join("");
      }, 300);
    });
    $(".vin-nuevo", caja).addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const otra = Number($(".vin-res", caja).value);
      if (!otra) return alert("Busca y elige primero a quién vincular");
      try {
        // «<elegida> es <tipo> de esta clienta»
        await api(`/clientas/${otra}/vinculos`, { method: "POST", body: JSON.stringify({ otra_id: id, tipo: $(".vin-tipo", caja).value, nota: $(".vin-nota", caja).value }) });
        cargarVinculos();
      } catch (e) { alert(e.message); }
    });
  } catch (e) { caja.innerHTML = `<p class="nota error">${esc(e.message)}</p>`; }
}
