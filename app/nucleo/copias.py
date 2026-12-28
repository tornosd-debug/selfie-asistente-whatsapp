"""Copia de seguridad diaria, cifrada, de toda la base de datos a Dropbox (fuera de Railway).

- Volcado propio (sin pg_dump): cada fila de cada tabla, en JSON por líneas y comprimido con gzip.
- Cifrado con NUCLEO_CLAVE_CIFRADO (Fernet) en trozos de 4 MB, para no cargar la memoria del servidor.
  Formato del archivo: b"OLVCOP1\\n" y, por cada trozo, 4 bytes con su longitud y el trozo cifrado.
- Destino: cuentas de Dropbox conectadas con rol «salida» y contenido «copias» (carpeta propia, solo para esto).
- Conserva las diarias de 7 días, una por semana (domingo) 5 semanas y una por mes (día 1) 6 meses. Solo borra archivos
  de la carpeta de copias con el nombre «olivia_AAAA-MM-DD.copia».
- Apagada por defecto: se activa con COPIAS_DROPBOX=si.
- restaurar() vuelve a cargar una copia en una base VACÍA (prueba de restauración en tests/test_copias.py).
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import logging
import os
import re
import struct
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import Engine, func, insert, select, text
from sqlalchemy.orm import Session

from .modelos import Base, Sincronizacion, ahora

log = logging.getLogger("selfie.copias")

MAGIA = b"OLVCOP1\n"
TROZO = 4 * 1024 * 1024
MAX_SUBIDA = 140 * 1024 * 1024  # la subida simple de Dropbox admite 150 MB
NOMBRE = re.compile(r"^olivia_(\d{4})-(\d{2})-(\d{2})\.copia$")
TIPO = "copia_seguridad"


def _a_json(v):
    if isinstance(v, datetime):
        return {"$dt": v.isoformat()}
    if isinstance(v, date):
        return {"$d": v.isoformat()}
    if isinstance(v, time):
        return {"$t": v.isoformat()}
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"$b": base64.b64encode(bytes(v)).decode()}
    if isinstance(v, Decimal):
        return {"$n": str(v)}
    return v


def _de_json(v):
    if isinstance(v, dict) and len(v) == 1:
        (k, x), = v.items()
        if k == "$dt":
            return datetime.fromisoformat(x)
        if k == "$d":
            return date.fromisoformat(x)
        if k == "$t":
            return time.fromisoformat(x)
        if k == "$b":
            return base64.b64decode(x)
        if k == "$n":
            return Decimal(x)
    return v


def _lineas(engine: Engine):
    """Una línea JSON por fila, tabla a tabla en orden de dependencias."""
    for tabla in Base.metadata.sorted_tables:
        with engine.connect() as c:
            for fila in c.execution_options(stream_results=True).execute(select(tabla)):
                yield json.dumps({"t": tabla.name, "r": {k: _a_json(v) for k, v in fila._mapping.items()}},
                                 ensure_ascii=False, default=str) + "\n"


def volcar(engine: Engine, cifrador) -> bytes:
    """Todo el contenido de la base, comprimido y cifrado."""
    salida = io.BytesIO()
    salida.write(MAGIA)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
        def vaciar(forzar: bool = False):
            if buf.tell() >= TROZO or forzar:
                dato = buf.getvalue()
                buf.seek(0)
                buf.truncate()
                if dato:
                    token = cifrador.cifrar_bytes(dato)
                    salida.write(struct.pack(">I", len(token)) + token)

        for linea in _lineas(engine):
            gz.write(linea.encode())
            vaciar()
    # El cierre de gzip escribe el final del flujo en buf
    vaciar(forzar=True)
    return salida.getvalue()


def _flujo_descifrado(datos: bytes, cifrador):
    if not datos.startswith(MAGIA):
        raise ValueError("No es una copia de OlivIA")
    pos = len(MAGIA)
    while pos < len(datos):
        (n,) = struct.unpack(">I", datos[pos:pos + 4])
        yield cifrador.descifrar_bytes(datos[pos + 4:pos + 4 + n])
        pos += 4 + n


def restaurar(datos: bytes, engine: Engine, cifrador) -> dict[str, int]:
    """Carga una copia en una base nueva (migrada al día; se vacían las filas que siembran las migraciones). Devuelve las filas por tabla."""
    from .db import migrar
    migrar(engine)
    from .modelos import Cita, Clienta
    with engine.connect() as c:
        if c.scalar(select(func.count()).select_from(Clienta)) or c.scalar(select(func.count()).select_from(Cita)):
            raise ValueError("Esa base ya tiene clientas o citas: restaurar solo se hace en una base nueva y vacía")
    plano = gzip.decompress(b"".join(_flujo_descifrado(datos, cifrador)))
    tablas = Base.metadata.tables
    cuentas: dict[str, int] = {}
    with engine.begin() as c:
        for tabla in reversed(Base.metadata.sorted_tables):  # las migraciones siembran algunas filas: se parte de cero
            c.execute(tabla.delete())
        lote: dict[str, list[dict]] = {}

        def volcar_lote():
            for nombre, filas in lote.items():
                if filas:
                    c.execute(insert(tablas[nombre]), filas)
            lote.clear()

        for linea in plano.decode().splitlines():
            if not linea:
                continue
            d = json.loads(linea)
            lote.setdefault(d["t"], []).append({k: _de_json(v) for k, v in d["r"].items()})
            cuentas[d["t"]] = cuentas.get(d["t"], 0) + 1
            if sum(len(f) for f in lote.values()) >= 2000:
                volcar_lote()
        volcar_lote()
        if engine.dialect.name == "postgresql":  # los ids ya estaban puestos: la secuencia sigue desde el máximo
            for nombre in cuentas:
                t = tablas[nombre]
                if "id" in t.c and t.c.id.primary_key:
                    c.execute(text(f"SELECT setval(pg_get_serial_sequence('{nombre}', 'id'), "
                                   f"COALESCE((SELECT MAX(id) FROM {nombre}), 1))"))
    return cuentas


def a_conservar(nombres: list[str], hoy: date) -> set[str]:
    """Qué copias se quedan: las de 7 días, los domingos de 5 semanas y los días 1 de 6 meses."""
    quedan = set()
    for nombre in nombres:
        m = NOMBRE.match(nombre)
        if not m:
            continue
        dia = date(int(m[1]), int(m[2]), int(m[3]))
        edad = (hoy - dia).days
        if edad < 0 or edad < 7 or (dia.weekday() == 6 and edad <= 35) or (dia.day == 1 and edad <= 183):
            quedan.add(nombre)
    # Nunca dejar la carpeta sin la última copia
    validas = sorted(n for n in nombres if NOMBRE.match(n))
    if validas:
        quedan.add(validas[-1])
    return quedan


def _carpetas_copias(s: Session):
    from .dropbox import _conexiones
    return [c for c in _conexiones(s, "salida") if c.contenido == "copias"]


def _dropbox_listar(token: str, carpeta: str) -> list[str]:
    from .dropbox import API, _post
    r = _post(f"{API}/2/files/list_folder", json={"path": carpeta}, headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise RuntimeError(f"Dropbox no listó «{carpeta}» ({r.status_code})")
    d = r.json()
    nombres = [e["name"] for e in d["entries"] if e.get(".tag") == "file"]
    while d.get("has_more"):
        r = _post(f"{API}/2/files/list_folder/continue", json={"cursor": d["cursor"]}, headers={"Authorization": f"Bearer {token}"})
        d = r.json()
        nombres += [e["name"] for e in d["entries"] if e.get(".tag") == "file"]
    return nombres


def hacer_copia(n, hoy: date | None = None) -> dict:
    """Vuelca, cifra y sube la copia a cada carpeta de copias; poda las antiguas. Deja el resultado en Sincronizacion."""
    from .dropbox import API, _post, _subir_archivo, _token_acceso
    hoy = hoy or ahora().date()
    registro = Sincronizacion(tipo=TIPO)
    with n.sesiones() as s:
        s.add(registro)
        s.commit()
        try:
            if n.cifrador is None:
                raise RuntimeError("Falta NUCLEO_CLAVE_CIFRADO")
            destinos = _carpetas_copias(s)
            if not destinos:
                raise RuntimeError("No hay ninguna carpeta de Dropbox con contenido «copias» conectada")
            datos = volcar(n.engine, n.cifrador)
            if len(datos) > MAX_SUBIDA:
                raise RuntimeError(f"La copia pesa {len(datos) // 2**20} MB: hay que subirla por partes")
            nombre = f"olivia_{hoy.isoformat()}.copia"
            for c in destinos:
                token = _token_acceso(n, c)
                ruta = f"{c.carpeta.rstrip('/')}/{nombre}"
                # Se sustituye la de hoy si ya existía (segundo intento del mismo día)
                _post(f"{API}/2/files/delete_v2", json={"path": ruta}, headers={"Authorization": f"Bearer {token}"})
                _subir_archivo(token, ruta, datos)
                existentes = _dropbox_listar(token, c.carpeta.rstrip("/"))
                dejar = a_conservar(existentes, hoy)
                for viejo in existentes:
                    if NOMBRE.match(viejo) and viejo not in dejar:
                        _post(f"{API}/2/files/delete_v2", json={"path": f"{c.carpeta.rstrip('/')}/{viejo}"},
                              headers={"Authorization": f"Bearer {token}"})
            registro.ok, registro.elementos = True, len(destinos)
            registro.resumen = {"bytes": len(datos), "archivo": nombre}
        except Exception as e:  # noqa: BLE001
            log.exception("La copia de seguridad falló")
            registro.ok, registro.error = False, str(e)[:500]
        registro.fin = ahora()
        s.commit()
        return {"ok": registro.ok, "error": registro.error, **(registro.resumen or {})}


def activa() -> bool:
    return os.environ.get("COPIAS_DROPBOX", "").strip().lower() in ("si", "sí", "1", "true")


def toca_copia(n, horas: int = 25) -> bool:
    """True si la copia está activa y no hay una buena en las últimas horas."""
    if not activa():
        return False
    def ultimo(solo_buenas: bool):
        consulta = select(Sincronizacion.inicio).where(Sincronizacion.tipo == TIPO)
        if solo_buenas:
            consulta = consulta.where(Sincronizacion.ok.is_(True))
        with n.sesiones() as s:
            f = s.scalar(consulta.order_by(Sincronizacion.id.desc()).limit(1))
        return f if f is None or f.tzinfo else f.replace(tzinfo=ahora().tzinfo)

    intento = ultimo(False)
    if intento is not None and ahora() - intento < timedelta(hours=3):  # tras un fallo, no se reintenta cada 15 minutos
        return False
    buena = ultimo(True)
    return buena is None or ahora() - buena > timedelta(hours=horas)


def ultima_copia(n) -> dict | None:
    """Cómo salió el último intento (solo cifras y el error), para mostrarlo en Buzón › Dropbox."""
    with n.sesiones() as s:
        u = s.scalar(select(Sincronizacion).where(Sincronizacion.tipo == TIPO).order_by(Sincronizacion.id.desc()).limit(1))
        if u is None:
            return None
        return {"cuando": u.inicio.isoformat(), "ok": u.ok, "error": u.error, "bytes": (u.resumen or {}).get("bytes")}
