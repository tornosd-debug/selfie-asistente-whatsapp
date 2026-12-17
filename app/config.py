"""Configuración leída de variables de entorno.

Ninguna clave va en el código: todas se ponen en el servidor (archivo .env o
panel del proveedor de hosting). Ver .env.example.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


# Tarifa Meta en EUR para números +34 desde el 1-oct-2026 (comprobar en la tabla oficial de Meta
# y corregir con PRECIOS_WHATSAPP_JSON si cambia). "service" = respuestas dentro de las 24 h,
# gratis las 1.000 primeras de cada mes: Meta lo indica en cada aviso de estado (billable).
PRECIOS_EUR = {"utility": 0.0166, "service": 0.0166, "marketing": 0.0585, "authentication": 0.0166}


def _si(name: str) -> bool:
    return os.environ.get(name, "no").strip().lower() in ("si", "sí", "1", "true")


def _int_o_none(name: str) -> int | None:
    v = os.environ.get(name, "").strip()
    return int(v) if v else None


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

    # --- Recordatorios de cita (ver docs/recordatorios.md). Apagados por defecto. ---
    recordatorios_activos: bool = False
    recordatorio_plantilla: str = "recordatorio_cita"
    recordatorio_idioma: str = "es_ES"
    # A partir de esta hora (local) se mandan los del día siguiente; después de la hora límite ya no
    recordatorio_hora: str = "11:00"
    recordatorio_hora_limite: str = "20:00"
    recordatorio_dias_antes: int = 1
    # Modo prueba: si hay números aquí, SOLO se envía a ellos (formato 34600111222)
    recordatorios_solo_a: tuple[str, ...] = ()
    # "Anular cita" desde el recordatorio anula en Koibox sin pasar por recepción (necesita estado_anulada_id)
    recordatorio_anular: bool = False
    # Si se pone, "Confirmo" cambia la cita a este estado de Koibox; si no, solo se anota aquí
    estado_confirmada_id: int | None = None

    # --- Control de gasto de WhatsApp (tarifas Meta en EUR para España, por mensaje entregado) ---
    tope_whatsapp_eur_mes: float = 35.0
    precios_eur: dict[str, float] = field(default_factory=lambda: dict(PRECIOS_EUR))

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
            recordatorios_activos=_si("RECORDATORIOS_ACTIVOS"),
            recordatorio_plantilla=os.environ.get("RECORDATORIO_PLANTILLA", cls.recordatorio_plantilla),
            recordatorio_idioma=os.environ.get("RECORDATORIO_IDIOMA", cls.recordatorio_idioma),
            recordatorio_hora=os.environ.get("RECORDATORIO_HORA", cls.recordatorio_hora),
            recordatorio_hora_limite=os.environ.get("RECORDATORIO_HORA_LIMITE", cls.recordatorio_hora_limite),
            recordatorio_dias_antes=int(os.environ.get("RECORDATORIO_DIAS_ANTES", "1")),
            recordatorios_solo_a=tuple(
                t.strip().lstrip("+") for t in os.environ.get("RECORDATORIOS_SOLO_A", "").split(",") if t.strip()
            ),
            recordatorio_anular=_si("RECORDATORIO_ANULAR"),
            estado_confirmada_id=_int_o_none("ESTADO_CONFIRMADA_ID"),
            tope_whatsapp_eur_mes=float(os.environ.get("TOPE_WHATSAPP_EUR_MES", "35")),
            precios_eur={**PRECIOS_EUR, **json.loads(os.environ.get("PRECIOS_WHATSAPP_JSON", "{}"))},
        )
