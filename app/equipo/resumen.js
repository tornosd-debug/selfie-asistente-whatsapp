// Configuración › Resumen (primera pestaña): un botón grande por cada pestaña de Configuración, con icono y fondo propio (Canva),
// como en la portada de Marketing. Además mantiene la barra de pestañas de TODAS las pantallas de Configuración completa y en el mismo orden.
(function () {
  "use strict";
  const admin = () => Boolean(estado.yo && estado.yo.rol === "admin");
  // clave: [título, descripción, icono, ¿tiene fondo en img/config/<clave>.jpg?]
  const INFO = {
    catalogo: ["Catálogo", "Servicios, productos, bonos y packs.", "🛍️", true],
    horarios: ["Horarios", "Turnos, vacaciones y huecos del equipo.", "🕒", true],
    tickets: ["Tickets", "Caja propia y tickets de venta.", "🧾", true],
    personal: ["Personal", "Fichas de las trabajadoras y sus documentos.", "👥", true],
    control: ["Control", "Gastos, proveedores y nóminas.", "📊", true],
    asistencia: ["Asistencia", "Fichaje y jornada del equipo.", "⏱️", true],
    cuentas: ["Cuentas", "Accesos del equipo y perfiles.", "🔐", true],
    llamadas: ["Llamadas", "Centralita y agente de voz.", "📞", true],
    tareas: ["Tareas", "Lo que OlivIA hace sola y cuándo.", "✅", true],
    importacion: ["Importación", "Traer clientes de Koibox.", "📥", true],
    consentimientos: ["Consentimientos", "Textos que firman las clientas.", "✍️", true],
    gestoria: ["Gestoría", "Hoja de facturas para la gestoría y su clave de Google.", "📑", true],
    sincro: ["Sincro contactos", "Clientas en los contactos de Google.", "📇", true],
    claves: ["Claves API", "Las claves de los servicios conectados.", "🔑", true],
    pruebas: ["Pruebas", "Borrar fichas y citas de prueba.", "🧹", true],
  };
  const ORDEN = ["equipo", "catalogo", "horarios", "tickets", "personal", "control", "asistencia", "cuentas", "llamadas", "tareas",
    "importacion", "consentimientos", "gestoria", "sincro", "claves", "pruebas"];
  const pos = (v) => { const i = ORDEN.indexOf(v); return i < 0 ? 99 : i; };

  // Todas las barras con todas las pestañas, en el mismo orden
  function sincronizarBarras() {
    const barras = $$(".config-pestanas");
    const modelo = new Map();
    for (const barra of barras) for (const b of $$("button[data-config]", barra)) if (!modelo.has(b.dataset.config)) modelo.set(b.dataset.config, b);
    for (const barra of barras) {
      for (const [v, m] of modelo) {
        if ($(`[data-config=${v}]`, barra)) continue;
        const b = m.cloneNode(true);
        b.classList.remove("activa");
        barra.appendChild(b);
      }
      $$("button[data-config]", barra).sort((a, b) => pos(a.dataset.config) - pos(b.dataset.config)).forEach((b) => {
        if (b.dataset.config === "equipo") b.textContent = "Resumen";
        b.onclick = () => irA(b.dataset.config);
        if (b.hasAttribute("data-solo-propietaria")) b.hidden = !admin();
        barra.appendChild(b);
      });
    }
  }

  function pintarResumen() {
    sincronizarBarras();
    const caja = $("#resumen-config");
    const claves = $$("#vista-cuentas .config-pestanas button[data-config]").map((b) => b.dataset.config)
      .filter((v) => v !== "equipo" && INFO[v] && !$(`#vista-cuentas [data-config=${v}]`).hidden);
    caja.innerHTML = claves.map((v) => `<button class="mk-tarjeta mk-fondo cfg-tarjeta" data-ir="${v}"
      ${INFO[v][3] ? `style="background-image: linear-gradient(90deg, rgba(255,255,255,.9) 38%, rgba(255,255,255,.1)), url(img/config/${v}.jpg)"` : ""}>
      <span class="cfg-icono" aria-hidden="true">${INFO[v][2]}</span><b>${INFO[v][0]}</b><span>${INFO[v][1]}</span></button>`).join("");
    $$("button", caja).forEach((x) => x.addEventListener("click", () => irA(x.dataset.ir)));
  }

  // Otras pestañas se añaden desde otros scripts: se completa la barra cada vez que se cambia de apartado
  const irAOriginal = irA;
  irA = function (vista) { sincronizarBarras(); return irAOriginal(vista); };
  sincronizarBarras();
  CARGAR_VISTA.equipo = pintarResumen;
})();
