// Guarda la "carcasa" de la app para que abra rápido; los datos siempre se piden a la red.
const CACHE = "olivia-v236";
const CARCASA = ["./", "index.html", "estilo.css", "app.js", "menu-mensajes.js", "menu-mensajes.css", "modulos.js", "horarios.js", "horarios.css", "personal.js", "personal.css", "servicios.js", "escandallos.js", "facturas.js", "banco.js", "pagos.js", "facturas.css", "buzon.js", "buzon.css", "modulos.css", "agenda.js", "agenda.css", "clientas.js", "clientas.css", "duplicados.js", "duplicados.css", "nuevas.js", "nuevas.css", "caja.js", "caja.css", "beneficio.js", "caja-panel.js", "caja-panel.css", "beneficio.css", "mascota.js", "buscador.js", "buscador.css", "guia.html", "consultas.js", "consultas.css", "marketing.js", "marketing.css", "tickets.js", "control.js", "control.css", "asistencia.js", "cuentas.js", "llamadas.js", "tareas.js", "configtabs.js", "pruebas.js", "temporada.js", "manifest.webmanifest", "icono.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(CARCASA)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
// «Compartir» desde el móvil (Android): los archivos llegan por POST; se dejan en una caché aparte y la app los sube al Buzón.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === "POST" && url.pathname === "/equipo/compartir") {
    e.respondWith((async () => {
      const datos = await e.request.formData();
      const c = await caches.open("olivia-compartido");
      for (const k of await c.keys()) await c.delete(k);
      let i = 0;
      for (const f of datos.getAll("archivos")) {
        if (!(f instanceof File)) continue;
        await c.put(`/equipo/_compartido/${i++}`, new Response(f, { headers: { "Content-Type": f.type, "X-Nombre": encodeURIComponent(f.name) } }));
      }
      return Response.redirect("/equipo/?compartido=1", 303);
    })());
    return;
  }
  if (e.request.method !== "GET" || !url.pathname.startsWith("/equipo/")) return; // la API va siempre a la red
  // Primero la red (para tener siempre la última versión); sin conexión, lo guardado
  // cache: "no-cache" = pregunta siempre al servidor si hay versión nueva (sin esperar a la caché del navegador)
  e.respondWith(fetch(e.request, { cache: "no-cache" }).then((r) => {
    const copia = r.clone();
    caches.open(CACHE).then((c) => c.put(e.request, copia));
    return r;
  }).catch(() => caches.match(e.request)));
});
