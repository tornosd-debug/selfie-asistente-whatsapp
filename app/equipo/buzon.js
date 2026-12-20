// Buzón de documentos (solo administración): sueltas facturas, nóminas o partes de baja (fotos o PDF) y OlivIA los
// clasifica, los envía a donde toca (inventario, gastos, perfil de la trabajadora) y los archiva por trimestre.
// Usa las utilidades de app.js y modulos.js ($, $$, esc, api, API, estado, irA, fechaCorta) y reducirFoto de facturas.js.
(function () {
  "use strict";
  const bz = { docs: [], subiendo: false };
  const TIPOS = { factura_proveedor: "Factura de proveedor", factura_gasto: "Gasto", nomina: "Nómina", parte_baja: "Parte de baja",
    parte_alta: "Parte de alta", otro_personal: "Documento de personal", otro: "Sin clasificar" };
  const admin = () => estado.yo && tienePermiso("documentos_ver");

  const nav = $(".barra nav");
  const boton = document.createElement("button");
  boton.dataset.vista = "buzon";
  boton.textContent = "Buzón";
  boton.hidden = true;
  boton.addEventListener("click", () => irA("buzon"));
  nav.insertBefore(boton, $("#nav-equipo"));
  const sincronizar = () => { boton.hidden = !admin(); };
  new MutationObserver(sincronizar).observe($("#quien"), { childList: true, characterData: true, subtree: true });
  sincronizar();

  $("#app").insertAdjacentHTML("beforeend", `<section id="vista-buzon" class="vista modulo buzon" hidden><div id="buzon-caja"></div></section>`);
  CARGAR_VISTA.buzon = () => pintar();

  // Llegan archivos desde «Compartir» del móvil: se entra al Buzón en cuanto hay sesión y se suben
  if (new URLSearchParams(location.search).get("compartido")) {
    bz.compartido = true;
    history.replaceState(null, "", location.pathname);
    const espera = setInterval(() => { if (admin()) { clearInterval(espera); irA("buzon"); } }, 300);
    setTimeout(() => clearInterval(espera), 20000);
  }
  async function recogerCompartidos() {
    bz.compartido = false;
    const c = await caches.open("olivia-compartido");
    const archivos = [];
    for (const k of await c.keys()) {
      const r = await c.match(k);
      archivos.push(new File([await r.blob()], decodeURIComponent(r.headers.get("X-Nombre") || "documento"), { type: r.headers.get("Content-Type") || "" }));
      await c.delete(k);
    }
    if (archivos.length) subir(archivos);
  }

  const pase = () => { const p = localStorage.getItem("pase"); return p ? { Authorization: `Bearer ${p}` } : {}; };

  async function pintar() {
    const caja = $("#buzon-caja");
    if (!admin()) { caja.innerHTML = `<p class="error">Solo administración.</p>`; return; }
    if (!caja.querySelector("#bz-zona")) {
      caja.innerHTML = `
        <h2>Buzón de documentos</h2>
        <p class="nota">Suelta aquí facturas, nóminas, partes de baja… (PDF o foto). OlivIA lee qué es y lo manda a su sitio: las facturas de producto al inventario (las revisas antes de confirmar), los gastos a Caja, y las nóminas y bajas al perfil cifrado de cada trabajadora. El original se archiva renombrado en su carpeta del trimestre.</p>
        <label id="bz-zona" class="bz-zona" tabindex="0">
          <b>Arrastra los archivos aquí</b><span>o pulsa para elegirlos (se pueden subir varios a la vez)</span>
          <input type="file" id="bz-archivos" accept="application/pdf,image/*" multiple hidden>
        </label>
        <label class="bz-foto secundario boton">📷 Hacer foto con el móvil
          <input type="file" id="bz-camara" accept="image/*" capture="environment" hidden>
        </label>
        <ul id="bz-progreso" class="bz-progreso"></ul>
        <div class="tarjeta bz-carpeta">
          <b>Guardar en una carpeta de mi ordenador</b>
          <p class="nota">Elige una carpeta y OlivIA copia ahí los archivos ya clasificados y renombrados, en sus carpetas (2026/T4/Gastos, 2026/T4/Productos, 2026/Laboral, 2026/Otros). Solo copia los que aún no están. Funciona en Chrome o Edge desde el ordenador.</p>
          <label class="bz-check"><input type="checkbox" id="bz-con-laboral"> Incluir Laboral (nóminas y bajas: datos de salud, quedarán sin cifrar en tu ordenador)</label>
          <button id="bz-guardar">Elegir carpeta y guardar</button>
          <p class="nota" id="bz-guardar-estado" role="status"></p>
        </div>
        <div class="tarjeta" id="bz-dropbox"></div>
        <div id="bz-lista"></div>
        <details class="tarjeta"><summary>Carpeta del ordenador que se sube sola</summary>
          <p class="nota">Si prefieres una carpeta tipo Dropbox en tu ordenador: el script <code>scripts/buzon_carpeta.py</code> del repositorio vigila una carpeta, sube cada archivo nuevo aquí y baja los ya clasificados y renombrados como ficheros normales, en sus carpetas (Archivo/2026/T4/Gastos…). Se ejecuta con Python 3 y no necesita instalar nada. Instrucciones en <code>docs/buzon.md</code>.</p></details>`;
      $("#bz-guardar").addEventListener("click", guardarEnCarpeta);
      const zona = $("#bz-zona"), entrada = $("#bz-archivos");
      entrada.addEventListener("change", () => { subir([...entrada.files]); entrada.value = ""; });
      const camara = $("#bz-camara");
      camara.addEventListener("change", () => { subir([...camara.files]); camara.value = ""; });
      zona.addEventListener("dragover", (e) => { e.preventDefault(); zona.classList.add("sobre"); });
      zona.addEventListener("dragleave", () => zona.classList.remove("sobre"));
      zona.addEventListener("drop", (e) => { e.preventDefault(); zona.classList.remove("sobre"); subir([...e.dataTransfer.files]); });
    }
    pintarDropbox();
    await recargar();
    if (bz.compartido) recogerCompartidos();
  }

  // Dropbox: cuentas de ENTRADA (llegan los documentos) y de SALIDA (se guardan ya renombrados y archivados)
  async function pintarDropbox() {
    const caja = $("#bz-dropbox");
    if (!caja) return;
    let d;
    try { d = await api("/dropbox"); } catch (err) { caja.innerHTML = `<b>Dropbox</b><p class="error">${esc(err.message)}</p>`; return; }
    const NOMBRE = { escaneadas: "Escaneadas (facturas y gastos)", laboral: "Laboral (nóminas y bajas)", otras: "Otras" };
    const fila = (c) => `<li data-cuenta="${c.id}"><b>${c.rol === "entrada" ? "Entrada" : `Salida · ${NOMBRE[c.contenido] || c.contenido}`}</b> · ${esc(c.cuenta || "cuenta de Dropbox")} ·
      ${c.carpeta ? `carpeta <code>${esc(c.carpeta)}</code>${c.rol === "salida" ? ` · ${c.pendientes} por copiar` : ""}` : `<b>falta elegir la carpeta</b>`}
      <button type="button" class="secundario" data-carpeta="${c.id}">Elegir carpeta</button>
      ${c.rol === "salida" ? `<select data-otra-tipo="${c.id}"><option value="escaneadas">Escaneadas</option><option value="laboral">Laboral</option><option value="otras">Otras</option></select>
        <button type="button" class="enlace" data-otra="${c.id}">+ otra carpeta de salida con esta cuenta</button>` : ""}
      <button type="button" class="enlace" data-quitar="${c.id}">Desconectar</button>
      ${c.ultimo_error ? `<span class="error">${esc(c.ultimo_error)}</span>` : ""}
      <div class="bz-explorador" data-explorador="${c.id}" hidden></div></li>`;
    caja.innerHTML = `<b>Dropbox</b>
      <p class="nota"><b>Entrada</b>: carpeta de Dropbox donde ya llegan tus documentos; OlivIA los lee, los clasifica y los registra, y los aparta en la subcarpeta «Procesados» (no borra nada). <b>Salida</b>: carpetas donde OlivIA deja cada documento ya renombrado y archivado (2026/T4/Gastos…); nunca sobrescribe. Hay tres tipos: <b>Escaneadas</b> (facturas de producto y gastos), <b>Laboral</b> (nóminas y bajas: llevan datos de salud y en Dropbox quedan sin cifrar) y <b>Otras</b>. Se revisa cada 15 minutos aunque tengas el ordenador apagado. Entrada y salida deben ser carpetas distintas.</p>
      ${!d.configurada ? `<p class="error">Falta crear la app de Dropbox y poner DROPBOX_APP_KEY y DROPBOX_APP_SECRET en Railway (Redirect URI: <code>${esc(d.redirect_uri)}</code>).</p>`
        : !d.cifrado ? `<p class="error">Falta NUCLEO_CLAVE_CIFRADO en el servidor.</p>` : ""}
      ${d.cuentas.length ? `<ul class="bz-cuentas">${d.cuentas.map(fila).join("")}</ul>` : `<p class="nota">Aún no hay cuentas conectadas.</p>`}
      <div class="fa-botones"><button type="button" id="bz-dbx-entrada" ${d.configurada && d.cifrado ? "" : "disabled"}>Conectar cuenta de entrada</button>
        <select id="bz-dbx-tipo"><option value="escaneadas">Escaneadas</option><option value="laboral">Laboral</option><option value="otras">Otras</option></select>
        <button type="button" id="bz-dbx-salida" class="secundario" ${d.configurada && d.cifrado ? "" : "disabled"}>Conectar cuenta de salida</button>
        ${d.cuentas.length ? `<button type="button" id="bz-dbx-ahora" class="secundario">Revisar ahora</button>` : ""}</div>
      <p class="nota" id="bz-dbx-estado" role="status"></p>`;
    const msg = (x) => { $("#bz-dbx-estado").textContent = x; };
    const conectar = async (rol, contenido) => {
      try { const r = await api("/dropbox/conectar", { method: "POST", body: JSON.stringify({ rol, contenido }) }); location.href = r.url; } catch (err) { msg(err.message); }
    };
    $("#bz-dbx-entrada").addEventListener("click", () => conectar("entrada", "escaneadas"));
    $("#bz-dbx-salida").addEventListener("click", () => conectar("salida", $("#bz-dbx-tipo").value));
    $$("[data-otra]", caja).forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/dropbox/${b.dataset.otra}/otra-salida`, { method: "POST", body: JSON.stringify({ contenido: caja.querySelector(`[data-otra-tipo="${b.dataset.otra}"]`).value }) }); pintarDropbox(); } catch (err) { msg(err.message); }
    }));
    const ahora = $("#bz-dbx-ahora");
    if (ahora) ahora.addEventListener("click", async () => {
      msg("Revisando…");
      try { const r = await api("/dropbox/sincronizar", { method: "POST" }); msg(`Hecho: ${r.entrada} documentos recogidos de la entrada, ${r.salida} copiados a la salida.`); await recargar(); pintarDropbox(); } catch (err) { msg(err.message); }
    });
    $$("[data-quitar]", caja).forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("¿Desconectar esta cuenta? No se toca nada de lo que ya está en Dropbox.")) return;
      try { await api(`/dropbox/${b.dataset.quitar}`, { method: "DELETE" }); pintarDropbox(); } catch (err) { msg(err.message); }
    }));
    $$("[data-carpeta]", caja).forEach((b) => b.addEventListener("click", () => explorar(b.dataset.carpeta, "", msg)));
  }

  // Elegir la carpeta entre las que ya existen en esa cuenta (o escribir la ruta)
  async function explorar(id, ruta, msg) {
    const caja = document.querySelector(`[data-explorador="${id}"]`);
    caja.hidden = false;
    caja.innerHTML = `<p class="nota">Cargando…</p>`;
    let d;
    try { d = await api(`/dropbox/${id}/carpetas?ruta=${encodeURIComponent(ruta)}`); } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    const sube = d.ruta.includes("/", 1) ? d.ruta.slice(0, d.ruta.lastIndexOf("/")) : "";
    caja.innerHTML = `<p class="nota">Estás en <code>${esc(d.ruta || "/")}</code></p>
      <ul>${d.ruta ? `<li><button type="button" class="enlace" data-ir="${esc(sube)}">⬆ Subir un nivel</button></li>` : ""}
      ${d.carpetas.map((c) => `<li><button type="button" class="enlace" data-ir="${esc(d.ruta + "/" + c)}">📁 ${esc(c)}</button></li>`).join("")}</ul>
      <label>O escribe la ruta <input data-ruta value="${esc(d.ruta)}" placeholder="/Mi Dropbox/Contabilidad"></label>
      <button type="button" data-usar>Usar esta carpeta</button>`;
    $$("[data-ir]", caja).forEach((b) => b.addEventListener("click", () => explorar(id, b.dataset.ir, msg)));
    caja.querySelector("[data-usar]").addEventListener("click", async () => {
      try { await api(`/dropbox/${id}/carpeta`, { method: "PUT", body: JSON.stringify({ carpeta: caja.querySelector("[data-ruta]").value }) }); pintarDropbox(); } catch (err) { msg(err.message); }
    });
  }

  async function recargar() {
    try { bz.docs = await api("/buzon"); } catch (err) { $("#bz-lista").innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    if (!estado.profesionales.length) await cargarProfesionales();
    lista();
  }

  async function subir(archivos) {
    if (bz.subiendo) return;
    bz.subiendo = true;
    const ul = $("#bz-progreso");
    for (const a of archivos) {
      const li = document.createElement("li");
      li.textContent = `${a.name}: leyendo…`;
      ul.prepend(li);
      try {
        const f = a.type.startsWith("image/") && a.size > 4.5 * 1048576 ? await reducirFoto(a) : a;
        const datos = new FormData();
        datos.append("archivo", f, a.name);
        const r = await fetch(`${API}/buzon/subir`, { method: "POST", body: datos, headers: pase() });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "No se pudo subir");
        const partes = j.documentos || [j];
        const pend = partes.filter((x) => x.estado !== "hecho" && !x.duplicado).length;
        li.textContent = j.documentos
          ? `${a.name}: ${j.paginas} páginas separadas en ${partes.length} documentos (${partes.map((x) => x.tipo_nombre).join(", ")})${pend ? `; ${pend} por revisar` : ""}`
          : j.duplicado ? `${a.name}: ya estaba en el buzón.` : `${a.name} → ${j.tipo_nombre}${j.estado === "hecho" ? "" : " (por revisar)"}`;
        li.className = pend ? "revisar" : "ok";
      } catch (err) { li.textContent = `${a.name}: ${err.message}`; li.className = "mal"; }
      await recargar();
    }
    bz.subiendo = false;
  }

  function accion(d) {
    const profs = estado.profesionales.filter((p) => p.activa !== false);
    const selProf = `<select data-prof>${`<option value="">¿De quién es?</option>` + profs.map((p) => `<option value="${p.id ?? p.profesional_id}">${esc(p.nombre)}</option>`).join("")}</select>`;
    if (d.estado === "hecho") return d.puede_deshacer ? `<button class="secundario" data-deshacer="${d.id}">Deshacer</button>` : "";
    if (d.factura_id) return `<button data-factura="${d.factura_id}">Revisar y confirmar</button>`;
    const esPers = ["nomina", "parte_baja", "parte_alta", "otro_personal"].includes(d.tipo);
    const tipos = `<select data-tipo>${Object.entries(TIPOS).map(([k, v]) => `<option value="${k}"${k === d.tipo ? " selected" : ""}>${v}</option>`).join("")}</select>`;
    return `<span class="bz-form" data-doc="${d.id}">${tipos}${esPers ? selProf : ""}
      ${d.tipo === "nomina" ? `<input type="month" data-mes aria-label="Mes de la nómina">` : ""}
      <button data-asignar="${d.id}">${d.tipo === "otro" ? "Archivar" : "Procesar"}</button></span>`;
  }

  function fila(d) {
    return `<li class="bz-doc ${d.estado}"><div><a href="#" data-abrir="${d.id}"><b>${esc(d.nombre)}</b></a>
      <small>${esc(d.tipo_nombre)}${d.trabajadora ? ` · ${esc(d.trabajadora)}` : ""}${d.emisor && !d.trabajadora ? ` · ${esc(d.emisor)}` : ""}</small>
      ${d.nota ? `<p class="nota">${esc(d.nota)}</p>` : ""}</div><div class="bz-acciones">${accion(d)}${d.estado !== "hecho" && !d.factura_id ? `<button class="secundario" data-borrar="${d.id}" aria-label="Quitar">✕</button>` : ""}</div></li>`;
  }

  function lista() {
    const caja = $("#bz-lista");
    const revisar = bz.docs.filter((d) => d.estado !== "hecho");
    const hechos = bz.docs.filter((d) => d.estado === "hecho");
    const carpetas = {};
    for (const d of hechos) (carpetas[d.ruta] ||= []).push(d);
    const trimestres = {}, anuales = {};
    for (const ruta of Object.keys(carpetas).sort().reverse()) {
      const partes = ruta.split("/");
      if (/^T\d$/.test(partes[1])) ((trimestres[`${partes[0]}/${partes[1]}`] ||= {})[partes.slice(2).join("/")] = carpetas[ruta]);
      else ((anuales[partes[0]] ||= {})[partes.slice(1).join("/")] = carpetas[ruta]);
    }
    const carpetasHtml = (cs) => Object.entries(cs).map(([carpeta, ds]) => `<h4>${esc(carpeta)} <small>(${ds.length})</small></h4><ul class="bz-ul">${ds.map(fila).join("")}</ul>`).join("");
    const primero = Object.keys(trimestres)[0];
    caja.innerHTML = `
      ${revisar.length ? `<h3>Por revisar (${revisar.length})</h3><ul class="bz-ul">${revisar.map(fila).join("")}</ul>` : ""}
      <h3>Archivo por trimestre <small class="nota">Gastos y Productos</small></h3>
      ${primero ? Object.entries(trimestres).map(([tri, cs]) => {
        const [anio, t] = tri.split("/");
        return `<details class="tarjeta" ${tri === primero ? "open" : ""}><summary><b>${anio} · ${t.replace("T", "Trimestre ")}</b></summary>
          <p class="bz-gasto" data-gasto="${anio}/${t.slice(1)}"></p>
          <p><button class="secundario" data-zip="${anio}/${t.slice(1)}">Descargar ZIP para la gestoría</button>
          <small class="nota">las facturas de producto también van en Gastos</small></p>${carpetasHtml(cs)}</details>`;
      }).join("") : `<p class="vacio">Todavía no hay documentos archivados.</p>`}
      <h3>Archivo anual <small class="nota">Laboral y Otros</small></h3>
      ${Object.keys(anuales).length ? Object.entries(anuales).map(([anio, cs]) => `<details class="tarjeta"><summary><b>${anio}</b></summary>
          <p><button class="secundario" data-zip-anio="${anio}">Descargar ZIP del año</button> <small class="nota">sin nóminas ni bajas</small></p>${carpetasHtml(cs)}</details>`).join("")
        : `<p class="vacio">Sin documentos laborales ni otros.</p>`}`;
    enlazar(caja);
  }

  // Escribe los archivos archivados en una carpeta real del ordenador (File System Access API: Chrome/Edge de escritorio)
  async function guardarEnCarpeta() {
    const estadoEl = $("#bz-guardar-estado");
    if (!window.showDirectoryPicker) { estadoEl.textContent = "Este navegador no puede escribir en carpetas: usa Chrome o Edge en el ordenador."; return; }
    let raiz;
    try { raiz = await window.showDirectoryPicker({ mode: "readwrite" }); } catch { return; }  // cancelado
    const conLaboral = $("#bz-con-laboral").checked;
    const docs = bz.docs.filter((d) => d.estado === "hecho" && (conLaboral || !/(^|\/)Laboral(\/|$)/.test(d.ruta)));
    let nuevos = 0, ya = 0, fallos = 0;
    $("#bz-guardar").disabled = true;
    for (const d of docs) {
      try {
        let dir = raiz;
        for (const parte of d.ruta.split("/")) dir = await dir.getDirectoryHandle(parte, { create: true });
        try { await dir.getFileHandle(d.nombre); ya++; continue; } catch (e) { if (e.name !== "NotFoundError") throw e; }
        estadoEl.textContent = `Guardando ${nuevos + ya + fallos + 1} de ${docs.length}…`;
        const r = await fetch(`${API}/buzon/${d.id}/archivo`, { headers: pase() });
        if (!r.ok) throw new Error(String(r.status));
        const f = await (await dir.getFileHandle(d.nombre, { create: true })).createWritable();
        await f.write(await r.blob());
        await f.close();
        nuevos++;
      } catch { fallos++; }
    }
    $("#bz-guardar").disabled = false;
    estadoEl.textContent = `Hecho: ${nuevos} archivos nuevos guardados en «${raiz.name}», ${ya} ya estaban${fallos ? `, ${fallos} no se pudieron guardar` : ""}.`;
  }

  async function abrirArchivo(id) {
    const r = await fetch(`${API}/buzon/${id}/archivo`, { headers: pase() });
    if (!r.ok) { alert("No se pudo abrir el archivo"); return; }
    const url = URL.createObjectURL(await r.blob());
    window.open(url, "_blank");
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  function enlazar(caja) {
    $$("[data-abrir]", caja).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); abrirArchivo(a.dataset.abrir); }));
    $$("[data-factura]", caja).forEach((b) => b.addEventListener("click", async () => {
      // El escáner de facturas vive en Catálogo › Productos: hay que estar en esa pestaña o se cierra solo
      mod.pestana = "productos";
      $$("#vista-catalogo [data-pestana]").forEach((x) => x.classList.toggle("activa", x.dataset.pestana === "productos"));
      irA("catalogo");
      await new Promise((r) => setTimeout(r, 400));
      await abrirFacturas();
      await abrirFactura(Number(b.dataset.factura));
    }));
    $$("[data-deshacer]", caja).forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("¿Deshacer este gasto? Dejará de sumar en Caja.")) return;
      try { await api(`/buzon/${b.dataset.deshacer}/deshacer`, { method: "POST" }); } catch (err) { alert(err.message); }
      recargar();
    }));
    $$("[data-borrar]", caja).forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/buzon/${b.dataset.borrar}`, { method: "DELETE" }); } catch (err) { alert(err.message); }
      recargar();
    }));
    $$("[data-asignar]", caja).forEach((b) => b.addEventListener("click", async () => {
      const f = b.closest("[data-doc]");
      const cuerpo = { tipo: $("[data-tipo]", f).value };
      const p = $("[data-prof]", f), m = $("[data-mes]", f);
      if (p && p.value) cuerpo.profesional_id = Number(p.value);
      if (m && m.value) cuerpo.mes = m.value;
      b.disabled = true;
      try { await api(`/buzon/${b.dataset.asignar}/asignar`, { method: "POST", body: JSON.stringify(cuerpo) }); } catch (err) { alert(err.message); }
      recargar();
    }));
    $$("[data-tipo]", caja).forEach((s) => s.addEventListener("change", () => {
      const d = bz.docs.find((x) => x.id === Number(s.closest("[data-doc]").dataset.doc));
      if (d) { d.tipo = s.value; lista(); }
    }));
    $$("[data-gasto]", caja).forEach(async (p) => {
      try {
        const [a, tr] = p.dataset.gasto.split("/");
        const g = await api(`/buzon/gastos/${a}/${tr}`);
        p.innerHTML = g.total ? `Gastos del trimestre (sin IVA, productos incluidos): <b>${euros(g.total)}</b> · productos ${euros(g.productos)}` : "";
      } catch { p.textContent = ""; }
    });
    const bajar = async (ruta, nombre) => {
      const r = await fetch(`${API}${ruta}`, { headers: pase() });
      if (!r.ok) { alert("No hay documentos para descargar"); return; }
      const enlace = document.createElement("a");
      enlace.href = URL.createObjectURL(await r.blob());
      enlace.download = nombre;
      enlace.click();
    };
    $$("[data-zip]", caja).forEach((b) => b.addEventListener("click", () => {
      const [a, t] = b.dataset.zip.split("/");
      bajar(`/buzon/trimestre/${a}/${t}.zip`, `documentos-${a}-T${t}.zip`);
    }));
    $$("[data-zip-anio]", caja).forEach((b) => b.addEventListener("click", () => bajar(`/buzon/anio/${b.dataset.zipAnio}.zip`, `documentos-${b.dataset.zipAnio}.zip`)));
  }
})();
