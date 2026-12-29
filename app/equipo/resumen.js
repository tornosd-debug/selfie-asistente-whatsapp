// Configuración › Resumen (primera pestaña): un botón grande con fondo por cada pestaña de Configuración, como en la portada de Marketing.
(function () {
  "use strict";
  const admin = () => Boolean(estado.yo && estado.yo.rol === "admin");
  // Fondos: los mismos de Marketing (img/marketing/*.jpg) hasta tener los propios de Configuración.
  const INFO = {
    catalogo: ["Catálogo", "Servicios, productos, bonos y packs.", "campanas"],
    horarios: ["Horarios", "Turnos, vacaciones y huecos del equipo.", "cumple"],
    tickets: ["Tickets", "Caja propia y tickets de venta.", "tarjetas"],
    personal: ["Personal", "Fichas de las trabajadoras y sus documentos.", "app"],
    control: ["Control", "Gastos, proveedores y nóminas.", "embudo"],
    asistencia: ["Asistencia", "Fichaje y jornada del equipo.", "resenas"],
    cuentas: ["Cuentas", "Accesos del equipo y perfiles.", "web"],
    llamadas: ["Llamadas", "Centralita y agente de voz.", "instagram"],
    tareas: ["Tareas", "Lo que OlivIA hace sola y cuándo.", "fondos"],
    importacion: ["Importación", "Traer clientes de Koibox.", "campanas"],
    consentimientos: ["Consentimientos", "Textos que firman las clientas.", "resenas"],
    gestoria: ["Gestoría", "Hoja de facturas para la gestoría y su clave de Google.", "tarjetas"],
    claves: ["Claves API", "Clave para conectar otros programas desde fuera.", "instagram"],
    sincro: ["Sincro contactos", "Clientas en los contactos de Google.", "web"],
  };
  function pintarResumen() {
    const caja = $("#resumen-config");
    const claves = $$("#vista-cuentas .config-pestanas button[data-config]").map((b) => b.dataset.config)
      .filter((v) => v !== "equipo" && INFO[v] && (admin() || !$(`#vista-cuentas [data-config=${v}][data-solo-propietaria]`)));
    caja.innerHTML = claves.map((v) => `<button class="mk-tarjeta mk-fondo mk-f-${INFO[v][2]}" data-ir="${v}"><b>${INFO[v][0]}</b><span>${INFO[v][1]}</span></button>`).join("");
    $$("button", caja).forEach((x) => x.addEventListener("click", () => irA(x.dataset.ir)));
  }
  $$(".config-pestanas [data-config=equipo]").forEach((b) => { b.textContent = "Resumen"; });
  CARGAR_VISTA.equipo = pintarResumen;
})();
