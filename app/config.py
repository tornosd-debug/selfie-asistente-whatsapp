"""Configuración leída de variables de entorno.

Ninguna clave va en el código: todas se ponen en el servidor (archivo .env o
panel del proveedor de hosting). Ver .env.example.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _req(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Falta la variable de entorno {name}")
    return value


@dataclass(frozen=True)
class Settings:
    # Koibox
    koibox_api_key: str
    koibox_base_url: str = "https://api.koibox.cloud/api"

    # WhatsApp Cloud API (Meta)
    wa_token: str = ""
    wa_phone_number_id: str = ""
    wa_verify_token: str = ""
    wa_app_secret: str = ""
    graph_api_version: str = "v25.0"

    # Claude
    claude_model: str = "claude-haiku-5-5"
    claude_effort: str = "low"

    # Negocio
    timezone: str = "Europe/Madrid"
    nombre_negocio: str = "Selfie Beauty"
    # Mapa id de empleada en Koibox -> nombre, p. ej. {"123": "Marga"}
    empleadas: dict[str, str] = field(default_factory=dict)
    # Teléfonos (formato internacional sin +) que reciben avisos de "pasar a persona"
    avisos_a: tuple[str, ...] = ()

    db_path: str = "data/conversaciones.sqlite3"
    # Guía de estilo del salón (rasgos y ejemplos reales); ver app/estilo.py
    estilo_path: str = "estilo/estilo.md"
    # Cambiar y anular citas desde WhatsApp. Apagado hasta probarlo con una cita de prueba.
    cambios_citas: bool = False
    # Id del estado "Anulada" en Koibox (ver /diagnostico/estados). Sin él no se anula.
    estado_anulada_id: int | None = None
    # Con menos antelación que esto, cambios y anulaciones pasan a recepción.
    horas_minimas_cambio: int = 24
    # «Modo OlivIA»: huecos, reservas, cambios y anulaciones solo en la agenda de OlivIA, sin escribir en Koibox
    # (ver app/nucleo/agenda_propia.py). Activo por defecto; MODO_OLIVIA=no vuelve a usar la API de Koibox.
    modo_olivia: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            koibox_api_key=_req("KOIBOX_API_KEY"),
            koibox_base_url=os.environ.get("KOIBOX_BASE_URL", cls.koibox_base_url),
            wa_token=_req("WA_TOKEN"),
            wa_phone_number_id=_req("WA_PHONE_NUMBER_ID"),
            wa_verify_token=_req("WA_VERIFY_TOKEN"),
            wa_app_secret=_req("WA_APP_SECRET"),
            graph_api_version=os.environ.get("GRAPH_API_VERSION", cls.graph_api_version),
            claude_model=os.environ.get("CLAUDE_MODEL", cls.claude_model),
            claude_effort=os.environ.get("CLAUDE_EFFORT", cls.claude_effort),
            timezone=os.environ.get("TZ_NEGOCIO", cls.timezone),
            nombre_negocio=os.environ.get("NOMBRE_NEGOCIO", cls.nombre_negocio),
            empleadas=json.loads(os.environ.get("EMPLEADAS_JSON", "{}")),
            avisos_a=tuple(
                t.strip() for t in os.environ.get("AVISOS_A", "").split(",") if t.strip()
            ),
            db_path=os.environ.get("DB_PATH", cls.db_path),
            estilo_path=os.environ.get("ESTILO_PATH", cls.estilo_path),
            cambios_citas=os.environ.get("CAMBIOS_CITAS", "no").strip().lower() in ("si", "sí", "1", "true"),
            estado_anulada_id=int(os.environ["ESTADO_ANULADA_ID"]) if os.environ.get("ESTADO_ANULADA_ID", "").strip() else None,
            horas_minimas_cambio=int(os.environ.get("HORAS_MINIMAS_CAMBIO", "24")),
            modo_olivia=os.environ.get("MODO_OLIVIA", "si").strip().lower() in ("si", "sí", "1", "true"),
        )
