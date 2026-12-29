# Web informativa de Selfie Beauty

HTML estático generado por `build.py` (sin cookies ni scripts de terceros).

- `python web/build.py` regenera `web/site/` (esa carpeta es la que se publica).
- Contenido (tarifas, áreas, reseñas): `contenido.json`. Estilos y script: `assets/`.
- Los botones «Reservar» llevan a `/reservar/` de la app (`RESERVAR` en `build.py`); cambiar a un dominio propio cuando exista.
- `site/_redirects` redirige las direcciones antiguas (formato Cloudflare Pages / Netlify).
- `python web/empaquetar.py salida.zip` crea el ZIP para un hosting Apache (DonDominio): web + `.htaccess` (HTTPS, sin www, redirecciones antiguas, 404, caché).
- Pendiente para publicar: hosting y DNS de selfie-beauty.com, fotos reales, y revisar los textos legales.

## Idiomas (español, inglés, francés)

`assets/i18n.js` (copia idéntica en `app/reservar/i18n.js`) pone el selector ES · EN · FR y traduce en el navegador con el diccionario que sirve la app (`/api/v1/publico/traducciones/web/<idioma>`). Los textos están escritos en español en el HTML: no hay que tocar nada al cambiar un texto, salvo regenerar con `python web/build.py` y, si se cambia `i18n.js`, copiarlo a `app/reservar/`. Las traducciones se generan solas y se corrigen en Marketing › Página web (y Marketing › Reservas para /reservar/). Las páginas legales se quedan en español.
