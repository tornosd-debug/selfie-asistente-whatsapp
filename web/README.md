# Web informativa de Selfie Beauty

HTML estático generado por `build.py` (sin cookies ni scripts de terceros).

- `python web/build.py` regenera `web/site/` (esa carpeta es la que se publica).
- Contenido (tarifas, áreas, reseñas): `contenido.json`. Estilos y script: `assets/`.
- Los botones «Reservar» llevan a `/reservar/` de la app (`RESERVAR` en `build.py`); cambiar a un dominio propio cuando exista.
- `site/_redirects` redirige las direcciones antiguas (formato Cloudflare Pages / Netlify).
- `python web/empaquetar.py salida.zip` crea el ZIP para un hosting Apache (DonDominio): web + `.htaccess` (HTTPS, sin www, redirecciones antiguas, 404, caché).
- Pendiente para publicar: hosting y DNS de selfie-beauty.com, fotos reales, y revisar los textos legales.
