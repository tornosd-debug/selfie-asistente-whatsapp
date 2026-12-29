(() => {
  const $ = (id) => document.getElementById(id);
  const menu = $("menu");
  if (menu) menu.onclick = () => menu.setAttribute("aria-expanded", $("links").classList.toggle("open"));

  const revs = $("revs");
  if (revs) {
    const paso = (d) => revs.scrollBy({ left: d * revs.clientWidth * 0.8, behavior: "smooth" });
    $("rprev").onclick = () => paso(-1);
    $("rnext").onclick = () => paso(1);
    revs.addEventListener("keydown", (e) => { if (e.key === "ArrowRight") paso(1); if (e.key === "ArrowLeft") paso(-1); });
  }

  const quitar = (s) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  const pq = $("pq");
  if (pq) {
    const grupos = [...document.querySelectorAll(".grupo")];
    const tabs = [...document.querySelectorAll("#tabs button")];
    let activa = "";
    const pintar = () => {
      const q = quitar(pq.value.trim());
      let visibles = 0;
      grupos.forEach((g) => {
        let n = 0;
        g.querySelectorAll("tbody tr").forEach((tr) => {
          const ok = !q || quitar(tr.cells[0].textContent).includes(q);
          tr.hidden = !ok; if (ok) n++;
        });
        const ver = n > 0 && (q || !activa || g.dataset.g === activa);
        g.hidden = !ver; if (ver) visibles++;
      });
      tabs.forEach((b) => b.setAttribute("aria-pressed", String(!q && b.dataset.t === activa)));
      $("sin").hidden = visibles > 0;
    };
    tabs.forEach((b) => (b.onclick = () => { activa = activa === b.dataset.t ? "" : b.dataset.t; pq.value = ""; pintar(); }));
    pq.oninput = pintar;
    pintar();
  }

  const montos = $("gamt");
  if (montos) {
    const para = $("gto");
    const pintar = () => {
      const a = montos.querySelector('[aria-pressed="true"]').dataset.g;
      const a2 = para.value.trim();
      $("gval").textContent = a + " €";
      $("gname").textContent = a2 ? "Para " + a2 : "Tarjeta regalo";
      $("gbtn").href = "https://wa.me/34954424813?text=" + encodeURIComponent("Hola, quiero una tarjeta regalo de " + a + " €" + (a2 ? " para " + a2 : ""));
    };
    montos.onclick = (e) => {
      const b = e.target.closest("[data-g]"); if (!b) return;
      montos.querySelectorAll("[data-g]").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); pintar();
    };
    para.oninput = pintar;
  }

  // Promoción vigente (campañas de OlivIA aprobadas con «mostrar en la web»): una franja encima de la página
  // En selfie-beauty.com (hosting estático) la API de OlivIA está en Railway
  const API = /(^|\.)selfie-beauty\.com$/.test(location.hostname) ? "https://selfie-asistente-whatsapp-production.up.railway.app" : "";
  fetch(API + "/api/v1/publico/promocion").then((r) => (r.ok ? r.json() : null)).then((p) => {
    if (!p || !p.activa) return;
    const a = document.createElement("a");
    a.className = "promo";
    a.href = "/reservar/";
    a.setAttribute("aria-label", p.titulo + (p.oferta ? ". " + p.oferta : ""));
    const img = document.createElement("img");
    img.src = API + "/api/v1/publico/promocion/banner?id=" + p.id;
    img.alt = p.titulo + (p.oferta ? ". " + p.oferta : "");
    img.width = 1600; img.height = 520;
    a.appendChild(img);
    document.body.insertBefore(a, document.body.firstChild);
  }).catch(() => {});

  // Condiciones del 10 % de bienvenida: el asterisco abre un globo con el texto completo
  const globo = $("cond-globo");
  if (globo) {
    const botones = [...document.querySelectorAll(".cond")];
    const cerrar = () => { globo.hidden = true; botones.forEach((b) => b.setAttribute("aria-expanded", "false")); };
    botones.forEach((b) => b.addEventListener("click", (e) => {
      e.stopPropagation();
      const abierto = !globo.hidden && b.getAttribute("aria-expanded") === "true";
      cerrar();
      if (abierto) return;
      globo.hidden = false;
      b.setAttribute("aria-expanded", "true");
      const r = b.getBoundingClientRect();
      const x = Math.max(12, Math.min(r.left + window.scrollX - 8, window.scrollX + document.documentElement.clientWidth - globo.offsetWidth - 12));
      globo.style.left = x + "px";
      globo.style.top = (r.bottom + window.scrollY + 8) + "px";
    }));
    document.addEventListener("click", (e) => { if (!globo.contains(e.target)) cerrar(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") cerrar(); });
  }
})();
