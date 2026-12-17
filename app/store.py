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
                -- Cada recordatorio enviado (uno por clienta y día) y lo que contestó
                CREATE TABLE IF NOT EXISTS recordatorios_enviados (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telefono TEXT NOT NULL,
                    fecha_cita TEXT NOT NULL,
                    cita_ids TEXT NOT NULL,
                    texto TEXT NOT NULL DEFAULT '',
                    wamid TEXT NOT NULL DEFAULT '',
                    mes TEXT NOT NULL,
                    ts REAL NOT NULL,
                    respuesta TEXT NOT NULL DEFAULT ''
                );
                -- Días en que ya se lanzó la tanda (para no repetirla si el servidor se reinicia)
                CREATE TABLE IF NOT EXISTS tandas_recordatorios (
                    dia TEXT PRIMARY KEY,
                    ts REAL NOT NULL
                );
                -- Mensajes que Meta dice que cobra (campo pricing.billable de los avisos de estado)
                CREATE TABLE IF NOT EXISTS facturables (
                    wamid TEXT PRIMARY KEY,
                    mes TEXT NOT NULL,
                    categoria TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                -- Clientas que pidieron no recibir recordatorios (contestaron BAJA)
                CREATE TABLE IF NOT EXISTS sin_recordatorios (
                    telefono TEXT PRIMARY KEY,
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


    def anotar_intercambio(self, telefono: str, usuario: str, asistente: str) -> None:
        """Añade al historial un turno que no pasó por Claude (recordatorio, botones), para que el
        asistente sepa de qué se habla. Solo si no hay un turno a medias (para no descuadrarlos)."""
        mensajes = self.historial(telefono)
        if mensajes and mensajes[-1].get("role") != "assistant":
            return
        mensajes += [{"role": "user", "content": usuario},
                     {"role": "assistant", "content": [{"type": "text", "text": asistente}]}]
        self.guardar(telefono, mensajes)

    # --- Recordatorios con respuesta ------------------------------------
    def registrar_recordatorio(self, telefono: str, fecha_cita: str, cita_ids: list[int],
                               mes: str, texto: str = "") -> int:
        with self._lock:
            cur = self._db.execute(
                """INSERT INTO recordatorios_enviados (telefono, fecha_cita, cita_ids, texto, mes, ts)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (telefono, fecha_cita, json.dumps(cita_ids), texto, mes, time.time()),
            )
            self._db.commit()
            return int(cur.lastrowid)

    def confirmar_envio_recordatorio(self, rec_id: int, wamid: str, cita_ids: list[int]) -> None:
        with self._lock:
            self._db.execute("UPDATE recordatorios_enviados SET wamid = ? WHERE id = ?", (wamid, rec_id))
            self._db.executemany("INSERT OR IGNORE INTO recordatorios VALUES (?, ?)",
                                 [(c, time.time()) for c in cita_ids])
            self._db.commit()

    def borrar_recordatorio(self, rec_id: int) -> None:
        """Si Meta rechaza el envío, no queda rastro (se reintentará en la próxima tanda)."""
        with self._lock:
            self._db.execute("DELETE FROM recordatorios_enviados WHERE id = ? AND wamid = ''", (rec_id,))
            self._db.commit()

    def recordatorio(self, rec_id: int) -> dict | None:
        with self._lock:
            fila = self._db.execute(
                "SELECT id, telefono, fecha_cita, cita_ids, texto, wamid, respuesta FROM recordatorios_enviados "
                "WHERE id = ?", (rec_id,)
            ).fetchone()
        if not fila:
            return None
        return {"id": fila[0], "telefono": fila[1], "fecha_cita": fila[2], "cita_ids": json.loads(fila[3]),
                "texto": fila[4], "wamid": fila[5], "respuesta": fila[6]}

    def anotar_respuesta_recordatorio(self, rec_id: int, respuesta: str) -> None:
        with self._lock:
            self._db.execute("UPDATE recordatorios_enviados SET respuesta = ? WHERE id = ?", (respuesta, rec_id))
            self._db.commit()

    def resumen_respuestas(self, mes: str) -> dict[str, int]:
        with self._lock:
            filas = self._db.execute(
                "SELECT respuesta, COUNT(*) FROM recordatorios_enviados WHERE mes = ? AND wamid != '' "
                "GROUP BY respuesta", (mes,)
            ).fetchall()
        return {(r or "sin_respuesta"): n for r, n in filas}

    def empezar_tanda(self, dia: str) -> bool:
        """True la primera vez que se pide para ese día; False si ya se lanzó."""
        with self._lock:
            try:
                self._db.execute("INSERT INTO tandas_recordatorios VALUES (?, ?)", (dia, time.time()))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    # --- Bajas ----------------------------------------------------------
    def dar_de_baja(self, telefono: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO sin_recordatorios VALUES (?, ?)", (telefono, time.time()))
            self._db.commit()

    def de_baja(self, telefono: str) -> bool:
        with self._lock:
            return self._db.execute(
                "SELECT 1 FROM sin_recordatorios WHERE telefono = ?", (telefono,)
            ).fetchone() is not None

    # --- Gasto de WhatsApp ----------------------------------------------
    def anotar_facturable(self, wamid: str, categoria: str, mes: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO facturables VALUES (?, ?, ?, ?)",
                             (wamid, mes, categoria or "desconocida", time.time()))
            self._db.commit()

    def gasto_mes(self, mes: str, precios: dict[str, float]) -> dict:
        """Gasto estimado del mes en euros: lo que Meta ya marcó como cobrable, más los
        recordatorios enviados cuyo aviso de cobro aún no ha llegado (se cuentan como utilidad)."""
        with self._lock:
            por_categoria = dict(self._db.execute(
                "SELECT categoria, COUNT(*) FROM facturables WHERE mes = ? GROUP BY categoria", (mes,)
            ).fetchall())
            pendientes = self._db.execute(
                """SELECT COUNT(*) FROM recordatorios_enviados r WHERE r.mes = ? AND r.wamid != ''
                   AND NOT EXISTS (SELECT 1 FROM facturables f WHERE f.wamid = r.wamid)""", (mes,)
            ).fetchone()[0]
        precio_def = max(precios.values()) if precios else 0.0
        euros = sum(n * precios.get(c, precio_def) for c, n in por_categoria.items())
        euros += pendientes * precios.get("utility", precio_def)
        return {"euros": round(euros, 2), "mensajes_cobrados": por_categoria,
                "recordatorios_sin_confirmar_cobro": pendientes}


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
