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
    const API_G = /(^|\.)selfie-beauty\.com$/.test(location.hostname) ? "https://app.selfie-beauty.com" : "";
    const para = $("gto"), lista = $("glist"), msg = $("gmsg");
    const elegidos = () => [...lista.querySelectorAll("input:checked")];
    const pintar = () => {
      const a = montos.querySelector('[aria-pressed="true"]').dataset.g;
      const a2 = para.value.trim();
      const ch = elegidos();
      const fam = {}; ch.forEach((x) => { fam[x.dataset.c] = (fam[x.dataset.c] || 0) + 1; });
      const top = Object.keys(fam).sort((p, q) => fam[q] - fam[p])[0];
      $("gsum").textContent = ch.length ? "Vale por: " + ch.length + " servicio" + (ch.length > 1 ? "s" : "") + (ch.length >= 5 && top ? " (sobre todo " + top + ")" : "") : "Vale por: elige uno o varios servicios (opcional)";
      $("gbtn").href = "https://wa.me/34954424813?text=" + encodeURIComponent("Hola, quiero una tarjeta regalo de " + a + " €" + (a2 ? " para " + a2 : "") + (ch.length ? " con: " + ch.map((x) => x.dataset.n).join(", ") : ""));
    };
    montos.onclick = (e) => {
      const b = e.target.closest("[data-g]"); if (!b) return;
      montos.querySelectorAll("[data-g]").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); pintar();
    };
    para.oninput = pintar;
    let max = 12;
    const eur = (v) => (Number.isInteger(+v) ? String(+v) : (+v).toFixed(2).replace(".", ",")) + " €";
    const norm = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    $("gq").oninput = (e) => {
      const q = norm(e.target.value.trim());
      let grupo = null, visibles = 0;
      [...lista.children].forEach((el) => {
        if (el.tagName === "H4") { grupo = el; el.hidden = true; return; }
        const ver = !q || norm(el.textContent).includes(q) || norm(grupo ? grupo.textContent : "").includes(q) || el.querySelector("input").checked;
        el.hidden = !ver; if (ver) { visibles++; if (grupo) grupo.hidden = false; }
      });
      if (!visibles) msg.textContent = "No encontramos ese servicio; prueba con otra palabra o pídela por WhatsApp.";
    };
    lista.onchange = (e) => { if (elegidos().length > max) { e.target.checked = false; msg.textContent = "Puedes elegir hasta " + max + " servicios."; } pintar(); };
    fetch(API_G + "/api/v1/publico/tarjeta-regalo/config").then((r) => (r.ok ? r.json() : Promise.reject())).then((c) => {
      max = c.max_servicios || 12;
      lista.replaceChildren();
      let cat = null;
      c.servicios.forEach((sv) => {
        if (sv.categoria !== cat) { cat = sv.categoria; const h = document.createElement("h4"); h.textContent = cat || "Otros"; lista.append(h); }
        const l = document.createElement("label"), i = document.createElement("input");
        i.type = "checkbox"; i.value = sv.id; i.dataset.n = sv.nombre; i.dataset.c = sv.categoria || "";
        const pr = document.createElement("b"); pr.className = "gp"; pr.textContent = eur(sv.precio);
        l.append(i, document.createTextNode(sv.nombre + " "), pr); lista.append(l);
      });
    }).catch(() => { lista.textContent = "No se pudo cargar la lista. Puedes pedirla por WhatsApp."; });
    $("gform").onsubmit = (e) => {
      e.preventDefault();
      const f = e.target;
      if (!f.para.value.trim() || !f.de.value.trim() || f.movil.value.replace(/\D/g, "").length < 9) { msg.textContent = "Rellena para quién es, de parte de quién y tu móvil."; return; }
      const btn = $("gpay"); btn.disabled = true; msg.textContent = "Enviando…";
      fetch(API_G + "/api/v1/publico/tarjeta-regalo/pedido", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        importe: +montos.querySelector('[aria-pressed="true"]').dataset.g, servicios_ids: elegidos().map((x) => +x.value),
        para: f.para.value, de: f.de.value, movil: f.movil.value, campo_trampa: f.campo_trampa.value }) })
        .then((r) => r.json().then((j) => ({ ok: r.ok, j })))
        .then(({ ok, j }) => {
          if (!ok) throw new Error(typeof j.detail === "string" ? j.detail : "Revisa los datos");
          if (j.pago_enlace) location.href = j.pago_enlace; else { msg.textContent = j.aviso || "Pedido recibido."; btn.disabled = false; }
        }).catch((err) => { msg.textContent = err.message || "No se pudo enviar. Escríbenos por WhatsApp."; btn.disabled = false; });
    };
    const mv = $("gmv");
    if (mv) mv.src = API_G + "/api/v1/publico/tarjeta-regalo/muestra.mp4";
    pintar();
  }

  // Promoción vigente (campañas de OlivIA aprobadas con «mostrar en la web»): una franja encima de la página
  // En selfie-beauty.com (hosting estático) la API de OlivIA está en Railway
  const API = /(^|\.)selfie-beauty\.com$/.test(location.hostname) ? "https://app.selfie-beauty.com" : "";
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
