// Perfil de cada trabajadora: vacaciones, asuntos propios, bajas, datos y documentos escaneados.
// Administración ve a todas; cada empleada solo su propio perfil. Los archivos se guardan cifrados en el servidor.
(function () {
  "use strict";
  const TIPOS_DOC = { baja: "Parte de baja", alta: "Parte de alta", justificante: "Justificante", nomina: "Nómina", contrato: "Contrato", otro: "Otro" };
  const TIPOS_AUS = { vacaciones: "Vacaciones", asuntos: "Asuntos propios", baja: "Baja", otro: "Ausente" };
  const per = { id: null, anio: new Date().getFullYear() };
  const admin = () => estado.yo && estado.yo.rol === "admin";
  const dia = (iso) => (iso ? new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" }) : "");
  const kb = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

  const nav = $(".barra nav");
  const boton = document.createElement("button");
  boton.dataset.vista = "personal";
  boton.hidden = true;
  boton.addEventListener("click", () => irA("personal"));
  nav.insertBefore(boton, $("#nav-equipo"));
  const sincronizar = () => {
    const y = estado.yo;
    boton.hidden = !y || !(y.rol === "admin" || y.profesional_id);
    boton.textContent = y && y.rol === "admin" ? "Personal" : "Mi perfil";
  };
  new MutationObserver(sincronizar).observe($("#quien"), { childList: true, characterData: true, subtree: true });
  sincronizar();

  $("#app").insertAdjacentHTML("beforeend", `<section id="vista-personal" class="vista modulo personal" hidden><div id="personal-caja"></div></section>`);
  CARGAR_VISTA.personal = () => {
    if (!admin() && estado.yo.profesional_id) per.id = estado.yo.profesional_id;
    return per.id ? perfil() : lista();
  };

  async function lista() {
    per.id = null;
    const caja = $("#personal-caja");
    let filas;
    try { filas = await api("/personal"); } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    caja.innerHTML = `
      <h2>Personal</h2>
      <p class="nota">Vacaciones, asuntos propios, bajas y documentos de cada trabajadora. Los días son naturales del año en curso.</p>
      <details class="tarjeta" id="pers-imp"><summary>Cargar datos desde un Excel</summary>
        <p class="nota">Columnas: Puesto, Nombre, Apellido, DNI, teléfono, F. Alta, F. Baja, correo, Número de cuenta, dirección, C. postal, ciudad, nacimiento. Primero se revisa a quién va cada fila y luego se guarda cifrado.</p>
        <input type="file" id="pers-imp-archivo" accept=".xlsx,.xlsm">
        <div id="pers-imp-res"></div><p class="error" id="pers-imp-error" role="alert"></p></details>
      <div class="pers-lista">${filas.map((f) => `
        <button type="button" class="tarjeta pers-tarjeta" data-prof="${f.profesional_id}">
          <b>${esc(f.nombre)}</b>
          <span>Vacaciones: ${f.vacaciones_usadas} de ${f.dias_vacaciones} días</span>
          <span>Asuntos propios: ${f.asuntos_usados} de ${f.dias_asuntos}</span>
          ${f.baja ? `<span class="pers-baja">Baja este año: ${f.baja} días</span>` : ""}
          <small class="nota">${f.documentos} documento${f.documentos === 1 ? "" : "s"}</small>
        </button>`).join("") || `<p class="nota">No hay trabajadoras activas.</p>`}</div>`;
    $$("[data-prof]", caja).forEach((b) => b.addEventListener("click", () => { per.id = +b.dataset.prof; perfil(); }));
    $("#pers-imp-archivo").addEventListener("change", importar);
  }

  async function importar(ev) {
    const err = $("#pers-imp-error"), res = $("#pers-imp-res");
    err.textContent = ""; res.innerHTML = "";
    const f = ev.target.files[0];
    if (!f) return;
    const pase = localStorage.getItem("pase");
    const cuerpo = new FormData();
    cuerpo.append("archivo", f);
    let r;
    try {
      const resp = await fetch(`${API}/personal/importar/leer`, { method: "POST", body: cuerpo, headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
      r = await resp.json();
      if (!resp.ok) throw new Error(typeof r.detail === "string" ? r.detail : `Error ${resp.status}`);
    } catch (e) { err.textContent = e.message; return; }
    res.innerHTML = `<table class="tabla"><thead><tr><th>Fila del Excel</th><th>Va al perfil de</th><th>Datos</th></tr></thead><tbody>${r.filas.map((x, i) => `
      <tr><td>${esc(x.nombre)}</td><td><select data-fila="${i}"><option value="">— no cargar —</option>${r.profesionales.map((p) => `<option value="${p.id}" ${p.id === x.profesional_id ? "selected" : ""}>${esc(p.nombre)}</option>`).join("")}</select></td>
      <td><small class="nota">${Object.entries(x.datos).filter(([, v]) => v).length} campos</small></td></tr>`).join("")}</tbody></table>
      <button type="button" id="pers-imp-ok">Guardar cifrado</button>`;
    $("#pers-imp-ok").addEventListener("click", async () => {
      const filas = $$("[data-fila]", res).filter((s) => s.value).map((s) => ({ profesional_id: +s.value, datos: r.filas[+s.dataset.fila].datos }));
      if (!filas.length) { err.textContent = "No has elegido a nadie."; return; }
      try { await api("/personal/importar", { method: "PUT", body: JSON.stringify(filas) }); res.innerHTML = `<p>Guardado el perfil de ${filas.length} trabajadoras.</p>`; }
      catch (e) { err.textContent = e.message; }
    });
  }

  async function perfil() {
    const caja = $("#personal-caja");
    let p;
    try { p = await api(`/personal/${per.id}?anio=${per.anio}`); } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    const d = p.datos || {};
    const campo = (k, nombre, tipo = "text") => `<label>${nombre} <input name="${k}" type="${tipo}" value="${esc(d[k] || "")}" ${p.es_admin ? "" : "readonly"} maxlength="120"></label>`;
    caja.innerHTML = `
      ${p.es_admin ? `<button type="button" class="secundario" id="pers-volver">← Todas</button>` : ""}
      <h2>${esc(p.nombre)}</h2>
      <div class="pers-anio"><button type="button" class="secundario" id="pers-ant">‹</button> <b>${p.anio}</b> <button type="button" class="secundario" id="pers-sig">›</button></div>
      <div class="pers-cifras">
        <div class="tarjeta"><b>${p.quedan_vacaciones}</b><span>días de vacaciones por coger<br><small class="nota">${p.usados.vacaciones} usados de ${p.dias_vacaciones}</small></span></div>
        <div class="tarjeta"><b>${p.quedan_asuntos}</b><span>asuntos propios por coger<br><small class="nota">${p.usados.asuntos} usados de ${p.dias_asuntos}</small></span></div>
        <div class="tarjeta"><b>${p.usados.baja}</b><span>días de baja<br><small class="nota">en ${p.anio}</small></span></div>
      </div>

      <h3>Ausencias</h3>
      <ul class="pers-ul">${p.ausencias.map((a) => `<li><span>${esc(TIPOS_AUS[a.tipo] || a.tipo)} · ${esc(dia(a.desde))}${a.desde === a.hasta ? "" : ` – ${esc(dia(a.hasta))}`}${a.nota ? ` · ${esc(a.nota)}` : ""} <small class="nota">(${a.dias} días en ${p.anio})</small></span>
        ${p.es_admin ? `<button type="button" class="secundario pequeno" data-quitar-aus="${a.id}">Quitar</button>` : ""}</li>`).join("") || `<li class="nota">Sin ausencias.</li>`}</ul>
      ${p.es_admin ? `<form id="pers-aus" class="pers-form">
        <label>Tipo <select name="tipo">${Object.entries(TIPOS_AUS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
        <label>Desde <input type="date" name="desde" required></label>
        <label>Hasta <input type="date" name="hasta" required></label>
        <label>Nota <input name="nota" maxlength="200"></label>
        <button type="submit">Añadir</button>
        <p class="error" id="pers-aus-error" role="alert"></p>
      </form>` : ""}

      <h3>Documentos</h3>
      <p class="nota">Se guardan cifrados. Solo ${p.es_admin ? "administración y la propia trabajadora los abren" : "tú y administración los abrís"}, y cada vez que se abre queda registrado.</p>
      <ul class="pers-ul">${p.documentos.map((x) => `<li><span><b>${esc(TIPOS_DOC[x.tipo] || x.tipo)}</b>${x.titulo ? ` · ${esc(x.titulo)}` : ""}${x.fecha ? ` · ${esc(dia(x.fecha))}` : ""} <small class="nota">${kb(x.bytes)} · subido por ${esc(x.subido_por)}</small></span>
        <span><button type="button" class="secundario pequeno" data-abrir="${x.id}">Abrir</button>
        ${p.es_admin ? `<button type="button" class="secundario pequeno" data-borrar="${x.id}">Borrar</button>` : ""}</span></li>`).join("") || `<li class="nota">Sin documentos.</li>`}</ul>
      ${p.es_admin ? (p.cifrado_listo ? `<form id="pers-doc" class="pers-form">
        <label>Tipo <select name="tipo">${Object.entries(TIPOS_DOC).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
        <label>Título <input name="titulo" maxlength="200" placeholder="opcional"></label>
        <label>Fecha <input type="date" name="fecha"></label>
        <label>Archivo (PDF o foto, hasta 15 MB) <input type="file" name="archivo" accept="application/pdf,image/jpeg,image/png,image/webp" required></label>
        <button type="submit">Subir</button>
        <p class="error" id="pers-doc-error" role="alert"></p>
      </form>` : `<p class="error">Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se pueden guardar documentos ni datos personales.</p>`) : ""}

      <h3>Datos y derechos</h3>
      <form id="pers-datos" class="pers-form">
        ${campo("puesto", "Puesto")} ${campo("nif", "NIF")} ${campo("telefono", "Teléfono", "tel")} ${campo("email", "Correo", "email")} ${campo("email2", "Otro correo", "email")}
        ${campo("fecha_nacimiento", "Nacimiento", "date")} ${campo("fecha_alta", "Alta en la empresa", "date")} ${campo("fecha_baja", "Baja en la empresa", "date")}
        ${campo("iban", "Cuenta (IBAN)")} ${campo("direccion", "Dirección")} ${campo("codigo_postal", "C. postal")} ${campo("ciudad", "Ciudad")} ${campo("contrato", "Contrato")}
        <label>Notas <textarea name="notas" rows="3" maxlength="2000" ${p.es_admin ? "" : "readonly"}>${esc(d.notas || "")}</textarea></label>
        ${p.es_admin ? `<label>Días de vacaciones al año <input type="number" name="dias_vacaciones" min="0" max="60" value="${p.dias_vacaciones}"></label>
        <label>Asuntos propios al año <input type="number" name="dias_asuntos" min="0" max="30" value="${p.dias_asuntos}"></label>
        <button type="submit">Guardar</button><span class="nota" id="pers-ok"></span>` : ""}
        <p class="error" id="pers-datos-error" role="alert"></p>
      </form>

      ${p.es_admin ? `<details id="pers-reg"><summary>Quién ha accedido a este perfil</summary><ul class="pers-ul" id="pers-accesos"></ul></details>` : ""}`;
    ligar(p);
  }

  function ligar(p) {
    const caja = $("#personal-caja");
    const volver = $("#pers-volver");
    if (volver) volver.addEventListener("click", lista);
    $("#pers-ant").addEventListener("click", () => { per.anio--; perfil(); });
    $("#pers-sig").addEventListener("click", () => { per.anio++; perfil(); });
    $$("[data-abrir]", caja).forEach((b) => b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        const pase = localStorage.getItem("pase");
        const r = await fetch(`${API}/personal/${p.profesional_id}/documentos/${b.dataset.abrir}`, { headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
        if (!r.ok) throw new Error(`Error ${r.status}`);
        const url = URL.createObjectURL(await r.blob());
        window.open(url, "_blank");
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      } catch (err) { alert(err.message); }
      b.disabled = false;
    }));
    $$("[data-borrar]", caja).forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("¿Borrar este documento? No se puede recuperar.")) return;
      try { await api(`/personal/${p.profesional_id}/documentos/${b.dataset.borrar}`, { method: "DELETE" }); perfil(); } catch (err) { alert(err.message); }
    }));
    $$("[data-quitar-aus]", caja).forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/ausencias/${b.dataset.quitarAus}`, { method: "DELETE" }); perfil(); } catch (err) { alert(err.message); }
    }));
    const fa = $("#pers-aus");
    if (fa) {
      const desde = $("[name=desde]", fa), hasta = $("[name=hasta]", fa);
      desde.addEventListener("change", () => { if (!hasta.value || hasta.value < desde.value) hasta.value = desde.value; });
      fa.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const f = new FormData(fa);
        try {
          const r = await api("/ausencias", { method: "POST", body: JSON.stringify({ profesional_id: p.profesional_id, desde: f.get("desde"), hasta: f.get("hasta"), tipo: f.get("tipo"), nota: f.get("nota") || "" }) });
          if (r.citas_afectadas) alert(`Ojo: tiene ${r.citas_afectadas} cita(s) en esas fechas. Hay que pasarlas a otra persona o avisar a la clienta.`);
          perfil();
        } catch (err) { $("#pers-aus-error").textContent = err.message; }
      });
    }
    const fd = $("#pers-doc");
    if (fd) fd.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const pase = localStorage.getItem("pase");
      const cuerpo = new FormData(fd);
      const bt = $("button[type=submit]", fd);
      bt.disabled = true;
      try {
        const r = await fetch(`${API}/personal/${p.profesional_id}/documentos`, { method: "POST", body: cuerpo, headers: pase ? { Authorization: `Bearer ${pase}` } : {} });
        if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(typeof j.detail === "string" ? j.detail : `Error ${r.status}`); }
        perfil();
      } catch (err) { $("#pers-doc-error").textContent = err.message; bt.disabled = false; }
    });
    const dt = $("#pers-datos");
    if (dt && p.es_admin) dt.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const f = new FormData(dt);
      const datos = {};
      ["puesto", "nif", "telefono", "email", "email2", "iban", "direccion", "codigo_postal", "ciudad", "fecha_nacimiento", "fecha_alta", "fecha_baja", "contrato", "notas"].forEach((k) => { datos[k] = f.get(k) || ""; });
      const cuerpo = { dias_vacaciones: +f.get("dias_vacaciones"), dias_asuntos: +f.get("dias_asuntos") };
      if (p.cifrado_listo) cuerpo.datos = datos;
      try { await api(`/personal/${p.profesional_id}`, { method: "PUT", body: JSON.stringify(cuerpo) }); perfil(); }
      catch (err) { $("#pers-datos-error").textContent = err.message; }
    });
    const reg = $("#pers-reg");
    if (reg) reg.addEventListener("toggle", async () => {
      if (!reg.open) return;
      try {
        const l = await api(`/personal/${p.profesional_id}/accesos`);
        $("#pers-accesos").innerHTML = l.map((a) => `<li>${esc(new Date(a.cuando).toLocaleString("es-ES"))} · <b>${esc(a.usuaria)}</b> · ${esc(a.que)}</li>`).join("") || `<li class="nota">Nadie todavía.</li>`;
      } catch (err) { $("#pers-accesos").innerHTML = `<li class="error">${esc(err.message)}</li>`; }
    });
  }
})();
