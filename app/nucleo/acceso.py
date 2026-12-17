"""Acceso a la app del equipo: claves con scrypt y pases firmados (sin guardar sesiones).

Un pase es `datos.firma`: datos = {usuaria, emitido, caduca} en base64 y firma = HMAC-SHA256
con una clave derivada de NUCLEO_API_TOKEN. Deja de valer si caduca, si la usuaria se da de
baja o si se le cambia la clave después de emitirlo.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass

DIAS_PASE = 30


def cifrar_clave(clave: str) -> str:
    sal = os.urandom(16)
    h = hashlib.scrypt(clave.encode(), salt=sal, n=2 ** 14, r=8, p=1)
    return f"scrypt${sal.hex()}${h.hex()}"


def clave_correcta(clave: str, guardada: str) -> bool:
    try:
        _, sal, h = guardada.split("$")
        calculada = hashlib.scrypt(clave.encode(), salt=bytes.fromhex(sal), n=2 ** 14, r=8, p=1)
    except ValueError:
        return False
    return hmac.compare_digest(calculada.hex(), h)


def _llave(secreto: str) -> bytes:
    return hashlib.sha256(f"pases-equipo:{secreto}".encode()).digest()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _desb64(t: str) -> bytes:
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


def emitir_pase(secreto: str, usuaria_id: int, ahora: float | None = None) -> str:
    ahora = ahora or time.time()
    # "e" en milésimas: un cambio de clave en el mismo segundo también anula los pases anteriores
    datos = _b64(json.dumps({"u": usuaria_id, "e": int(ahora * 1000), "c": int(ahora + DIAS_PASE * 86400)}).encode())
    firma = _b64(hmac.new(_llave(secreto), datos.encode(), hashlib.sha256).digest())
    return f"{datos}.{firma}"


@dataclass
class Pase:
    usuaria_id: int
    emitido_ms: int


def leer_pase(secreto: str, pase: str, ahora: float | None = None) -> Pase | None:
    try:
        datos, firma = pase.split(".")
        esperada = _b64(hmac.new(_llave(secreto), datos.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(firma, esperada):
            return None
        d = json.loads(_desb64(datos))
        if d["c"] < (ahora or time.time()):
            return None
        return Pase(int(d["u"]), int(d["e"]))
    except (ValueError, KeyError, TypeError):
        return None
