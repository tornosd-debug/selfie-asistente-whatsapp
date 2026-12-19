// Consultas con IA dentro de Estadísticas (solo administración): se pregunta en lenguaje normal, la IA pregunta
// lo que falte (fechas, agrupación…) y deja el resultado en tablas que se descargan en Excel.
// Usa las utilidades de app.js (api, esc, $, $$) y las fechas de #cifras-desde / #cifras-hasta.
"use strict";

const con = { historial: [], pidiendo: false, tablas: new Map() };

(function montarConsultas() {
  const sitio = $("#cifras");
  if (!sitio) return;
  const caja = document.createElement("details");
  caja.className = "tarjeta con-caja";
  caja.id = "consultas";
  caja.open = true;
  caja.innerHTML = `
    <summary>✨ Pregunta a OlivIA sobre las cifras y pásalo a Excel</summary>
    <p class="nota">Pide lo que necesites («ventas por empleada de marzo», «servicios más vendidos en 2023», «clientes perdidos»).
      Si falta algo, te lo preguntará. Mira Koibox y el histórico de Flowww (2022-2023).</p>
    <div id="con-conversacion" class="con-conversacion" aria-live="polite"></div>
    <form id="con-form" class="con-form">
      <input type="text" id="con-texto" maxlength="800" autocomplete="off" placeholder="Ej.: ventas por empleada de este mes en Excel"
        aria-label="Consulta a la IA">
      <button type="submit" id="con-enviar">Preguntar</button>
      <button type="button" class="secundario" id="con-nueva" hidden>Empezar de nuevo</button>
    </form>`;
  sitio.parentNode.insertBefore(caja, sitio);
})();

function pintarConsulta(extra = "") {
  const c = $("#con-conversacion");
  c.innerHTML = con.historial.map((t) => t.rol === "usuario"
    ? `<p class="bus-yo">${esc(t.texto)}</p>`
    : `<div class="bus-ia"><p>${esc(t.texto).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>")}</p>${(t.tablas || []).map(tablaConsulta).join("")}</div>`
  ).join("") + extra;
  $("#con-nueva").hidden = !con.historial.length;
  c.scrollTop = c.scrollHeight;
}

function celda(v) {
  if (typeof v === "number") return `<td class="num">${Number.isInteger(v) ? v : v.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td>`;
  return `<td>${esc(v ?? "")}</td>`;
}

function tablaConsulta(t) {
  con.tablas.set(t.id + t.titulo, t);
  const vistas = t.filas.slice(0, 12);
  return `<div class="con-tabla">
    <div class="con-tabla-cab"><strong>${esc(t.titulo)}</strong>
      <span class="nota">${t.filas.length.toLocaleString("es-ES")} filas</span>
      <button type="button" data-excel="${esc(t.id + t.titulo)}">⬇ Descargar Excel</button></div>
    <div class="con-scroll"><table class="tabla"><thead><tr>${t.columnas.map((x) => `<th>${esc(x)}</th>`).join("")}</tr></thead>
    <tbody>${vistas.map((f) => `<tr>${f.map(celda).join("")}</tr>`).join("")}</tbody></table></div>
    ${t.filas.length > vistas.length ? `<p class="nota">Se ven las ${vistas.length} primeras; el Excel lleva todas.</p>` : ""}
    ${t.notas?.length ? `<ul class="con-notas">${t.notas.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
  </div>`;
}

async function descargarExcel(clave, boton) {
  const t = con.tablas.get(clave);
  if (!t) return;
  boton.disabled = true;
  try {
    const pase = localStorage.getItem("pase");
    const r = await fetch(API + "/consultas/excel", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(pase ? { Authorization: `Bearer ${pase}` } : {}) },
      body: JSON.stringify({ titulo: t.titulo, columnas: t.columnas, filas: t.filas, notas: t.notas || [] }),
    });
    if (!r.ok) throw new Error(r.status === 401 ? "Sesión caducada" : "No se pudo crear el Excel");
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    const nombre = /filename\*=UTF-8''([^;]+)/.exec(r.headers.get("content-disposition") || "")?.[1];
    a.href = url;
    a.download = nombre ? decodeURIComponent(nombre) : "consulta.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (err) {
    alert(err.message);
  } finally {
    boton.disabled = false;
  }
}

async function consultar(e) {
  e.preventDefault();
  const campo = $("#con-texto");
  const texto = campo.value.trim();
  if (texto.length < 2 || con.pidiendo) return;
  con.pidiendo = true;
  $("#con-enviar").disabled = true;
  const historial = con.historial.slice(-10).map(({ rol, texto: t }) => ({ rol, texto: t.slice(0, 3000) }));
  con.historial.push({ rol: "usuario", texto });
  campo.value = "";
  pintarConsulta(`<p class="bus-pensando">Consultando…</p>`);
  try {
    const r = await api("/consultas", { method: "POST", body: JSON.stringify({
      texto, historial, desde: $("#cifras-desde").value || "", hasta: $("#cifras-hasta").value || "" }) });
    con.historial.push({ rol: "olivia", texto: r.texto, tablas: r.tablas });
    pintarConsulta();
  } catch (err) {
    con.historial.pop();
    pintarConsulta(`<p class="error">${esc(err.message)}</p>`);
    campo.value = texto;
  } finally {
    con.pidiendo = false;
    $("#con-enviar").disabled = false;
    campo.focus();
  }
}

$("#con-form")?.addEventListener("submit", consultar);
$("#con-nueva")?.addEventListener("click", () => { con.historial = []; con.tablas.clear(); pintarConsulta(); $("#con-texto").focus(); });
$("#con-conversacion")?.addEventListener("click", (e) => {
  const b = e.target.closest("[data-excel]");
  if (b) descargarExcel(b.dataset.excel, b);
});
