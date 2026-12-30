// Configuración › Tareas (propietaria): tareas diarias y producto estrella por empleada. Además, aviso que le salta a
// cada empleada al abrir la app con lo que le toca ese día.
(function montarTareas() {
  "use strict";
  const admin = () => Boolean(estado.yo && estado.yo.rol === "admin");
  const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
  const fecha = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "short" });
  const REPETIR = [[1, "Solo esta semana"], [4, "Las próximas 4 semanas"], [8, "Las próximas 8 semanas"],
    [13, "Las próximas 13 semanas (3 meses)"], [26, "Las próximas 26 semanas (6 meses)"], [52, "Todo un año"]];
  let avisos = [], hechas = [], editando = null;

  // ----- Configuración › Tareas -----
  const copia = $("#vista-llamadas .config-pestanas").cloneNode(true);
  $$("button", copia).forEach((b) => b.classList.remove("activa"));
  $("#vista-tareas").insertAdjacentElement("afterbegin", copia);
  $$(".config-pestanas").forEach((barra) => {
    if (!$("[data-config=tareas]", barra)) {
      const b = document.createElement("button");
      b.className = "secundario"; b.dataset.config = "tareas"; b.dataset.soloPropietaria = ""; b.textContent = "Tareas";
      b.hidden = !admin();
      barra.appendChild(b);
    }
    $$("button[data-config]", barra).forEach((b) => { b.onclick = () => irA(b.dataset.config); });
  });
  $("#vista-tareas [data-config=tareas]").classList.add("activa");

  const quien = (a) => {
    const n = (estado.profesionales || []).filter((p) => a.profesionales.includes(p.id)).map((p) => p.nombre);
    return a.profesionales.length ? n.join(", ") || "Sin empleadas activas" : "Todas";
  };
  const cuando = (a) => [a.dias_semana.length ? a.dias_semana.map((d) => DIAS[d].slice(0, 3)).join(" ") : "Cada día",
    a.desde ? `desde ${fecha(a.desde)}` : "", a.hasta ? `hasta ${fecha(a.hasta)}` : "",
    a.semanas ? (a.semanas === 1 ? "solo esa semana" : `${a.semanas} semanas`) : "", a.numeros_semana.length ? `semanas nº ${a.numeros_semana.join(", ")}` : ""].filter(Boolean).join(" · ");

  function pintar() {
    $("#ta-lista").innerHTML = avisos.map((a) => {
      const ya = hechas.filter((h) => h.aviso_id === a.id).map((h) => h.profesional);
      return `<div class="tarjeta" data-id="${a.id}"><b>${a.tipo === "estrella" ? "⭐ " : ""}${esc(a.titulo)}</b>${a.activo ? "" : ` <small class="nota">desactivado</small>`}
        <p class="nota">${a.tipo === "estrella" ? "Producto estrella" : "Tarea"} · ${esc(quien(a))} · ${esc(cuando(a))}</p>
        ${a.detalle ? `<p>${esc(a.detalle)}</p>` : ""}
        ${ya.length ? `<p class="nota">Hecha hoy por: ${esc(ya.join(", "))}</p>` : ""}
        <button type="button" class="secundario" data-editar="${a.id}">Editar</button>
        <button type="button" class="secundario" data-borrar="${a.id}">Borrar</button></div>`;
    }).join("") || `<p class="nota">Todavía no hay tareas ni producto estrella.</p>`;
  }

  let lunes = "", vistaTa = "semana";
  const suma = (iso, d) => { const x = new Date(iso + "T12:00:00"); x.setDate(x.getDate() + d); return x.toISOString().slice(0, 10); };

  async function pintarSemana() {
    const s = await api(`/avisos-equipo/semana${lunes ? `?fecha=${lunes}` : ""}`);
    lunes = s.lunes;
    const hoyIso = new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Madrid" });
    $("#ta-rango").textContent = `${fecha(s.dias[0])} – ${fecha(s.dias[6])}`;
    $("#ta-cuadricula").innerHTML = `<table class="tabla ta-semana"><thead><tr><th>Persona</th>${s.dias.map((d, i) =>
      `<th${d === hoyIso ? ' class="ta-hoy"' : ""}>${DIAS[i].slice(0, 3)} ${new Date(d + "T12:00:00").getDate()}</th>`).join("")}</tr></thead><tbody>${s.personas.map((p) =>
      `<tr><th>${esc(p.nombre)}</th>${p.dias.map((lista, i) => `<td${s.dias[i] === hoyIso ? ' class="ta-hoy"' : ""}>${lista.map((a) =>
        `<div class="ta-chip ${a.tipo}${a.hecha ? " hecha" : ""}">${a.tipo === "estrella" ? "⭐ " : a.hecha ? "✓ " : ""}${esc(a.titulo)}</div>`).join("")}</td>`).join("")}</tr>`).join("")
      || `<tr><td colspan="8" class="nota">No hay empleadas activas.</td></tr>`}</tbody></table>`;
  }

  function mostrar(v) {
    vistaTa = v;
    $$("[data-ta-vista]").forEach((b) => b.classList.toggle("activa", b.dataset.taVista === v));
    $("#ta-semana").hidden = v !== "semana";
    $("#ta-lista").hidden = v !== "lista";
  }
  $$("[data-ta-vista]").forEach((b) => b.addEventListener("click", () => { mostrar(b.dataset.taVista); cargar(); }));
  $("#ta-ant").addEventListener("click", () => { lunes = suma(lunes, -7); cargar(); });
  $("#ta-sig").addEventListener("click", () => { lunes = suma(lunes, 7); cargar(); });
  $("#ta-hoy").addEventListener("click", () => { lunes = ""; cargar(); });

  async function cargar() {
    [avisos, hechas] = await Promise.all([api("/avisos-equipo"), api("/avisos-equipo/hechas")]);
    pintar();
    if (vistaTa === "semana") await pintarSemana();
  }

  function abrirForm(a) {
    editando = a ? a.id : null;
    const f = $("#ta-form");
    f.reset();
    $("#ta-titulo-form").textContent = a ? "Editar" : "Nuevo";
    f.tipo.value = a ? a.tipo : "tarea"; f.titulo.value = a ? a.titulo : ""; f.detalle.value = a ? a.detalle : "";
    f.repetir.value = a && a.numeros_semana.length ? "concretas" : a && a.semanas ? String(a.semanas) : "";
    f.numeros.value = a ? a.numeros_semana.join(", ") : "";
    $("#ta-concretas").hidden = f.repetir.value !== "concretas";
    f.desde.value = a && a.desde || ""; f.hasta.value = a && a.hasta || ""; f.activo.checked = a ? a.activo : true;
    $("#ta-profs").innerHTML = (estado.profesionales || []).filter((p) => p.activa !== false).map((p) =>
      `<label class="casilla"><input type="checkbox" data-prof="${p.id}"${a && a.profesionales.includes(p.id) ? " checked" : ""}> ${esc(p.nombre)}</label>`).join("");
    $("#ta-dias").innerHTML = DIAS.map((d, i) =>
      `<label class="casilla"><input type="checkbox" data-dia="${i}"${a && a.dias_semana.includes(i) ? " checked" : ""}> ${d}</label>`).join("");
    $("#ta-error").textContent = "";
    f.hidden = false;
    f.scrollIntoView({ block: "nearest" });
  }

  $("#ta-nueva").addEventListener("click", () => abrirForm(null));
  $("#ta-form").repetir.innerHTML = `<option value="">Sin fin (hasta que lo quite o llegue «Hasta»)</option>` +
    REPETIR.map(([n, x]) => `<option value="${n}">${esc(x)}</option>`).join("") + `<option value="concretas">Solo en las semanas que elija…</option>`;
  $("#ta-form").repetir.addEventListener("change", (ev) => { $("#ta-concretas").hidden = ev.target.value !== "concretas"; });
  $("#ta-cancelar").addEventListener("click", () => { $("#ta-form").hidden = true; });
  $("#ta-lista").addEventListener("click", async (ev) => {
    const e = ev.target.dataset;
    if (e.editar) abrirForm(avisos.find((a) => a.id === +e.editar));
    if (e.borrar && confirm("¿Borrar este aviso?")) { await api(`/avisos-equipo/${e.borrar}`, { method: "DELETE" }); cargar(); }
  });
  $("#ta-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    const cuerpo = { tipo: f.tipo.value, titulo: f.titulo.value, detalle: f.detalle.value, activo: f.activo.checked,
      desde: f.desde.value || null, hasta: f.hasta.value || null,
      semanas: f.repetir.value && f.repetir.value !== "concretas" ? +f.repetir.value : null,
      numeros_semana: f.repetir.value === "concretas" ? (f.numeros.value.match(/\d+/g) || []).map(Number) : [],
      profesionales: $$("[data-prof]:checked", f).map((c) => +c.dataset.prof), dias_semana: $$("[data-dia]:checked", f).map((c) => +c.dataset.dia) };
    try {
      if (f.repetir.value === "concretas" && !cuerpo.numeros_semana.length) throw new Error("Escribe los números de semana, por ejemplo 1, 3, 8.");
      await api(editando ? `/avisos-equipo/${editando}` : "/avisos-equipo", { method: editando ? "PUT" : "POST", body: JSON.stringify(cuerpo) });
      f.hidden = true;
      cargar();
    } catch (e) { $("#ta-error").textContent = e.message || "No se pudo guardar."; }
  });
  CARGAR_VISTA.tareas = () => { $("#ta-form").hidden = true; return cargar().catch((e) => { $("#ta-lista").innerHTML = `<p class="error">${esc(e.message)}</p>`; }); };

  // ----- «Tu día» para la empleada: ventas frente a objetivo, consejos, tareas y producto estrella con su stock -----
  let ultimo = null;
  const STOCK = { agotado: "Agotado", pocas: "Quedan pocas", bien: "Hay stock", sin_control: "" };
  function bloqueVentas(r) {
    if (!r) return "";
    const barra = r.objetivo_mes ? `<span class="obj-barra" title="${r.porcentaje} %"><i style="width:${Math.min(100, r.porcentaje)}%"></i></span>` : "";
    const ritmo = r.objetivo_mes ? `<small>${r.porcentaje} % del objetivo del mes${r.esperado_hoy ? ` · ritmo esperado hoy ${euros(r.esperado_hoy)}` : ""}${r.falta ? ` · te faltan ${euros(r.falta)}` : ""}</small>` : "";
    return `<div class="aviso-ventas"><h3>Tus ventas</h3>
      <div>Hoy <b>${euros(r.vendido_dia)}</b>${r.objetivo_dia ? ` / ${euros(r.objetivo_dia)}` : ""} · Mes <b>${euros(r.vendido_mes)}</b>${r.objetivo_mes ? ` / ${euros(r.objetivo_mes)}` : ""}</div>
      ${barra}${ritmo}
      ${r.consejos.length ? `<ul class="aviso-consejos">${r.consejos.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}</div>`;
  }
  function bloqueEstrella(e) {
    const p = e.producto;
    const stock = p && STOCK[p.estado] ? `<span class="aviso-stock ${p.estado}">${STOCK[p.estado]}${p.existencias != null ? ` (${p.existencias})` : ""}</span>` : "";
    return `<div class="aviso-estrella"><small>⭐ Producto estrella de hoy</small><b>${esc(e.titulo)}</b> ${stock}
      ${e.detalle ? `<p>${esc(e.detalle)}</p>` : ""}${p && p.para_que ? `<p>${esc(p.para_que)}</p>` : ""}
      ${p && p.argumentos.length ? `<ul>${p.argumentos.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>`;
  }
  function mostrarAviso(d, y) {
    const caja = document.createElement("div");
    caja.className = "aviso-dia";
    caja.innerHTML = `<div class="aviso-dia-caja" role="dialog" aria-label="Tu día">
      <h2>Hola, ${esc(y.nombre.split(" ")[0])}</h2>
      ${bloqueVentas(d.rendimiento)}
      ${d.estrella.map(bloqueEstrella).join("")}
      ${d.tareas.length ? `<h3>Tareas de hoy</h3><ul class="aviso-tareas">${d.tareas.map((t) =>
        `<li><label class="casilla"><input type="checkbox" data-hecha="${t.id}"${t.hecha ? " checked" : ""}> <span>${esc(t.titulo)}${t.detalle ? `<small>${esc(t.detalle)}</small>` : ""}</span></label></li>`).join("")}</ul>` : ""}
      <button type="button" id="aviso-cerrar">Entendido</button></div>`;
    document.body.appendChild(caja);
    caja.addEventListener("change", (ev) => {
      const id = ev.target.dataset && ev.target.dataset.hecha;
      if (id) api(`/mis-avisos/${id}/hecha`, { method: "POST", body: JSON.stringify({ hecha: ev.target.checked }) }).catch(() => { ev.target.checked = !ev.target.checked; });
    });
    $("#aviso-cerrar", caja).addEventListener("click", () => caja.remove());
  }
  async function avisar(forzar = false) {
    const y = estado.yo;
    if (!y || !y.profesional_id || (!forzar && ultimo === y.id)) return;
    ultimo = y.id;
    let d;
    try { d = await api("/mis-avisos"); } catch { return; }
    if (!d.rendimiento && !d.tareas.length && !d.estrella.length) return;
    if (window.exigirFichaje) await window.exigirFichaje("app");  // 1.º aviso: control de asistencia; 2.º: este panel
    mostrarAviso(d, y);
  }
  if (!$("#mi-dia")) {
    const b = document.createElement("button");
    b.id = "mi-dia"; b.type = "button"; b.className = "enlace"; b.textContent = "Mi día"; b.hidden = true;
    b.addEventListener("click", () => avisar(true));
    $("#quien").before(b);
  }
  new MutationObserver(() => { if (!estado.yo) ultimo = null; $("#mi-dia").hidden = !(estado.yo && estado.yo.profesional_id); avisar(); }).observe($("#quien"), { childList: true, characterData: true, subtree: true });
  avisar();
})();
