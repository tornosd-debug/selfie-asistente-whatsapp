// Configuración › Cuentas (solo la propietaria): las cuentas del equipo, su móvil para crear la clave por SMS y los perfiles.
// El contenido (tabla y formulario) vive en #vista-cuentas del index; aquí solo se añade la pestaña en todas las pantallas de Configuración.

(function montarCuentas() {
  const CONFIG = [["equipo", "Equipo e importación"], ["catalogo", "Catálogo"], ["horarios", "Horarios"], ["tickets", "Tickets"],
    ["personal", "Personal"], ["control", "Control"], ["asistencia", "Asistencia"], ["cuentas", "Cuentas"]];
  const admin = () => Boolean(estado.yo && estado.yo.rol === "admin");
  $("#vista-cuentas").insertAdjacentHTML("afterbegin", `<div class="pestanas config-pestanas">${CONFIG.map(([v, t]) =>
    `<button class="secundario${v === "cuentas" ? " activa" : ""}" data-config="${v}" data-solo-propietaria>${t}</button>`).join("")}</div>`);
  $$("#vista-cuentas [data-config]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.config)));
  for (const [v] of CONFIG) {
    if (v === "cuentas") continue;
    const barra = $(`#vista-${v} .config-pestanas`);
    if (!barra || $("[data-config=cuentas]", barra)) continue;
    const b = document.createElement("button");
    b.className = "secundario"; b.dataset.config = "cuentas"; b.dataset.soloPropietaria = ""; b.textContent = "Cuentas";
    b.hidden = !admin();
    b.addEventListener("click", () => irA("cuentas"));
    barra.appendChild(b);
  }
})();
