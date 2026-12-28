"""Historial de conversaciones en SQLite (un archivo, sin servidor de base de datos)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

# Tras este tiempo sin mensajes, la conversación empieza de cero.
CADUCIDAD_SEGUNDOS = 12 * 3600
MAX_MENSAJES = 80
AVISO_DEVUELTO = ("[Aviso del equipo, no de la clienta: os devolvemos este chat. Ya NO está con ninguna compañera: "
                  "atiéndela tú desde ahora y retoma lo que pedía. No le digas que una compañera le escribirá.]")
# Una respuesta del equipo cuenta como ejemplo si llega en las 24 h siguientes al mensaje de la clienta
VENTANA_EJEMPLO_SEGUNDOS = 24 * 3600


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
                -- Último mensaje de cada clienta, para emparejarlo con la respuesta del equipo
                CREATE TABLE IF NOT EXISTS ultimo_de_clienta (
                    telefono TEXT PRIMARY KEY,
                    texto TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                -- Número compartido por varias fichas: cuál dijo ser quien escribe (0 = ninguna, es nueva)
                CREATE TABLE IF NOT EXISTS ficha_elegida (
                    telefono TEXT PRIMARY KEY,
                    cliente_id INTEGER NOT NULL,
                    ts REAL NOT NULL
                );
                -- Fichas a las que OlivIA ya pidió fecha de nacimiento / segundo apellido (se pide una sola vez)
                CREATE TABLE IF NOT EXISTS datos_pedidos (
                    cliente_id INTEGER PRIMARY KEY,
                    ts REAL NOT NULL
                );
                -- Fichas creadas en una llamada cuyos datos se mandaron al WhatsApp de la clienta para que los confirme
                CREATE TABLE IF NOT EXISTS confirmar_ficha (
                    cliente_id INTEGER PRIMARY KEY,
                    telefono TEXT NOT NULL,
                    ts REAL NOT NULL,
                    cerrada INTEGER NOT NULL DEFAULT 0
                );
                -- Avisos por faltas y anulaciones tardías ya mandados (o descartados al activarlos): uno por clave
                CREATE TABLE IF NOT EXISTS avisos_cita (
                    clave TEXT PRIMARY KEY,
                    tipo TEXT NOT NULL,
                    telefono TEXT NOT NULL DEFAULT '',
                    enviado INTEGER NOT NULL DEFAULT 1,
                    ts REAL NOT NULL
                );
                -- Respuestas reales del equipo desde el móvil: de aquí se aprende el estilo
                CREATE TABLE IF NOT EXISTS ejemplos_equipo (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telefono TEXT NOT NULL,
                    clienta TEXT NOT NULL,
                    equipo TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                """
            )
            columnas = {f[1] for f in self._db.execute("PRAGMA table_info(conversaciones)")}
            if "pausa_por" not in columnas:
                # Quién pausó al asistente: "equipo" (contestó una persona) o "asistente" (la pasó él)
                self._db.execute("ALTER TABLE conversaciones ADD COLUMN pausa_por TEXT NOT NULL DEFAULT ''")
                self._db.commit()

    # --- Número compartido por varias fichas ----------------------------
    def ficha_elegida(self, telefono: str) -> int | None:
        with self._lock:
            fila = self._db.execute("SELECT cliente_id FROM ficha_elegida WHERE telefono = ?", (telefono,)).fetchone()
        return fila[0] if fila else None

    def elegir_ficha(self, telefono: str, cliente_id: int) -> None:
        with self._lock:
            self._db.execute("INSERT INTO ficha_elegida (telefono, cliente_id, ts) VALUES (?, ?, ?) "
                             "ON CONFLICT(telefono) DO UPDATE SET cliente_id = excluded.cliente_id, ts = excluded.ts",
                             (telefono, cliente_id, time.time()))
            self._db.commit()

    # --- Datos opcionales de la ficha (fecha de nacimiento, segundo apellido) --
    def datos_ya_pedidos(self, cliente_id: int) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM datos_pedidos WHERE cliente_id = ?",
                                    (cliente_id,)).fetchone() is not None

    def marcar_datos_pedidos(self, cliente_id: int) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO datos_pedidos VALUES (?, ?)", (cliente_id, time.time()))
            self._db.commit()

    # --- Ficha creada por teléfono: confirmación por WhatsApp -------------
    def confirmacion_enviada(self, cliente_id: int) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM confirmar_ficha WHERE cliente_id = ?",
                                    (cliente_id,)).fetchone() is not None

    def marcar_confirmacion(self, cliente_id: int, telefono: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO confirmar_ficha (cliente_id, telefono, ts) VALUES (?, ?, ?)",
                             (cliente_id, telefono, time.time()))
            self._db.commit()

    def confirmacion_pendiente(self, telefono: str, dias: float = 7) -> int | None:
        """La ficha de este número cuyos datos se mandaron y aún no confirmó ni corrigió del todo."""
        with self._lock:
            fila = self._db.execute("SELECT cliente_id FROM confirmar_ficha WHERE telefono = ? AND cerrada = 0 "
                                    "AND ts > ? ORDER BY ts DESC LIMIT 1",
                                    (telefono, time.time() - dias * 86400)).fetchone()
        return fila[0] if fila else None

    def cerrar_confirmacion(self, cliente_id: int) -> None:
        with self._lock:
            self._db.execute("UPDATE confirmar_ficha SET cerrada = 1 WHERE cliente_id = ?", (cliente_id,))
            self._db.commit()

    # --- Avisos por faltas y anulaciones tardías --------------------------
    def aviso_cita_hecho(self, clave: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM avisos_cita WHERE clave = ?", (clave,)).fetchone() is not None

    def marcar_aviso_cita(self, clave: str, tipo: str, telefono: str = "", enviado: bool = True) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO avisos_cita (clave, tipo, telefono, enviado, ts) VALUES (?, ?, ?, ?, ?)",
                             (clave, tipo, telefono, 1 if enviado else 0, time.time()))
            self._db.commit()

    def hay_avisos_cita(self) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM avisos_cita LIMIT 1").fetchone() is not None

    def avisos_cita_previos(self, telefono: str) -> int:
        """Avisos de falta o de anulación tardía que se le mandaron a este número (nunca caducan)."""
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM avisos_cita WHERE telefono = ? AND enviado = 1",
                                    (telefono,)).fetchone()[0]

    def aviso_cita_reciente(self, telefono: str, horas: float = 72) -> str | None:
        """Tipo del último aviso (falta | tardia) mandado a este número en las últimas horas."""
        with self._lock:
            fila = self._db.execute("SELECT tipo FROM avisos_cita WHERE telefono = ? AND enviado = 1 AND ts > ? "
                                    "ORDER BY ts DESC LIMIT 1", (telefono, time.time() - horas * 3600)).fetchone()
        return fila[0] if fila else None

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
    def pasar_a_humano(self, telefono: str, horas: float = 12, por: str = "equipo") -> None:
        with self._lock:
            self._db.execute(
                """INSERT INTO conversaciones (telefono, mensajes, actualizado, humano_hasta, pausa_por)
                   VALUES (?, '[]', ?, ?, ?)
                   ON CONFLICT(telefono) DO UPDATE SET humano_hasta = excluded.humano_hasta,
                                                       pausa_por = excluded.pausa_por""",
                (telefono, time.time(), time.time() + horas * 3600, por),
            )
            self._db.commit()

    def pausa(self, telefono: str) -> str | None:
        """None si el asistente puede hablar; si no, quién lo pausó ("equipo" o "asistente")."""
        with self._lock:
            fila = self._db.execute(
                "SELECT humano_hasta, pausa_por FROM conversaciones WHERE telefono = ?", (telefono,)
            ).fetchone()
        if not fila or fila[0] <= time.time():
            return None
        return fila[1] or "equipo"

    def pausa_hasta(self, telefono: str) -> tuple[str | None, float | None]:
        """(quién pausó, hasta cuándo en epoch) o (None, None) si el asistente está activo."""
        with self._lock:
            fila = self._db.execute(
                "SELECT humano_hasta, pausa_por FROM conversaciones WHERE telefono = ?", (telefono,)
            ).fetchone()
        if not fila or fila[0] <= time.time():
            return None, None
        return fila[1] or "equipo", fila[0]

    def devolver_al_asistente(self, telefono: str) -> None:
        """El equipo le devuelve el chat. Se deja dicho en su historial: si no, OlivIA lee que lo pasó a
        una compañera y sigue contestando que "una compañera te escribirá"."""
        with self._lock:
            fila = self._db.execute("SELECT mensajes FROM conversaciones WHERE telefono = ?", (telefono,)).fetchone()
            mensajes = json.loads(fila[0]) if fila else []
            if mensajes:
                mensajes += [
                    {"role": "user", "content": [{"type": "text", "text": AVISO_DEVUELTO}]},
                    {"role": "assistant", "content": [{"type": "text", "text": "Entendido, sigo yo con ella."}]},
                ]
            self._db.execute("UPDATE conversaciones SET humano_hasta = 0, pausa_por = '', mensajes = ? WHERE telefono = ?",
                             (json.dumps(recortar(mensajes), ensure_ascii=False), telefono))
            self._db.commit()

    def olvidar(self, telefono: str) -> bool:
        """Borra todo lo que el asistente recuerda de este número (historial, pausa, último mensaje y ficha
        elegida) para que OlivIA empiece de cero. Los ejemplos de estilo del equipo se conservan: no son
        de la clienta sino lo que se aprende de cómo contesta el salón. True si había algo."""
        with self._lock:
            borradas = 0
            for tabla in ("conversaciones", "ultimo_de_clienta", "ficha_elegida"):
                borradas += self._db.execute(f"DELETE FROM {tabla} WHERE telefono = ?", (telefono,)).rowcount
            self._db.commit()
        return borradas > 0

    def en_manos_humanas(self, telefono: str) -> bool:
        return self.pausa(telefono) is not None

    # --- Ejemplos de cómo contesta el equipo ----------------------------
    def anotar_mensaje_clienta(self, telefono: str, texto: str) -> None:
        """Guarda lo último que escribió la clienta (se acumula si manda varios seguidos)."""
        ahora = time.time()
        with self._lock:
            fila = self._db.execute(
                "SELECT texto, ts FROM ultimo_de_clienta WHERE telefono = ?", (telefono,)
            ).fetchone()
            if fila and ahora - fila[1] < VENTANA_EJEMPLO_SEGUNDOS:
                texto = f"{fila[0]}\n{texto}"
            self._db.execute(
                "INSERT OR REPLACE INTO ultimo_de_clienta VALUES (?, ?, ?)", (telefono, texto[-2000:], ahora)
            )
            self._db.commit()

    def anotar_respuesta_equipo(self, telefono: str, texto: str) -> bool:
        """Empareja la respuesta del equipo con el último mensaje de la clienta. False si no hay pareja."""
        if not texto.strip():
            return False
        ahora = time.time()
        with self._lock:
            fila = self._db.execute(
                "SELECT texto, ts FROM ultimo_de_clienta WHERE telefono = ?", (telefono,)
            ).fetchone()
            if not fila or ahora - fila[1] > VENTANA_EJEMPLO_SEGUNDOS:
                return False
            self._db.execute(
                "INSERT INTO ejemplos_equipo (telefono, clienta, equipo, ts) VALUES (?, ?, ?, ?)",
                (telefono, fila[0], texto, ahora),
            )
            # Si el equipo manda varios mensajes seguidos, cada uno queda como ejemplo de la misma pregunta
            self._db.commit()
            return True

    def ejemplos_equipo(self) -> list[tuple[str, str]]:
        with self._lock:
            return self._db.execute("SELECT clienta, equipo FROM ejemplos_equipo ORDER BY id").fetchall()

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
