"""Cifrado de los datos privados de las fichas (información clínica y DNI).

La clave sale de NUCLEO_CLAVE_CIFRADO (cualquier texto largo y aleatorio; en Railway
vale ${{secret(48)}}). Sin clave, esos datos no se copian. La clave no está en la base de
datos: una copia de la base sin la clave no deja leerlos.
Estos datos no se mandan a la IA ni salen por la API general.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.fernet import Fernet, InvalidToken


class Cifrador:
    def __init__(self, clave: str):
        if len(clave) < 32:
            raise ValueError("NUCLEO_CLAVE_CIFRADO debe tener al menos 32 caracteres")
        self._f = Fernet(base64.urlsafe_b64encode(hashlib.sha256(clave.encode()).digest()))

    def cifrar(self, valor) -> str:
        return self._f.encrypt(json.dumps(valor, ensure_ascii=False).encode()).decode()

    def descifrar(self, texto: str):
        try:
            return json.loads(self._f.decrypt(texto.encode()))
        except InvalidToken as e:
            raise ValueError("No se puede descifrar: la clave NUCLEO_CLAVE_CIFRADO no es la misma") from e

    def cifrar_bytes(self, datos: bytes) -> bytes:
        """Para archivos (partes de baja, nóminas escaneadas): se guardan solo cifrados."""
        return self._f.encrypt(datos)

    def descifrar_bytes(self, datos: bytes) -> bytes:
        try:
            return self._f.decrypt(bytes(datos))
        except InvalidToken as e:
            raise ValueError("No se puede descifrar: la clave NUCLEO_CLAVE_CIFRADO no es la misma") from e


def cifrador_desde_entorno() -> Cifrador | None:
    clave = os.environ.get("NUCLEO_CLAVE_CIFRADO", "").strip()
    return Cifrador(clave) if clave else None
