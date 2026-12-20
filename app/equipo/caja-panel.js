// Caja › panel del día: solo caja (sin gastos ni beneficio, que están en Configuración › Control). Lo cobrado, tickets,
// ticket medio, forma de pago, ingresos y extracciones, arqueo y cómo va frente a otros días.

const cp = { fecha: "" };

(function montarPanelCaja() {
  const sub = $("#cj-principal .cj-sub");
  if (!sub) return;
  sub.insertAdjacentHTML("beforebegin", `<section id="cp-panel" class="cp-panel"></section>`);
  const cargarCaja = CARGAR_VISTA.caja;
  CARGAR_VISTA.caja = () => { cargarCaja(); cargarPanelCaja(); };
})();

const pct = (n) => n == null ? "" : `<span class="${n < 0 ? "cp-baja" : "cp-sube"}">${n > 0 ? "▲ +" : n < 0 ? "▼ " : ""}${String(n).replace(".", ",")} %</span>`;

async function cargarPanelCaja() {
  const panel = $("#cp-panel");
  if (!panel.innerHTML) panel.innerHTML = `<p class="nota">Cargando…</p>`;
  let r;
  try { r = await api(`/caja/panel${cp.fecha ? `?fecha=${cp.fecha}` : ""}`); }
  catch (err) { panel.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  cp.fecha = r.fecha;
  const c = r.comparacion, a = r.arqueo;
  const dia = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });
  const corto = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { weekday: "short" }).replace(".", "");
  const tope = Math.max(...r.serie.map((x) => x.caja), 1);
  const efectivoOlivia = r.olivia.ingresos || r.olivia.extracciones;
  panel.innerHTML = `
    <div class="cp-cabecera">
      <h3>Panel de caja · ${esc(dia(r.fecha))}</h3>
      <div class="cp-controles">
        <button type="button" class="secundario cp-ant" aria-label="Día anterior">‹</button>
        <input type="date" class="cp-fecha" value="${r.fecha}" aria-label="Fecha">
        <button type="button" class="secundario cp-sig" aria-label="Día siguiente">›</button>
        <button type="button" class="secundario cp-hoy">Hoy</button>
      </div>
    </div>
    <div class="cp-tarjetas">
      <div class="tarjeta cp-t"><span class="nota">Caja del día</span><b>${euros(r.caja)}</b>
        <span class="nota">${c.semana_pasada.dif_pct != null ? `${pct(c.semana_pasada.dif_pct)} vs. ${esc(corto(c.semana_pasada.fecha))} pasado (${euros(c.semana_pasada.caja)})` : "Sin día de la semana pasada para comparar"}</span></div>
      <div class="tarjeta cp-t"><span class="nota">Tickets</span><b>${r.tickets}</b>
        <span class="nota">${r.devoluciones ? `${r.devoluciones} devolución${r.devoluciones === 1 ? "" : "es"} · ` : ""}${r.deuda_generada ? `deuda generada ${euros(r.deuda_generada)}` : "sin deuda nueva"}</span></div>
      <div class="tarjeta cp-t"><span class="nota">Ticket medio</span><b>${r.ticket_medio != null ? euros(r.ticket_medio) : "—"}</b>
        <span class="nota">${c.mes.ticket_medio != null ? `Este mes ${euros(c.mes.ticket_medio)}${c.mes.ticket_medio_anterior != null ? ` (mes pasado ${euros(c.mes.ticket_medio_anterior)})` : ""}` : ""}</span></div>
      <div class="tarjeta cp-t"><span class="nota">Efectivo que debería haber</span><b>${euros(r.efectivo_en_caja)}</b>
        <span class="nota">Inicial ${euros(r.caja_inicial)} + efectivo − extracciones + ingresos</span></div>
    </div>
    <div class="cp-dos">
      <div class="tarjeta">
        <h4>Cobrado por forma de pago</h4>
        ${r.formas.length ? `<table class="cp-formas"><tbody>${r.formas.map((f) => `<tr><td>${esc(f.forma)}
          <div class="cp-barra"><i style="width:${f.pct}%"></i></div></td><td class="num">${euros(f.importe)}<div class="nota">${f.pct} %</div></td></tr>`).join("")}</tbody></table>`
          : `<p class="nota">Sin cobros este día.</p>`}
        <h4>Ingresos y extracciones</h4>
        <div class="cp-fila"><span>Ingresos</span><b>${euros(r.ingresos)}${r.olivia.ingresos ? ` <span class="marca-olivia" title="Apuntado en OlivIA">+${euros(r.olivia.ingresos)}</span>` : ""}</b></div>
        <div class="cp-fila"><span>Extracciones</span><b>${euros(r.extracciones)}${r.olivia.extracciones ? ` <span class="marca-olivia" title="Apuntado en OlivIA">+${euros(r.olivia.extracciones)}</span>` : ""}</b></div>
        ${r.abonos_total ? `<div class="cp-fila"><span>Abonos de deuda</span><b>${euros(r.abonos_total)}</b></div>` : ""}
        ${efectivoOlivia ? `<p class="nota"><span class="marca-olivia">OlivIA</span> Lo apuntado en OlivIA se muestra aparte, como en la tabla de días.</p>` : ""}
        <h4>Arqueo</h4>
        ${a.cerrado ? `<div class="cp-fila"><span>Efectivo contado</span><b>${euros(a.efectivo_real)}</b></div>
          <div class="cp-fila"><span>Descuadre</span><b class="${a.descuadre ? "cj-descuadre" : "cp-sube"}">${euros(a.descuadre)}</b></div>
          <div class="cp-fila"><span>Retirada</span><b>${euros(a.retirada)}</b></div>`
          : `<p class="nota">Este día aún no tiene arqueo hecho en OlivIA. <button type="button" class="enlace cp-arqueo">Hacer el arqueo</button></p>`}
        <p class="nota">Últimos 30 días: ${r.descuadres_30d.cierres} ${r.descuadres_30d.cierres === 1 ? "cierre hecho" : "cierres hechos"} en OlivIA, ${r.descuadres_30d.con_descuadre} con descuadre${r.descuadres_30d.con_descuadre ? ` (suma ${euros(r.descuadres_30d.suma)})` : ""}.</p>
      </div>
      <div class="tarjeta">
        <h4>Frente a otros días</h4>
        <div class="cp-fila"><span>Mismo día las últimas ${c.media_mismos_dias.semanas || 0} semanas (media)</span><b>${c.media_mismos_dias.caja != null ? `${euros(c.media_mismos_dias.caja)} ${pct(c.media_mismos_dias.dif_pct)}` : "sin datos"}</b></div>
        <div class="cp-fila"><span>Esta semana hasta hoy</span><b>${euros(c.semana.caja)} ${pct(c.semana.dif_pct)}</b></div>
        <div class="cp-fila nota"><span>La semana pasada, hasta el mismo día</span><span>${euros(c.semana.anterior)}</span></div>
        <div class="cp-fila"><span>Este mes hasta hoy</span><b>${euros(c.mes.caja)} ${pct(c.mes.dif_pct)}</b></div>
        <div class="cp-fila nota"><span>Mes pasado, hasta el mismo día</span><span>${euros(c.mes.anterior)}</span></div>
        <h4>Últimos 14 días</h4>
        <div class="cp-serie" role="img" aria-label="Caja de los últimos 14 días">${r.serie.map((x) => `
          <div class="cp-col${x.fecha === r.fecha ? " cp-hoy-col" : ""}" title="${esc(dia(x.fecha))}: ${euros(x.caja)} · ${x.tickets} tickets">
            <i style="height:${(x.caja / tope * 100).toFixed(1)}%"></i><span>${esc(corto(x.fecha)[0].toUpperCase())}</span></div>`).join("")}</div>
      </div>
    </div>`;
  const ir = (f) => { cp.fecha = f; cargarPanelCaja(); };
  const mover = (n) => { const d = new Date(r.fecha + "T12:00:00"); d.setDate(d.getDate() + n); ir(d.toISOString().slice(0, 10)); };
  $(".cp-fecha", panel).addEventListener("change", (e) => e.target.value && ir(e.target.value));
  $(".cp-ant", panel).addEventListener("click", () => mover(-1));
  $(".cp-sig", panel).addEventListener("click", () => mover(1));
  $(".cp-hoy", panel).addEventListener("click", () => ir(hoyISO()));
  $(".cp-arqueo", panel)?.addEventListener("click", () => abrirCierreCaja(r.fecha));
}
