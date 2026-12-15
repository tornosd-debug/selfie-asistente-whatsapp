"""Historial de conversaciones en SQLite (un archivo, sin servidor de base de datos)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

# Tras este tiempo sin mensajes, la conversación empieza de cero.
CADUCIDAD_SEGUNDOS = 12 * 3600
MAX_MENSAJES = 40


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversaciones (
                    telefono TEXT PRIMARY KEY,
                    mensajes TEXT NOT NULL,
                    actualizado REAL NOT NULL,
                    humano_hasta REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS procesados (
                    wamid TEXT PRIMARY KEY,
                    ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS recordatorios (
                    cita_id INTEGER PRIMARY KEY,
                    ts REAL NOT NULL
                );
                """
            )

    # --- Deduplicación (Meta puede reenviar el mismo mensaje) -------------
    def marcar_procesado(self, wamid: str) -> bool:
        """Devuelve False si ya se había procesado."""
        with self._lock:
            try:
                self._db.execute("INSERT INTO procesados VALUES (?, ?)", (wamid, time.time()))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    # --- Historial ------------------------------------------------------
    def historial(self, telefono: str) -> list[dict]:
        with self._lock:
            fila = self._db.execute(
                "SELECT mensajes, actualizado FROM conversaciones WHERE telefono = ?", (telefono,)
            ).fetchone()
        if not fila or time.time() - fila[1] > CADUCIDAD_SEGUNDOS:
            return []
        return json.loads(fila[0])

    def guardar(self, telefono: str, mensajes: list[dict]) -> None:
        mensajes = recortar(mensajes)
        with self._lock:
            self._db.execute(
                """INSERT INTO conversaciones (telefono, mensajes, actualizado) VALUES (?, ?, ?)
                   ON CONFLICT(telefono) DO UPDATE SET mensajes = excluded.mensajes,
                   actualizado = excluded.actualizado""",
                (telefono, json.dumps(mensajes, ensure_ascii=False), time.time()),
            )
            self._db.commit()

    # --- Paso a persona -------------------------------------------------
    def pasar_a_humano(self, telefono: str, horas: float = 12) -> None:
        with self._lock:
            self._db.execute(
                """INSERT INTO conversaciones (telefono, mensajes, actualizado, humano_hasta)
                   VALUES (?, '[]', ?, ?)
                   ON CONFLICT(telefono) DO UPDATE SET humano_hasta = excluded.humano_hasta""",
                (telefono, time.time(), time.time() + horas * 3600),
            )
            self._db.commit()

    def en_manos_humanas(self, telefono: str) -> bool:
        with self._lock:
            fila = self._db.execute(
                "SELECT humano_hasta FROM conversaciones WHERE telefono = ?", (telefono,)
            ).fetchone()
        return bool(fila and fila[0] > time.time())

    # --- Recordatorios --------------------------------------------------
    def recordatorio_enviado(self, cita_id: int) -> bool:
        with self._lock:
            return self._db.execute(
                "SELECT 1 FROM recordatorios WHERE cita_id = ?", (cita_id,)
            ).fetchone() is not None

    def marcar_recordatorio(self, cita_id: int) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO recordatorios VALUES (?, ?)", (cita_id, time.time()))
            self._db.commit()


def _es_texto_de_usuario(m: dict) -> bool:
    if m.get("role") != "user":
        return False
    contenido = m.get("content")
    if isinstance(contenido, str):
        return True
    return all(b.get("type") == "text" for b in contenido)


def recortar(mensajes: list[dict]) -> list[dict]:
    """Limita el historial sin partir un par tool_use / tool_result."""
    if len(mensajes) <= MAX_MENSAJES:
        return mensajes
    corte = len(mensajes) - MAX_MENSAJES
    while corte < len(mensajes) and not _es_texto_de_usuario(mensajes[corte]):
        corte += 1
    return mensajes[corte:]
