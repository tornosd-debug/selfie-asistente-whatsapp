// Configuración › Importación y Consentimientos (solo la propietaria): pestañas propias, antes dentro de «Equipo e importación».
// Su contenido vive en #vista-importacion y #vista-consentimientos del index; aquí se añaden los botones a todas las barras.
(function montarPestanasConfig() {
  "use strict";
  const admin = () => Boolean(estado.yo && estado.yo.rol === "admin");
  const NUEVAS = [["importacion", "Importación"], ["consentimientos", "Consentimientos"], ["gestoria", "Gestoría"], ["sincro", "Sincro contactos"], ["claves", "Claves API"], ["pruebas", "Pruebas"]];
  $$(".config-pestanas").forEach((barra) => {
    for (const [v, t] of NUEVAS) {
      if ($(`[data-config=${v}]`, barra)) continue;
      const b = document.createElement("button");
      b.className = "secundario"; b.dataset.config = v; b.dataset.soloPropietaria = ""; b.textContent = t;
      b.hidden = !admin();
      barra.appendChild(b);
    }
    $$("button[data-config]", barra).forEach((b) => { b.onclick = () => irA(b.dataset.config); });
  });
  const modelo = $("#vista-cuentas .config-pestanas");
  for (const [v] of NUEVAS) {
    const copia = modelo.cloneNode(true);
    $$("button", copia).forEach((b) => { b.classList.toggle("activa", b.dataset.config === v); b.onclick = () => irA(b.dataset.config); });
    $(`#vista-${v}`).insertAdjacentElement("afterbegin", copia);
  }
  // Se muestran u ocultan con el rol, como las demás pestañas de la propietaria
  new MutationObserver(() => $$("[data-config=importacion],[data-config=consentimientos],[data-config=gestoria],[data-config=sincro],[data-config=claves],[data-config=pruebas]").forEach((b) => { b.hidden = !admin(); }))
    .observe($("#nav-equipo"), { attributes: true, attributeFilter: ["hidden"] });
})();
