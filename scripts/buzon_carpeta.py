#!/usr/bin/env python3
"""Carpeta tipo Dropbox para el Buzón de OlivIA: vigila una carpeta del ordenador y sube cada PDF o foto nuevo.

Uso (Python 3, sin instalar nada):
    set OLIVIA_URL=https://selfie-asistente-whatsapp-production.up.railway.app     (Windows; en Mac/Linux: export)
    set OLIVIA_TOKEN=<el token de administración>
    python buzon_carpeta.py "C:\\Users\\yo\\Documents\\Buzon OlivIA"

Cada archivo subido (o ya existente en el buzón) se mueve a «procesados/AAAA-MM» dentro de la misma carpeta; los que fallan
se quedan donde están y se reintentan en la siguiente vuelta. OlivIA decide qué son y dónde archivarlos.

Además BAJA a la subcarpeta «Archivo» los documentos ya clasificados, renombrados y en su carpeta, como ficheros reales:
    Archivo/2026/T4/Gastos/…   Archivo/2026/T4/Productos/…   Archivo/2026/Laboral/…   Archivo/2026/Otros/…
Los de Laboral (nóminas, partes de baja: datos de salud) NO se bajan salvo que añadas --con-laboral, porque quedarían sin
cifrar en este ordenador. Un archivo ya bajado no se vuelve a bajar. Con --solo-bajar no sube nada, solo baja.
Solo se suben archivos que ya no cambian (para no coger un PDF a medio copiar). Parar con Ctrl+C.
"""
from __future__ import annotations

import json
import mimetypes
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date
from pathlib import Path

EXTENSIONES = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
MIMES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
ESPERA_ESTABLE = 5  # segundos sin cambios antes de subir
VUELTA = 30


def subir(url: str, token: str, archivo: Path) -> dict:
    limite = uuid.uuid4().hex
    cuerpo = (f"--{limite}\r\nContent-Disposition: form-data; name=\"archivo\"; filename=\"{archivo.name.encode('ascii', 'replace').decode()}\"\r\n"
              f"Content-Type: {MIMES.get(archivo.suffix.lower()) or mimetypes.guess_type(archivo.name)[0] or 'application/octet-stream'}\r\n\r\n").encode()
    cuerpo += archivo.read_bytes() + f"\r\n--{limite}--\r\n".encode()
    peticion = urllib.request.Request(f"{url.rstrip('/')}/api/v1/buzon/subir", data=cuerpo, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={limite}"})
    with urllib.request.urlopen(peticion, timeout=180) as r:
        return json.load(r)


def bajar(url: str, token: str, carpeta: Path, con_laboral: bool) -> int:
    """Descarga a «Archivo/<ruta>/<nombre>» lo ya archivado que aún no está en el ordenador. Devuelve cuántos bajó."""
    cabecera = {"Authorization": f"Bearer {token}"}
    with urllib.request.urlopen(urllib.request.Request(f"{url.rstrip('/')}/api/v1/buzon", headers=cabecera), timeout=60) as r:
        docs = json.load(r)
    nuevos = 0
    for d in docs:
        if d.get("estado") != "hecho" or (not con_laboral and "/Laboral" in "/" + d["ruta"]):
            continue
        destino = carpeta / "Archivo" / Path(*d["ruta"].split("/")) / d["nombre"]
        if destino.exists():
            continue
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{url.rstrip('/')}/api/v1/buzon/{d['id']}/archivo", headers=cabecera), timeout=120) as r:
                contenido = r.read()
        except (urllib.error.URLError, OSError) as e:
            print(f"{d['nombre']}: no se pudo bajar ({e})")
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(contenido)
        print(f"Bajado: {destino.relative_to(carpeta)}")
        nuevos += 1
    return nuevos


def pendientes(carpeta: Path) -> list[Path]:
    ahora = time.time()
    salida = []
    for p in sorted(carpeta.rglob("*")):
        if "procesados" in p.relative_to(carpeta).parts or not p.is_file() or p.suffix.lower() not in EXTENSIONES:
            continue
        if ahora - p.stat().st_mtime >= ESPERA_ESTABLE:
            salida.append(p)
    return salida


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    con_laboral, solo_bajar = "--con-laboral" in sys.argv, "--solo-bajar" in sys.argv
    if len(args) != 1:
        print(__doc__)
        return 2
    carpeta = Path(args[0]).expanduser()
    url, token = os.environ.get("OLIVIA_URL", ""), os.environ.get("OLIVIA_TOKEN", "")
    if not carpeta.is_dir() or not url or not token:
        print("Falta la carpeta, OLIVIA_URL u OLIVIA_TOKEN.")
        return 2
    print(f"Vigilando {carpeta} → {url}")
    while True:
        for p in ([] if solo_bajar else pendientes(carpeta)):
            try:
                r = subir(url, token, p)
            except urllib.error.HTTPError as e:
                detalle = e.read().decode(errors="replace")[:200]
                print(f"{p.name}: error {e.code} {detalle}")
                continue
            except (urllib.error.URLError, OSError) as e:
                print(f"{p.name}: sin conexión ({e}); se reintenta")
                continue
            destino = carpeta / "procesados" / date.today().strftime("%Y-%m")
            destino.mkdir(parents=True, exist_ok=True)
            final = destino / p.name
            if final.exists():
                final = destino / f"{p.stem}-{uuid.uuid4().hex[:6]}{p.suffix}"
            shutil.move(str(p), final)
            for parte in r.get("documentos") or [r]:
                print(f"{p.name} → {parte.get('tipo_nombre')} ({'por revisar' if parte.get('estado') != 'hecho' else 'archivado'}) {parte.get('nota', '')}")
        try:
            bajar(url, token, carpeta, con_laboral)
        except (urllib.error.URLError, OSError) as e:
            print(f"No se pudo consultar el archivo ({e})")
        time.sleep(VUELTA)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
