// Módulos copiados de Koibox: Catálogo (servicios, productos con stock, bonos y packs, dentro de Configuración), Horarios y
// Estadísticas.
// Va aparte de app.js: añade sus botones al menú y sus pantallas, y usa las utilidades de app.js
// (api, esc, euros, $, $$, estado, cambiarVista).
"use strict";

const MODULOS = [
  { vista: "catalogo", texto: "Catálogo", enConfiguracion: true, cargar: () => cargarCatalogo() },
  { vista: "bonos", texto: "Bonos", enConfiguracion: true, cargar: () => cargarBonos() },
  { vista: "horarios", texto: "Horarios", enConfiguracion: true, cargar: () => cargarHorarios() },
  { vista: "cifras", texto: "Estadísticas", soloAdmin: true, cargar: () => cargarCifras() },
];
const mod = { conIva: localStorage.getItem("olivia-cifras-iva") !== "no", pestana: "servicios", productos: [], servicios: null, semana: hoyISO(), filtroBonos: "vigentes" };

function numero(n, dec = 0) {
  return n == null ? "" : n.toLocaleString("es-ES", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}
function fechaCorta(iso) {
  return iso ? new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "2-digit" }) : "";
}
function duracion(min) {
  if (!min) return "";
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}
function error(caja, err) {
  caja.innerHTML = `<p class="error">${esc(err.message || err)}</p>`;
}

// --- Montaje: menú y pantallas ---------------------------------------------------

(function montar() {
  const nav = $(".barra nav");
  const antesDe = $("#nav-equipo");
  for (const m of MODULOS) {
    if (m.enConfiguracion) { CARGAR_VISTA[m.vista] = m.cargar; continue; }  // sin botón: se entra desde Configuración
    const b = document.createElement("button");
    b.dataset.vista = m.vista;
    b.textContent = m.texto;
    if (m.soloAdmin) { b.hidden = true; b.dataset.soloAdmin = "1"; }
    CARGAR_VISTA[m.vista] = m.cargar;
    b.addEventListener("click", () => irA(m.vista));
    nav.insertBefore(b, antesDe);
  }
  // Los botones de administración se ven cuando se ve «Configuración» (app.js lo decide al entrar)
  const sincronizar = () => $$("[data-solo-admin]", nav).forEach((b) => { b.hidden = !(estado.yo && vistaPermitida(b.dataset.vista)); });
  new MutationObserver(sincronizar).observe(antesDe, { attributes: true, attributeFilter: ["hidden"] });
  sincronizar();
  $("#app").insertAdjacentHTML("beforeend", `
    <section id="vista-catalogo" class="vista modulo" hidden>
      <div class="modulo-cabecera">
        <div class="pestanas">
          <button class="secundario activa" data-pestana="servicios">Servicios</button>
          <button class="secundario" data-pestana="productos">Productos</button>
          <button class="secundario" data-pestana="bonos">Bonos</button>
          <button class="secundario" data-pestana="packs">Packs</button>
          <button class="secundario" data-pestana="recursos" data-solo-admin-pestana>Cabinas y equipos</button>
        </div>
        <input type="search" id="buscar-catalogo" placeholder="Buscar…" autocomplete="off">
        <label class="casilla nota" id="caja-bajo-minimo" hidden><input type="checkbox" id="solo-bajo-minimo"> Solo bajo mínimo</label>
        <button id="nuevo-producto" class="secundario" hidden>Nuevo producto</button>
        <button id="nuevo-servicio" class="secundario" hidden>Nuevo servicio</button>
        <button id="rellenar-textos-web" class="secundario" hidden>Rellenar textos web</button>
        <button id="rellenar-escandallos" class="secundario" hidden>Rellenar escandallos</button>
        <label class="casilla nota" id="caja-revisar-fichas" hidden><input type="checkbox" id="solo-revisar-fichas"> Fichas por revisar</label>
        <button id="rellenar-fichas" class="secundario" hidden>Rellenar fichas de venta</button>
      </div>
      <p class="nota">Lo que viene de Koibox se cambia en Koibox mientras lo sigamos usando; aquí se copia cada noche.</p>
      <form id="form-producto" class="tarjeta form-modulo" hidden>
        <h3>Nuevo producto</h3>
        <label>Nombre <input name="nombre" required maxlength="200"></label>
        <label>Categoría <input name="categoria" maxlength="160"></label>
        <label>Proveedor <input name="proveedor" maxlength="160"></label>
        <label>Referencia <input name="referencia" maxlength="80"></label>
        <label>Código de barras <input name="codigo_barras" maxlength="80"></label>
        <label>Precio de venta (€) <input name="precio" type="number" step="0.01" min="0"></label>
        <label>Precio de coste (€) <input name="precio_coste" type="number" step="0.01" min="0"></label>
        <label>IVA (%) <input name="iva" type="number" step="0.01" min="0" max="100" value="21"></label>
        <label>Stock mínimo <input name="stock_minimo" type="number" min="0"></label>
        <label class="casilla"><input type="checkbox" name="uso_interno"> Uso interno (se gasta en cabina, no se vende)</label>
        <div><button type="submit">Guardar</button> <button type="button" class="secundario" id="cancelar-producto">Cancelar</button></div>
        <p class="error" role="alert"></p>
      </form>
      <div id="editor-servicio" hidden></div>
      <div id="catalogo-resumen" class="cifras-fila"></div>
      <div id="catalogo" class="modulo-cuerpo"></div>
    </section>

    <section id="vista-bonos" class="vista modulo" hidden>
      <p class="config-volver"><button type="button" class="enlace" data-ir="catalogo">← Catálogo › Bonos</button></p>
      <h3>Bonos vendidos a clientes</h3>
      <div class="modulo-cabecera">
        <input type="search" id="buscar-bonos" placeholder="Cliente, móvil o bono…" autocomplete="off">
        <select id="filtro-bonos" aria-label="Qué bonos">
          <option value="vigentes">Vigentes (con sesiones)</option>
          <option value="caducan">Caducan en 30 días</option>
          <option value="todos">Todos</option>
        </select>
      </div>
      <p class="nota">Sesiones que le quedan a cada cliente. Para traer al momento los bonos de un cliente desde Koibox, búscala abajo y pulsa «Leer de Koibox».</p>
      <div id="bonos-resumen" class="cifras-fila"></div>
      <div id="bonos" class="modulo-cuerpo"></div>
      <details class="tarjeta bonos-clienta">
        <summary>Leer de Koibox los bonos de un cliente</summary>
        <input type="search" id="buscar-clienta-bonos" placeholder="Nombre o móvil (mínimo 2 letras)" autocomplete="off">
        <ul id="clientas-bonos" class="lista-simple"></ul>
      </details>
      <details class="tarjeta importar-bonos" id="caja-importar-bonos" hidden>
        <summary>Importar bonos de la copia JSON de ventas (administración)</summary>
        <p class="nota">Sube <b>koibox_maestro_ventas.json</b> (el mismo del cierre mensual). Se leen solo los bonos y sus sesiones; las ventas no se tocan. Va en segundo plano y no duplica si lo repites. Importa antes los clientes para que cada bono quede en su ficha.</p>
        <form id="form-importar-bonos">
          <input type="file" name="archivo" accept=".json,.gz" required>
          <button type="submit">Importar bonos</button>
        </form>
        <div class="nota" id="estado-importar-bonos" role="status"></div>
      </details>
    </section>

    <section id="vista-horarios" class="vista modulo" hidden>
      <div class="modulo-cabecera">
        <button id="semana-anterior" class="secundario" aria-label="Semana anterior">‹</button>
        <strong id="titulo-semana"></strong>
        <button id="semana-siguiente" class="secundario" aria-label="Semana siguiente">›</button>
        <button id="semana-hoy" class="secundario">Esta semana</button>
      </div>
      <p class="nota">Turnos (también partidos), vacaciones, bloqueos y cuánto del turno está ocupado con citas. Pulsa «Editar» en una profesional para cambiar su semana y repetirla.</p>
      <div id="editor-horario" class="tarjeta editor-horario" hidden></div>
      <div id="horarios" class="modulo-cuerpo"></div>
      <div id="ausencias" class="tarjeta ausencias" hidden></div>
    </section>

    <section id="vista-cifras" class="vista modulo" hidden>
      <div class="pestanas cifras-pestanas">
        <button class="secundario activa" data-cifras-panel="cifras">Cifras</button>
        <button class="secundario" data-cifras-panel="mensual">Facturación mensual</button>
        <button class="secundario" data-cifras-panel="perdidas">Clientes perdidos</button>
      </div>
      <div id="cifras-panel-cifras">
        <div class="modulo-cabecera">
          <label>Desde <input type="date" id="cifras-desde"></label>
          <label>Hasta <input type="date" id="cifras-hasta"></label>
          <button class="secundario" data-periodo="mes">Este mes</button>
          <button class="secundario" data-periodo="mes-pasado">Mes pasado</button>
          <button class="secundario" data-periodo="anio">Este año</button>
          <div class="pestanas" role="group" aria-label="Importes">
            <button class="secundario activa" data-iva="si">Con IVA</button>
            <button class="secundario" data-iva="no">Sin IVA</button>
          </div>
        </div>
        <p class="nota">Con las ventas importadas de Koibox y las citas copiadas. Solo administración.</p>
        <div id="cifras" class="modulo-cuerpo"></div>
      </div>
      <div id="cifras-panel-mensual" hidden>
        <p class="nota">Facturación de cada mes desde que hay datos, con IVA incluido.</p>
        <div id="mensual"></div>
      </div>
      <div id="cifras-panel-perdidas" hidden>
        <div class="modulo-cabecera">
          <label>Sin venir desde hace <select id="perdidas-meses"><option>3</option><option selected>6</option><option>12</option><option>24</option></select> meses</label>
          <label>y al menos <select id="perdidas-visitas"><option>1</option><option selected>2</option><option>4</option></select> visitas</label>
        </div>
        <div id="perdidas"></div>
      </div>
    </section>`);
  enlazar();
  // Configuración (antes «Equipo»): pestañas «Equipo e importación», «Catálogo» y «Horarios». El catálogo tiene
  // Servicios, Productos, Bonos y Packs; los bonos vendidos se ven en la ficha de cada cliente y, todos juntos (con su
  // importador), desde Catálogo › Bonos.
  const CONFIG = [["equipo", "Equipo e importación"], ["catalogo", "Catálogo"], ["horarios", "Horarios"]];
  for (const [vista] of CONFIG) {
    $(`#vista-${vista}`).insertAdjacentHTML("afterbegin", `<div class="pestanas config-pestanas">${CONFIG.map(([v, t]) =>
      `<button class="secundario${v === vista ? " activa" : ""}" data-config="${v}">${t}</button>`).join("")}</div>`);
  }
  $$("[data-config]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.config)));
  $$("[data-ir]").forEach((b) => b.addEventListener("click", () => {
    mod.pestana = "bonos";
    $$("#vista-catalogo [data-pestana]").forEach((x) => x.classList.toggle("activa", x.dataset.pestana === "bonos"));
    irA(b.dataset.ir);
  }));
})();

function enlazar() {
  $$("#vista-catalogo [data-pestana]").forEach((b) => b.addEventListener("click", () => {
    mod.pestana = b.dataset.pestana;
    $$("#vista-catalogo [data-pestana]").forEach((x) => x.classList.toggle("activa", x === b));
    cargarCatalogo();
  }));
  let espera;
  $("#nuevo-servicio").addEventListener("click", () => abrirEditorServicio(null));
  $("#rellenar-textos-web").addEventListener("click", () => vistaPreviaTextosWeb());
  $("#rellenar-escandallos").addEventListener("click", () => vistaPreviaEscandallos());
  $("#buscar-catalogo").addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(pintarCatalogo, 200); });
  $("#solo-bajo-minimo").addEventListener("change", pintarCatalogo);
  $("#solo-revisar-fichas").addEventListener("change", pintarCatalogo);
  $("#rellenar-fichas").addEventListener("click", async () => {
    try { const r = await api("/productos/fichas/rellenar", { method: "POST" }); alert(`Fichas escritas: ${r.rellenadas}`); cargarCatalogo(); }
    catch (err) { alert(err.message); }
  });
  $("#nuevo-producto").addEventListener("click", () => { $("#form-producto").hidden = false; });
  $("#cancelar-producto").addEventListener("click", () => { $("#form-producto").hidden = true; });
  $("#form-producto").addEventListener("submit", guardarProducto);

  let esperaBonos;
  $("#buscar-bonos").addEventListener("input", () => { clearTimeout(esperaBonos); esperaBonos = setTimeout(cargarBonos, 300); });
  $("#filtro-bonos").addEventListener("change", cargarBonos);
  let esperaClienta;
  $("#buscar-clienta-bonos").addEventListener("input", () => { clearTimeout(esperaClienta); esperaClienta = setTimeout(buscarClientaBonos, 300); });
  $("#form-importar-bonos").addEventListener("submit", importarBonos);

  $("#semana-anterior").addEventListener("click", () => moverSemana(-7));
  $("#semana-siguiente").addEventListener("click", () => moverSemana(7));
  $("#semana-hoy").addEventListener("click", () => { mod.semana = hoyISO(); cargarHorarios(false); });

  $$("#vista-cifras [data-periodo]").forEach((b) => b.addEventListener("click", () => { periodo(b.dataset.periodo); cargarCifras(); }));
  $$("#vista-cifras [data-iva]").forEach((b) => b.addEventListener("click", () => {
    mod.conIva = b.dataset.iva === "si";
    localStorage.setItem("olivia-cifras-iva", b.dataset.iva);
    cargarCifras();
  }));
  $("#cifras-desde").addEventListener("change", cargarCifras);
  $("#cifras-hasta").addEventListener("change", cargarCifras);
  $("#perdidas-meses").addEventListener("change", cargarPerdidas);
  $("#perdidas-visitas").addEventListener("change", cargarPerdidas);
  $$("[data-cifras-panel]").forEach((b) => b.addEventListener("click", () => cifrasPanel(b.dataset.cifrasPanel)));
}

const esAdmin = () => estado.yo && estado.yo.rol === "admin";
const puedeCatalogo = () => tienePermiso("catalogo_editar");
const puedeHorarios = () => tienePermiso("horarios_editar");

// --- Catálogo ------------------------------------------------------------------

async function cargarCatalogo() {
  const recursos = mod.pestana === "recursos";
  const panel = $("#catalogo-recursos");
  if (panel && !panel.closest("#vista-catalogo")) $("#vista-catalogo").appendChild(panel);  // vive en index.html para conservar sus eventos
  $("#buscar-catalogo").hidden = recursos;
  $("#catalogo-resumen").hidden = recursos;
  $("#catalogo").hidden = recursos;
  if (panel) panel.hidden = !recursos;
  $("#vista-catalogo > .nota").hidden = recursos;
  $("#vista-catalogo [data-pestana=recursos]").hidden = !esAdmin();
  if (recursos) {
    for (const id of ["caja-bajo-minimo", "caja-revisar-fichas", "rellenar-fichas", "nuevo-producto", "nuevo-servicio", "rellenar-textos-web", "rellenar-escandallos", "editor-servicio", "form-producto"]) $("#" + id).hidden = true;
    return cargarRecursosAdmin();
  }
  const productos = mod.pestana === "productos";
  $("#caja-bajo-minimo").hidden = !productos;
  $("#caja-revisar-fichas").hidden = !productos;
  $("#rellenar-fichas").hidden = !productos || !puedeCatalogo();
  $("#nuevo-producto").hidden = !productos || !puedeCatalogo();
  $("#nuevo-servicio").hidden = mod.pestana !== "servicios" || !puedeCatalogo();
  $("#rellenar-textos-web").hidden = mod.pestana !== "servicios" || !puedeCatalogo();
  $("#rellenar-escandallos").hidden = !["servicios", "productos"].includes(mod.pestana) || !puedeCatalogo();
  if (mod.pestana !== "servicios") $("#editor-servicio").hidden = true;
  if (!productos) $("#form-producto").hidden = true;
  const caja = $("#catalogo");
  try {
    if (mod.pestana === "bonos" || mod.pestana === "packs") {
      const r = await api(`/catalogo/${mod.pestana}`);
      mod.vendibles = r[mod.pestana];
      mod.notaVendibles = r.nota;
      $("#catalogo-resumen").innerHTML = `
        <div class="cifra"><b>${numero(mod.vendibles.length)}</b><span>${mod.pestana === "bonos" ? "bonos" : "packs"} vendidos alguna vez</span></div>
        <div class="cifra"><b>${numero(mod.vendibles.reduce((t, x) => t + x.vendidos, 0))}</b><span>ventas</span></div>`;
      return pintarCatalogo();
    }
    if (productos) {
      const [lista, resumen] = await Promise.all([api("/productos"), api("/catalogo/resumen")]);
      mod.productos = lista;
      $("#catalogo-resumen").innerHTML = `
        <div class="cifra"><b>${numero(resumen.productos)}</b><span>productos</span></div>
        <div class="cifra ${resumen.total_bajo_minimo ? "alerta" : ""}"><b>${numero(resumen.total_bajo_minimo)}</b><span>bajo mínimo</span></div>
        <div class="cifra"><b>${euros(resumen.valor_stock_coste)}</b><span>stock a precio de coste</span></div>`;
    } else {
      mod.servicios = await api("/catalogo/servicios");
      const n = mod.servicios.categorias.reduce((t, c) => t + c.servicios.length, 0);
      $("#catalogo-resumen").innerHTML = `
        <div class="cifra"><b>${numero(n)}</b><span>servicios activos</span></div>
        <div class="cifra"><b>${numero(mod.servicios.categorias.length)}</b><span>familias</span></div>
        <div class="cifra"><b>${numero(mod.servicios.categorias.reduce((t, c) => t + c.servicios.filter((s) => s.con_fases).length, 0))}</b><span>con tiempos de espera</span></div>`;
    }
  } catch (err) { return error(caja, err); }
  pintarCatalogo();
}

function pintarCatalogo() {
  const t = $("#buscar-catalogo").value.trim().toLowerCase();
  const caja = $("#catalogo");
  if (mod.pestana === "bonos" || mod.pestana === "packs") {
    const bonos = mod.pestana === "bonos";
    const lista = (mod.vendibles || []).filter((x) => !t || `${x.nombre} ${x.categoria}`.toLowerCase().includes(t));
    caja.innerHTML = `<p class="nota">${esc(mod.notaVendibles || "")} El precio es el último con el que se vendió.
      ${bonos ? `<button type="button" class="secundario" id="ver-bonos-vendidos">Bonos vendidos a clientes →</button>` : ""}</p>` + (lista.length ? `
      <table class="tabla">
        <thead><tr><th>Nombre</th><th>Categoría</th><th>Precio</th>${bonos ? "<th>Caducidad (días)</th><th>Límite sesiones</th>" : ""}<th>Vendidos</th><th>Última venta</th></tr></thead>
        <tbody>${lista.map((x) => `<tr><td>${esc(x.nombre)}</td><td>${esc(x.categoria || "")}</td><td>${x.precio == null ? "" : euros(x.precio)}</td>
          ${bonos ? `<td>${x.caducidad_dias ?? ""}</td><td>${x.sesiones ?? ""}</td>` : ""}
          <td>${numero(x.vendidos)}</td><td>${fechaCorta(x.ultima_venta)}</td></tr>`).join("")}</tbody>
      </table>` : `<p class="vacio">${t ? "Nada con esa búsqueda." : bonos ? "Aún no hay bonos vendidos en OlivIA." : "No hay packs: en Koibox tampoco tenéis ninguno creado."}</p>`);
    const ver = $("#ver-bonos-vendidos", caja);
    if (ver) ver.addEventListener("click", () => irA("bonos"));
    return;
  }
  if (mod.pestana === "servicios") {
    if (!mod.servicios) return;
    const filtra = (s) => !t || `${s.nombre} ${s.categoria} ${s.profesionales.join(" ")}`.toLowerCase().includes(t);
    const bloques = mod.servicios.categorias.map((c) => ({ ...c, servicios: c.servicios.filter(filtra) })).filter((c) => c.servicios.length);
    caja.innerHTML = bloques.map((c) => `
      <details class="familia" ${t || bloques.length < 4 ? "open" : ""}>
        <summary><span class="muestra" style="background:${esc(c.color || "#ffffff")}"></span><b>${esc(c.nombre)}</b> <small class="nota">${c.servicios.length}</small>
          ${puedeCatalogo() && c.id ? `<label class="color-familia" title="Color de sus citas en la agenda">color agenda <input type="color" data-familia="${c.id}" value="${esc(c.color || "#ffffff")}"></label>` : ""}</summary>
        <table class="tabla">
          <thead><tr><th>Servicio</th><th>Duración</th><th>Precio</th><th>Coste · margen</th><th>Quién lo hace</th><th>Cabina o equipo</th><th>Online</th></tr></thead>
          <tbody>${c.servicios.map((s) => `
            <tr class="editable" data-servicio="${s.id}"><td>${esc(s.nombre)}${s.con_fases ? ` <small class="nota">· con espera</small>` : ""}${s.detalle ? `<br><small class="nota">${esc(s.detalle)}</small>` : ""}</td>
              <td>${duracion(s.duracion_min)}</td><td>${euros(s.precio)}</td>
              <td>${s.coste == null ? "" : `${s.coste_estimado ? "≈ " : ""}${euros(s.coste)}${s.margen_pct == null ? "" : ` · ${numero(s.margen_pct, 1)} %`}`}</td>
              <td>${esc(s.profesionales.join(", "))}</td><td>${esc(s.recursos.join(", "))}</td>
              <td>${s.online ? `Sí${s.descuento_online ? ` (−${s.descuento_online} %)` : ""}` : ""}</td></tr>`).join("")}
          </tbody>
        </table>
      </details>`).join("")
      || `<p class="vacio">No hay servicios${t ? " con esa búsqueda" : ". Llegan con la copia de Koibox"}.</p>`;
    $$("[data-servicio]", caja).forEach((tr) => tr.addEventListener("click", () => abrirEditorServicio(Number(tr.dataset.servicio))));
    $$("[data-familia]", caja).forEach((i) => {
      i.addEventListener("click", (e) => e.stopPropagation());
      i.addEventListener("change", async () => {
        try {
          await api(`/categorias/${i.dataset.familia}`, { method: "PATCH", body: JSON.stringify({ color: i.value }) });
          const c = mod.servicios.categorias.find((x) => String(x.id) === i.dataset.familia);
          if (c) c.color = i.value;
          i.closest("summary").querySelector(".muestra").style.background = i.value;
        } catch (err) { alert(err.message); }
      });
    });
    return;
  }
  const solo = $("#solo-bajo-minimo").checked;
  const revisar = $("#solo-revisar-fichas").checked;
  const lista = mod.productos.filter((p) => (!solo || p.bajo_minimo) && (!revisar || p.ficha_revisar) &&
    (!t || `${p.nombre} ${p.categoria} ${p.proveedor} ${p.referencia} ${p.codigo_barras}`.toLowerCase().includes(t)));
  caja.innerHTML = lista.length ? `
    <table class="tabla">
      <thead><tr><th>Producto</th><th>Familia</th><th>Proveedor</th><th>Precio</th><th>Coste</th><th>Margen</th><th>Stock</th><th>Mínimo</th><th></th></tr></thead>
      <tbody>${lista.map((p) => `
        <tr class="${p.bajo_minimo ? "bajo-minimo" : ""}">
          <td>${esc(p.nombre)}${p.uso_interno ? ` <small class="nota">· uso interno</small>` : ""}${p.referencia ? `<br><small class="nota">${esc(p.referencia)}</small>` : ""}</td>
          <td>${esc(p.categoria)}</td><td>${esc(p.proveedor)}</td><td>${euros(p.precio)}</td>
          <td>${p.coste == null ? "" : `${p.coste_origen === "estimado" ? "≈ " : ""}${euros(p.coste)}`}</td><td>${p.margen_pct == null ? "" : `${numero(p.margen_pct, 1)} %`}</td>
          <td><b>${p.existencias ?? ""}</b>${p.unidades_por_envase ? `<br><small class="nota">+ ${p.unidades_sueltas} sueltas (${p.unidades_totales} uds.)</small>` : ""}</td><td>${p.stock_minimo ?? ""}</td>
          <td><button class="secundario" data-stock="${p.id}">Stock</button> <button class="secundario" data-ficha="${p.id}">Ficha${p.ficha_revisar ? " ⚠" : ""}</button> <button class="secundario" data-escandallo="${p.id}">Escandallo</button></td>
        </tr>
        <tr class="fila-stock" id="stock-${p.id}" hidden><td colspan="9"></td></tr>
        <tr class="fila-stock" id="ficha-${p.id}" hidden><td colspan="9"></td></tr>
        <tr class="fila-stock" id="escandallo-${p.id}" hidden><td colspan="9"></td></tr>`).join("")}
      </tbody>
    </table>` : `<p class="vacio">${solo ? "Ningún producto bajo mínimo." : "No hay productos. Llegan con la copia de Koibox, o créalos aquí."}</p>`;
  $$("[data-stock]", caja).forEach((b) => b.addEventListener("click", () => abrirStock(Number(b.dataset.stock))));
  $$("[data-ficha]", caja).forEach((b) => b.addEventListener("click", () => abrirFicha(Number(b.dataset.ficha))));
  $$("[data-escandallo]", caja).forEach((b) => b.addEventListener("click", () => abrirEscandalloProducto(Number(b.dataset.escandallo))));
}

// Ficha de venta: para qué sirve el producto y qué decir para recomendarlo (la leen las empleadas; la edita quien puede editar el catálogo)
function abrirFicha(id) {
  const fila = $(`#ficha-${id}`);
  if (!fila.hidden) { fila.hidden = true; return; }
  fila.hidden = false;
  const p = mod.productos.find((x) => x.id === id) || {};
  const args = (p.argumentos || "").split("\n").map((x) => x.trim()).filter(Boolean);
  const celda = fila.firstElementChild;
  celda.innerHTML = `
    <div class="ficha-venta">
      ${p.ficha_marca ? `<p class="nota"><b>Marca:</b> ${esc(p.ficha_marca)}</p>` : ""}
      <p><b>Para qué sirve:</b> ${esc(p.para_que || "Sin ficha todavía.")}</p>
      ${args.length ? `<p><b>Qué decir:</b></p><ul>${args.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      ${p.ficha_revisar ? `<p class="nota">⚠ Texto sin confirmar en fuentes fiables: confírmalo con el proveedor antes de fiarte.</p>` : ""}
      ${puedeCatalogo() ? `
      <form class="form-stock form-ficha">
        <label>Marca <input name="ficha_marca" maxlength="80" value="${esc(p.ficha_marca || "")}"></label>
        <label>Para qué sirve <textarea name="para_que" rows="3" maxlength="1500">${esc(p.para_que || "")}</textarea></label>
        <label>Argumentos (uno por línea) <textarea name="argumentos" rows="4" maxlength="3000">${esc(p.argumentos || "")}</textarea></label>
        <label class="casilla"><input type="checkbox" name="ficha_revisar" ${p.ficha_revisar ? "checked" : ""}> Pendiente de revisar</label>
        <button type="submit">Guardar ficha</button> <span class="error" role="alert"></span>
      </form>` : ""}
    </div>`;
  const form = $("form", celda);
  if (form) form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(form);
    try {
      const nuevo = await api(`/productos/${id}`, { method: "PATCH", body: JSON.stringify({
        ficha_marca: f.get("ficha_marca"), para_que: f.get("para_que"), argumentos: f.get("argumentos"), ficha_revisar: f.get("ficha_revisar") === "on" }) });
      Object.assign(p, nuevo);
      fila.hidden = true;
      pintarCatalogo();
    } catch (err) { $(".error", form).textContent = err.message; }
  });
}

async function abrirStock(id) {
  const fila = $(`#stock-${id}`);
  if (!fila.hidden) { fila.hidden = true; return; }
  fila.hidden = false;
  const celda = fila.firstElementChild;
  const prod = mod.productos.find((x) => x.id === id) || {};
  const n = prod.unidades_por_envase;
  const sugerido = prod.unidades_sugeridas;
  const unidadesHtml = n ? `
    <form class="form-stock form-unidades">
      <b>Unidades:</b> ${prod.existencias ?? 0} envases cerrados de ${n} + ${prod.unidades_sueltas} sueltas = <b>${prod.unidades_totales}</b>
      <input name="unidades" type="number" min="1" required placeholder="Unidades gastadas">
      <input name="nota" maxlength="300" placeholder="Nota (opcional)">
      <button type="submit" data-accion="gastar-unidades">Restar unidades</button>
      <button type="submit" class="secundario" data-accion="abrir-envase">Abrir envase(s)</button>
      ${puedeCatalogo() ? `<button type="button" class="secundario" data-quitar-unidades>Dejar de dividir</button>` : ""}
      <span class="error" role="alert"></span>
    </form>
    <p class="nota">Al restar unidades se abre solo un envase cerrado si las sueltas no bastan.</p>` : (puedeCatalogo() ? `
    <form class="form-stock form-dividir">
      <b>Dividir en unidades:</b>
      <input name="n" type="number" min="2" max="1000" required placeholder="Unidades por envase" value="${sugerido ?? ""}">
      <button type="submit" class="secundario">Dividir</button>
      ${sugerido ? `<small class="nota">El nombre dice ${sugerido}.</small>` : ""}
      <span class="error" role="alert"></span>
    </form>` : "");
  celda.innerHTML = unidadesHtml + `
    <form class="form-stock">
      <select name="tipo"><option value="entrada">Entrada (pedido recibido)</option><option value="salida">Salida (venta, cabina, rotura)</option><option value="recuento">Recuento (lo que hay)</option></select>
      <input name="cantidad" type="number" min="0" required placeholder="Unidades">
      <input name="nota" maxlength="300" placeholder="Nota (opcional)">
      <button type="submit">Apuntar</button>
      <span class="error" role="alert"></span>
    </form>
    <div class="movimientos nota">Cargando movimientos…</div>`;
  $("form", celda).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api(`/productos/${id}/movimientos`, { method: "POST", body: JSON.stringify({ tipo: f.get("tipo"), cantidad: Number(f.get("cantidad")), nota: f.get("nota") }) });
      await cargarCatalogo();
      abrirStock(id);
    } catch (err) { $(".error", celda).textContent = err.message; }
  });
  const refrescar = async () => { await cargarCatalogo(); abrirStock(id); };
  const unidades = $(".form-unidades", celda);
  if (unidades) {
    unidades.addEventListener("submit", async (e) => {
      e.preventDefault();
      const accion = e.submitter?.dataset.accion || "gastar-unidades";
      const f = new FormData(unidades);
      try {
        await api(`/productos/${id}/${accion}`, { method: "POST", body: JSON.stringify({ cantidad: Number(f.get("unidades")), nota: f.get("nota") }) });
        await refrescar();
      } catch (err) { $(".error", unidades).textContent = err.message; }
    });
    $("[data-quitar-unidades]", unidades)?.addEventListener("click", async () => {
      try {
        await api(`/productos/${id}`, { method: "PATCH", body: JSON.stringify({ unidades_por_envase: null }) });
        await refrescar();
      } catch (err) { $(".error", unidades).textContent = err.message; }
    });
  }
  const dividir = $(".form-dividir", celda);
  if (dividir) dividir.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/productos/${id}`, { method: "PATCH", body: JSON.stringify({ unidades_por_envase: Number(new FormData(dividir).get("n")) }) });
      await refrescar();
    } catch (err) { $(".error", dividir).textContent = err.message; }
  });
  try {
    const movs = await api(`/productos/${id}/movimientos`);
    const rotulo = { apertura: "envase abierto", unidades: "unidades gastadas" };
    $(".movimientos", celda).innerHTML = movs.length ? movs.slice(0, 10).map((m) =>
      `${new Date(m.fecha).toLocaleDateString("es-ES")} · ${esc(rotulo[m.tipo] || m.tipo)} ${m.cantidad} → quedan ${m.existencias_despues}${m.sueltas_despues != null ? ` + ${m.sueltas_despues} sueltas` : ""} · ${esc(m.usuaria)}${m.nota ? ` · ${esc(m.nota)}` : ""}`).join("<br>") : "Sin movimientos todavía.";
  } catch (err) { $(".movimientos", celda).textContent = err.message; }
}

async function guardarProducto(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const datos = { nombre: f.get("nombre"), uso_interno: f.get("uso_interno") === "on" };
  for (const c of ["categoria", "proveedor", "referencia", "codigo_barras"]) datos[c] = f.get(c) || "";
  for (const c of ["precio", "precio_coste", "iva", "stock_minimo"]) if (f.get(c) !== "") datos[c] = Number(f.get(c));
  try {
    await api("/productos", { method: "POST", body: JSON.stringify(datos) });
    e.target.reset();
    e.target.hidden = true;
    cargarCatalogo();
  } catch (err) { $(".error", e.target).textContent = err.message; }
}

// --- Bonos ---------------------------------------------------------------------

function filaBono(b, conClienta = true) {
  const caduca = b.dias_para_caducar;
  const aviso = b.vigente && caduca != null && caduca <= 30 ? ` <span class="etiqueta aviso">caduca en ${caduca} d</span>` : "";
  return `<tr class="${b.vigente ? "" : "inactiva"}">
    ${conClienta ? `<td>${esc(b.clienta || "Sin ficha")}</td>` : ""}
    <td>${esc(b.nombre)}<br><small class="nota">${b.fecha ? `vendido ${fechaCorta(b.fecha)}` : ""}</small></td>
    <td>${b.servicios.map((x) => `${esc(x.servicio)}: <b>${x.restantes ?? "?"}</b> <small class="nota">(gastadas ${x.consumidas})</small>`).join("<br>")}</td>
    <td>${b.caducidad ? fechaCorta(b.caducidad) : "Sin caducidad"}${aviso}</td>
    <td>${b.vigente ? "Vigente" : b.consumido ? "Gastado" : "Caducado"}</td></tr>`;
}

async function cargarBonos() {
  $("#caja-importar-bonos").hidden = !esAdmin();
  const f = $("#filtro-bonos").value;
  const params = new URLSearchParams({ vigentes: f !== "todos" });
  if (f === "caducan") params.set("caducan_en_dias", 30);
  const t = $("#buscar-bonos").value.trim();
  if (t) params.set("buscar", t);
  const caja = $("#bonos");
  let datos;
  try { datos = await api(`/bonos?${params}`); } catch (err) { return error(caja, err); }
  $("#bonos-resumen").innerHTML = `
    <div class="cifra"><b>${numero(datos.total)}</b><span>bonos</span></div>
    <div class="cifra"><b>${numero(datos.sesiones_pendientes)}</b><span>sesiones por hacer</span></div>`;
  caja.innerHTML = datos.bonos.length ? `
    <table class="tabla"><thead><tr><th>Cliente</th><th>Bono</th><th>Le quedan</th><th>Caduca</th><th>Estado</th></tr></thead>
    <tbody>${datos.bonos.map((b) => filaBono(b)).join("")}</tbody></table>
    ${datos.total > datos.bonos.length ? `<p class="nota">Se ven ${datos.bonos.length} de ${datos.total}. Busca para afinar.</p>` : ""}`
    : `<p class="vacio">No hay bonos${t ? " con esa búsqueda" : ""}. Se traen de Koibox cliente a cliente (abajo) o de la copia JSON de ventas.</p>`;
  if (esAdmin()) estadoImportarBonos();
}

async function buscarClientaBonos() {
  const t = $("#buscar-clienta-bonos").value.trim();
  const ul = $("#clientas-bonos");
  if (t.length < 2) { ul.innerHTML = ""; return; }
  let lista;
  try { lista = await api(`/clientas?q=${encodeURIComponent(t)}`); } catch (err) { ul.innerHTML = `<li class="error">${esc(err.message)}</li>`; return; }
  ul.innerHTML = lista.slice(0, 15).map((c) => `
    <li><span>${esc(c.nombre)} <small class="nota">${esc(c.movil || "")}</small></span>
      ${c.koibox_id ? `<button class="secundario" data-leer-bonos="${c.id}">Leer de Koibox</button>` : `<small class="nota">sin enlace con Koibox</small>`}
      <div class="bonos-de-clienta" id="bonos-clienta-${c.id}"></div></li>`).join("") || `<li class="nota">Ningún cliente con esa búsqueda.</li>`;
  $$("[data-leer-bonos]", ul).forEach((b) => b.addEventListener("click", async () => {
    const id = b.dataset.leerBonos;
    const caja = $(`#bonos-clienta-${id}`);
    b.disabled = true;
    caja.textContent = "Leyendo de Koibox…";
    try {
      const bonos = await api(`/clientas/${id}/bonos/koibox`, { method: "POST" });
      caja.innerHTML = bonos.length ? `<table class="tabla"><tbody>${bonos.map((x) => filaBono(x, false)).join("")}</tbody></table>` : `<p class="nota">No tiene bonos en Koibox.</p>`;
      cargarBonos();
    } catch (err) { caja.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
    b.disabled = false;
  }));
}

async function importarBonos(e) {
  e.preventDefault();
  const boton = $("button", e.target);
  boton.disabled = true;
  $("#estado-importar-bonos").textContent = "Subiendo el archivo… (puede tardar con 200 MB)";
  try {
    const r = await fetch(`${API}/importar/bonos-json`, { method: "POST", body: new FormData(e.target), headers: { Authorization: `Bearer ${localStorage.getItem("pase")}` } });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Error ${r.status}`);
    e.target.reset();
    vigilarImportacion();
  } catch (err) { $("#estado-importar-bonos").textContent = err.message; }
  boton.disabled = false;
}

async function estadoImportarBonos() {
  let lista;
  try { lista = await api("/importar/bonos-json"); } catch { return null; }
  const u = lista[0];
  if (!u) return null;
  const r = u.resumen || {};
  $("#estado-importar-bonos").textContent = !u.fin ? `Importando… ${numero(r.ventas_leidas)} ventas leídas`
    : u.ok ? `Última importación: ${numero(r.bonos)} bonos de ${numero(r.ventas_leidas)} ventas${r.lineas_sin_clienta ? ` (${numero(r.lineas_sin_clienta)} líneas sin ficha de cliente)` : ""}.`
      : `La última importación falló: ${u.error}`;
  return u;
}

function vigilarImportacion() {
  const t = setInterval(async () => {
    const u = await estadoImportarBonos();
    if (!u || u.fin) { clearInterval(t); cargarBonos(); }
  }, 3000);
}

// --- Horarios ------------------------------------------------------------------

function moverSemana(dias) {
  const d = new Date(mod.semana + "T12:00:00");
  d.setDate(d.getDate() + dias);
  mod.semana = d.toISOString().slice(0, 10);
  cargarHorarios(false);
}

async function cargarHorarios(conPlantilla = true) {
  const caja = $("#horarios");
  let datos;
  try { datos = await api(`/horarios/semana?fecha=${mod.semana}`); } catch (err) { return error(caja, err); }
  mod.datosSemana = datos;
  $("#titulo-semana").textContent = `Semana ${datos.semana} · ${fechaCorta(datos.dias[0])} – ${fechaCorta(datos.dias[6])}`;
  const hoy = hoyISO();
  caja.innerHTML = `
    <table class="tabla horarios">
      <thead><tr><th>Profesional</th>${datos.dias.map((d) => `<th class="${d === hoy ? "hoy" : ""}">${esc(fechaLarga(d))}</th>`).join("")}<th>Semana</th></tr></thead>
      <tbody>${datos.profesionales.map((p) => `
        <tr><td><span class="muestra" style="background:${/^#[0-9a-f]{3,8}$/i.test(p.color) ? p.color : "transparent"}"></span><b>${esc(p.profesional)}</b>${p.sin_horario ? `<br><small class="nota">sin horario</small>` : ""}${puedeHorarios() ? `<br><button class="secundario pequeno" data-editar-horario="${p.profesional_id}">Editar</button>` : ""}</td>
        ${p.dias.map((d) => `<td class="${d.trabaja ? "" : "libra"} ${d.fecha === hoy ? "hoy" : ""}">
          ${d.centro ? `<small class="nota">🏬 ${esc(d.centro)}</small><br>` : ""}${d.ausencia ? `<div class="ausente">🏖 ${esc(TIPOS_AUSENCIA[d.ausencia.tipo] || "Ausente")}${d.ausencia.nota ? ` · ${esc(d.ausencia.nota)}` : ""}</div>` : d.trabaja ? d.tramos.map((t) => `${esc(t[0])}–${esc(t[1])}`).join("<br>") : `<small class="nota">Libra</small>`}
          ${d.bloqueos.map((b) => `<div class="bloqueo">⛔ ${esc(b.inicio || "")}–${esc(b.fin || "")} ${esc(b.titulo)}</div>`).join("")}
          ${d.citas ? `<div class="ocupacion" title="${d.minutos_citas} min de citas de ${d.minutos_turno} min de turno">
            <span style="width:${Math.min(d.ocupacion_pct ?? 100, 100)}%"></span></div><small class="nota">${d.citas} citas${d.ocupacion_pct != null ? ` · ${d.ocupacion_pct} %` : ""}</small>` : ""}
        </td>`).join("")}
        <td>${numero(p.horas_semana, 1)} h${p.ocupacion_pct != null ? `<br><small class="nota">${p.ocupacion_pct} % ocupado</small>` : ""}</td></tr>`).join("")}
      </tbody>
    </table>`;
  if (typeof montarEdicionHorarios === "function") montarEdicionHorarios(caja);
}

// --- Cifras (estadísticas) ----------------------------------------------------------

function iso(d) { return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); }

function periodo(tipo) {
  const h = new Date();
  let desde = new Date(h.getFullYear(), h.getMonth(), 1), hasta = h;
  if (tipo === "mes-pasado") { desde = new Date(h.getFullYear(), h.getMonth() - 1, 1); hasta = new Date(h.getFullYear(), h.getMonth(), 0); }
  if (tipo === "anio") desde = new Date(h.getFullYear(), 0, 1);
  $("#cifras-desde").value = iso(desde);
  $("#cifras-hasta").value = iso(hasta);
}

function variacion(ahora, antes) {
  if (!antes) return "";
  const p = Math.round((ahora - antes) / Math.abs(antes) * 100);
  return `<small class="${p >= 0 ? "sube" : "baja"}">${p >= 0 ? "▲" : "▼"} ${Math.abs(p)} % vs año anterior</small>`;
}

function tablaImportes(titulo, filas, columnas) {
  if (!filas.length) return "";
  const max = Math.max(...filas.map((f) => Math.abs(f.importe || 0)), 1);
  return `<div class="tarjeta bloque-cifras"><h4>${esc(titulo)}</h4><table class="tabla"><tbody>${filas.map((f) => `
    <tr><td>${esc(f.nombre ?? f.mes ?? f.estado)}</td>
      ${columnas.map((c) => `<td class="num">${c === "importe" ? euros(f[c]) : numero(f[c])}</td>`).join("")}
      ${f.importe != null ? `<td class="barra-celda"><span style="width:${Math.abs(f.importe) / max * 100}%"></span></td>` : ""}</tr>`).join("")}
  </tbody></table></div>`;
}

async function cargarCifras() {
  if (!$("#cifras-desde").value) periodo("mes");
  const caja = $("#cifras");
  caja.innerHTML = `<p class="nota">Calculando…</p>`;
  let d;
  $$("#vista-cifras [data-iva]").forEach((b) => b.classList.toggle("activa", (b.dataset.iva === "si") === mod.conIva));
  try { d = await api(`/estadisticas?desde=${$("#cifras-desde").value}&hasta=${$("#cifras-hasta").value}&con_iva=${mod.conIva}`); } catch (err) { return error(caja, err); }
  const a = d.anio_anterior || {};
  caja.innerHTML = `
    <div class="cifras-fila">
      <div class="cifra"><b>${euros(d.facturacion)}</b><span>facturación ${d.con_iva ? "con IVA" : "sin IVA"}</span>${variacion(d.facturacion, a.facturacion)}</div>
      <div class="cifra"><b>${numero(d.tickets)}</b><span>tickets</span>${variacion(d.tickets, a.tickets)}</div>
      <div class="cifra"><b>${euros(d.ticket_medio)}</b><span>ticket medio</span>${variacion(d.ticket_medio, a.ticket_medio)}</div>
      <div class="cifra"><b>${numero(d.clientas_atendidas)}</b><span>clientes</span>${variacion(d.clientas_atendidas, a.clientas_atendidas)}</div>
      <div class="cifra"><b>${numero(d.clientas_nuevas)}</b><span>nuevas</span>${variacion(d.clientas_nuevas, a.clientas_nuevas)}</div>
      <div class="cifra"><b>${numero(d.citas.total)}</b><span>citas en agenda</span></div>
      ${d.devoluciones ? `<div class="cifra"><b>${euros(d.devoluciones)}</b><span>devoluciones</span></div>` : ""}
    </div>
    <div class="rejilla-cifras">
      ${tablaImportes("Por mes", d.por_mes.map((m) => ({ nombre: m.mes, importe: m.importe })), ["importe"])}
      ${tablaImportes("Hecho por (producción)", d.hecho_por, ["importe", "servicios"])}
      ${tablaImportes("Cobrado por", d.cobrado_por, ["importe", "tickets"])}
      ${tablaImportes("Por forma de pago", d.por_forma_pago, ["importe"])}
      ${tablaImportes("Por familia", d.por_familia, ["importe"])}
      ${tablaImportes("Servicios más hechos", d.servicios_top, ["veces", "importe"])}
      ${d.citas.por_estado.length ? `<div class="tarjeta bloque-cifras"><h4>Citas por estado</h4><table class="tabla"><tbody>${d.citas.por_estado.map((e) =>
        `<tr><td>${esc(e.estado)}</td><td class="num">${numero(e.citas)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    </div>
    ${d.importes_por_linea_estimados ? `<p class="nota">«Hecho por», «Por familia» y «Servicios más hechos» son aproximados: en las ventas que vienen de la copia JSON de Koibox solo el total del ticket es exacto, y el importe de cada línea se reparte por precio de catálogo.</p>` : ""}
    ${d.tickets ? "" : `<p class="vacio">No hay ventas importadas en estas fechas. Se importan en Configuración → Importar.</p>`}`;
}

function cifrasPanel(cual) {
  $$("[data-cifras-panel]").forEach((b) => b.classList.toggle("activa", b.dataset.cifrasPanel === cual));
  for (const p of ["cifras", "mensual", "perdidas"]) $(`#cifras-panel-${p}`).hidden = p !== cual;
  if (cual === "cifras") cargarCifras();
  if (cual === "mensual") cargarMensual();
  if (cual === "perdidas") cargarPerdidas();
}

const MESES_CORTOS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];

async function cargarMensual() {
  const caja = $("#mensual");
  caja.innerHTML = `<p class="nota">Calculando…</p>`;
  let d;
  try { d = await api("/estadisticas/mensual"); } catch (err) { return error(caja, err); }
  const max = Math.max(1, ...d.anios.flatMap((a) => a.meses.map((m) => m || 0)));
  const maxAnio = Math.max(1, ...d.anios.map((a) => a.total));
  const ajustes = new Set(d.ajustados.map((x) => x.mes));
  const filas = [...d.anios].reverse().map((a) => `<tr><th>${a.anio}</th>${a.meses.map((m, i) => {
    const clave = `${a.anio}-${String(i + 1).padStart(2, "0")}`;
    const aj = ajustes.has(clave);
    return `<td class="num${aj ? " ajustado" : ""}" style="background:rgba(230,80,140,${m ? (m / max * 0.55).toFixed(2) : 0})"${aj ? ' title="Ajustado: se han quitado bonos metidos a mano"' : ""}>${m == null ? "—" : numero(Math.round(m))}${aj ? "*" : ""}</td>`;
  }).join("")}<td class="num"><b>${numero(Math.round(a.total))}</b></td></tr>`).join("");
  caja.innerHTML = `<div class="tabla-ancha"><table class="tabla tabla-mensual"><thead><tr><th>Año</th>${MESES_CORTOS.map((m) => `<th>${m}</th>`).join("")}<th>Total</th></tr></thead><tbody>${filas}</tbody></table></div>
    <div class="tarjeta bloque-cifras"><h4>Total por año</h4><table class="tabla"><tbody>${d.anios.map((a) => `<tr><td>${a.anio}${String(a.anio) === d.mes_en_curso.slice(0, 4) ? " (en curso)" : ""}</td><td class="num">${euros(a.total)}</td><td class="barra-celda"><span style="width:${a.total / maxAnio * 100}%"></span></td></tr>`).join("")}</tbody></table></div>
    ${d.ajustados.length ? `<p class="nota">* Mes ajustado: se han quitado los bonos metidos a mano que duplicaban ventas (${d.ajustados.map((x) => `${x.mes}: ${euros(x.ajuste)}`).join("; ")}). Hasta 2023 viene de Flowww y «Facturaciones anuales»; desde 2024, de las ventas de Koibox.</p>` : ""}`;
}

async function cargarPerdidas() {
  const caja = $("#perdidas");
  let d;
  try { d = await api(`/marketing/clientas-perdidas?meses=${$("#perdidas-meses").value}&minimo_visitas=${$("#perdidas-visitas").value}&limite=100`); } catch (err) { return error(caja, err); }
  caja.innerHTML = d.clientas.length ? `<p class="nota">${numero(d.total)} clientes. Ordenados por lo que han gastado; se ven las 100 primeras. OlivIA no les escribe: una campaña la decides tú.</p>
    <table class="tabla"><thead><tr><th>Cliente</th><th>Móvil</th><th>Última visita</th><th>Visitas</th><th>Gastado</th><th>Publicidad</th></tr></thead><tbody>
    ${d.clientas.map((c) => `<tr><td>${esc(c.nombre)}</td><td>${esc(c.movil)}</td><td>${fechaCorta(c.ultima_visita)}</td><td>${c.visitas}</td><td>${euros(c.gastado)}</td><td>${c.acepta_publicidad ? "Acepta" : "No"}</td></tr>`).join("")}
    </tbody></table>` : `<p class="nota">Ninguna con estos criterios (o aún no hay ventas importadas).</p>`;
}

// --- Bonos dentro de la ficha (la llama cargarFicha de app.js) ------------------------

async function pintarBonosFicha(clientaId, destino) {
  const caja = document.createElement("div");
  caja.className = "bonos-ficha";
  caja.innerHTML = `<h4>Bonos</h4><p class="nota">Cargando…</p>`;
  destino.appendChild(caja);
  const pintar = (bonos, leidoAhora = false) => {
    const vigentes = bonos.filter((b) => b.vigente);
    caja.innerHTML = `<h4>Bonos</h4>
      ${vigentes.map((b) => `<div class="cita-linea"><b>${esc(b.nombre)}</b>
        <div class="estado">${b.servicios.map((x) => `${esc(x.servicio)}: le quedan <b>${x.restantes ?? "?"}</b>`).join(" · ")}
        ${b.caducidad ? ` · caduca ${fechaCorta(b.caducidad)}` : ""}${b.dias_para_caducar != null && b.dias_para_caducar <= 30 ? ` <span class="etiqueta aviso">${b.dias_para_caducar} d</span>` : ""}
        · <button class="enlace ver-sesiones" data-bono="${b.id}">Ver sesiones</button></div></div>`).join("")
        || `<p class="nota">${bonos.length ? "Ningún bono vigente." : "Sin bonos guardados."}${leidoAhora ? " (leído de Koibox ahora)" : ""}</p>`}
      <button class="enlace leer-bonos">Leer de Koibox</button>`;
    $$(".ver-sesiones", caja).forEach((x) => x.addEventListener("click", () => verSesionesBono(Number(x.dataset.bono), recargar)));
    $(".leer-bonos", caja).addEventListener("click", async (e) => {
      e.target.disabled = true;
      e.target.textContent = "Leyendo…";
      try { pintar(await api(`/clientas/${clientaId}/bonos/koibox`, { method: "POST" }), true); } catch (err) {
        e.target.disabled = false;
        e.target.textContent = `No se pudo: ${err.message}`;
      }
    });
  };
  const recargar = async () => { try { pintar(await api(`/clientas/${clientaId}/bonos`)); } catch { /* se queda como está */ } };
  try { pintar(await api(`/clientas/${clientaId}/bonos`)); } catch (err) { caja.innerHTML = `<h4>Bonos</h4><p class="error">${esc(err.message)}</p>`; }
}

// «Ver sesiones» de un bono (como Koibox): cada sesión gastada, iniciales y restantes por servicio, y deshacer
async function verSesionesBono(bonoId, alCambiar) {
  let d;
  try { d = await api(`/bonos/${bonoId}/sesiones`); } catch (err) { alert(err.message); return; }
  const caja = ventanaCaja(`Sesiones del bono · ${esc(d.nombre)}`, `
    <table class="tabla"><thead><tr><th>Fecha</th><th class="num">Cantidad</th><th>Servicio</th><th>Hecha por</th><th></th></tr></thead><tbody>
    ${d.sesiones.map((x) => `<tr${x.deshecha ? ' style="opacity:.5;text-decoration:line-through"' : ""}><td>${esc(new Date(x.fecha).toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" }))}</td>
      <td class="num">${x.cantidad}</td><td>${esc(x.servicio)}</td><td>${esc(x.profesional || x.por || "")}</td>
      <td>${x.deshecha ? "deshecha" : `<button class="enlace deshacer-ses" data-id="${x.id}" title="Devolver la sesión al bono">↩ Deshacer</button>`}</td></tr>`).join("")
      || `<tr><td colspan="5" class="vacio">Aún no se ha gastado ninguna desde OlivIA.</td></tr>`}
    </tbody></table>
    <table class="tabla"><thead><tr><th>Servicio</th><th class="num">Sesiones iniciales</th><th class="num">Restantes</th><th class="num">Gastadas antes de OlivIA</th></tr></thead><tbody>
    ${d.servicios.map((x) => `<tr><td>${esc(x.servicio)}</td><td class="num">${x.iniciales ?? "?"}</td><td class="num"><b>${x.restantes ?? "?"}</b></td><td class="num">${x.anteriores}</td></tr>`).join("")}
    </tbody></table><p class="error" id="ses-err" role="alert"></p>`, "", "cj-media");
  $$(".deshacer-ses", caja).forEach((b) => b.addEventListener("click", async () => {
    if (!window.confirm("¿Devolver esta sesión al bono?")) return;
    try { await api(`/bonos-olivia/sesiones/${b.dataset.id}/deshacer`, { method: "POST" }); cerrarNueva(); alCambiar?.(); verSesionesBono(bonoId, alCambiar); }
    catch (err) { $("#ses-err", caja).textContent = err.message; }
  }));
}
