"""Genera el paquete para subir la web a un hosting Apache (DonDominio, etc.): un ZIP con web/site + .htaccess.

Uso: python web/build.py && python web/empaquetar.py [salida.zip]
El .htaccess fuerza HTTPS, deja selfie-beauty.com como dirección principal (www redirige),
traduce las redirecciones de site/_redirects, define la página 404 y la caché.
"""
import os
import sys
import zipfile

AQUI = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(AQUI, "site")
SALIDA = sys.argv[1] if len(sys.argv) > 1 else os.path.join(AQUI, "selfie-beauty-web.zip")


def htaccess() -> str:
    redirs = []
    with open(os.path.join(SITE, "_redirects"), encoding="utf-8") as f:
        for linea in f:
            partes = linea.split()
            if len(partes) == 3 and not linea.startswith("#"):
                origen, destino, codigo = partes
                redirs.append(f"Redirect {codigo} {origen} {destino}")
    return "\n".join([
        "# Generado por web/empaquetar.py. No editar a mano: se regenera.",
        "RewriteEngine On",
        "# HTTPS y dirección principal sin www",
        "RewriteCond %{HTTPS} off [OR]",
        "RewriteCond %{HTTP_HOST} ^www\\. [NC]",
        "RewriteRule ^ https://selfie-beauty.com%{REQUEST_URI} [L,R=301]",
        "",
        "# Direcciones de la web antigua",
        *redirs,
        "",
        "ErrorDocument 404 /404.html",
        "DirectoryIndex index.html",
        "Options -Indexes",
        "",
        "<IfModule mod_deflate.c>",
        "  AddOutputFilterByType DEFLATE text/html text/css application/javascript image/svg+xml application/json",
        "</IfModule>",
        "<IfModule mod_expires.c>",
        "  ExpiresActive On",
        "  ExpiresByType image/webp \"access plus 1 year\"",
        "  ExpiresByType image/png \"access plus 1 year\"",
        "  ExpiresByType text/css \"access plus 1 week\"",
        "  ExpiresByType application/javascript \"access plus 1 week\"",
        "  ExpiresByType text/html \"access plus 10 minutes\"",
        "</IfModule>",
        "<IfModule mod_headers.c>",
        "  Header always set X-Content-Type-Options \"nosniff\"",
        "  Header always set Referrer-Policy \"strict-origin-when-cross-origin\"",
        "</IfModule>",
        "",
    ])


with zipfile.ZipFile(SALIDA, "w", zipfile.ZIP_DEFLATED) as z:
    for raiz, _, archivos in os.walk(SITE):
        for nombre in sorted(archivos):
            if nombre == "_redirects":
                continue
            ruta = os.path.join(raiz, nombre)
            z.write(ruta, os.path.relpath(ruta, SITE))
    z.writestr(".htaccess", htaccess())
print(f"Paquete en {SALIDA}")
