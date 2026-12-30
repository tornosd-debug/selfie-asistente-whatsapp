// Carcasa guardada para abrir rápido y poder instalarla en la pantalla de inicio; la API va siempre a la red.
const CACHE = "reservar-v21";
const CARCASA = ["./", "index.html", "reservar.css", "i18n.js", "comun.js", "reservar.js", "mis-citas.html", "mis-citas.js", "manifest.webmanifest", "icono-192.png"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(CARCASA)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || !url.pathname.startsWith("/reservar/")) return;
  e.respondWith(fetch(e.request, { cache: "no-cache" }).then((r) => {
    const copia = r.clone();
    caches.open(CACHE).then((c) => c.put(e.request, copia));
    return r;
  }).catch(() => caches.match(e.request)));
});
