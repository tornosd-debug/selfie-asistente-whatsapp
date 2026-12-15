"""Envía por WhatsApp el recordatorio de las citas de mañana.

Se ejecuta una vez al día (cron), por ejemplo a las 11:00:
    python -m app.recordatorios

Necesita una plantilla aprobada por Meta llamada como RECORDATORIO_PLANTILLA
(por defecto "recordatorio_cita") con tres variables en el cuerpo:
    Hola {{1}}, te recordamos tu cita en Selfie Beauty el {{2}}: {{3}}.
    Si no puedes venir, contéstanos a este mensaje. ¡Gracias!

Cada mensaje cuesta unos 0,017 € (categoría "utilidad", España).
No envía nada si RECORDATORIOS_ACTIVOS no vale "si": así no se duplican
avisos con otra herramienta que ya los mande.
"""

from __future__ import annotations

import logging
import os
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Settings
from .koibox import KoiboxClient
from .store import Store
from .whatsapp import WhatsAppClient

log = logging.getLogger("recordatorios")
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _id(valor) -> int | None:
    if isinstance(valor, dict):
        valor = valor.get("value") or valor.get("id")
    return int(valor) if valor else None


def _activa(cita: dict) -> bool:
    estado = cita.get("estado")
    nombre = (estado.get("nombre", "") if isinstance(estado, dict) else "").lower()
    return not any(p in nombre for p in ("anul", "perdid", "realiz"))


def preparar(koibox: KoiboxClient, dia: str) -> list[dict]:
    """Agrupa las citas del día por clienta: un solo recordatorio por persona."""
    por_clienta: dict[int, list[dict]] = defaultdict(list)
    for c in koibox.citas_entre(dia, dia):
        cid = _id(c.get("cliente"))
        if cid and _activa(c):
            por_clienta[cid].append(c)
    envios = []
    for cid, citas in por_clienta.items():
        citas.sort(key=lambda c: str(c.get("hora_inicio", "")))
        cliente = koibox._request("GET", f"clientes/{cid}/")
        movil = "".join(ch for ch in str(cliente.get("movil") or "") if ch.isdigit())
        if not movil or not cliente.get("is_active", True):
            continue
        if len(movil) == 9:
            movil = "34" + movil
        envios.append({
            "cita_id": _id(citas[0].get("id")),
            "telefono": movil,
            "nombre": str(cliente.get("nombre") or "").strip() or "hola",
            "hora": str(citas[0].get("hora_inicio", ""))[:5],
            "servicios": ", ".join(str(c.get("titulo") or "") for c in citas)[:200],
        })
    return envios


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if os.environ.get("RECORDATORIOS_ACTIVOS", "no").lower() != "si":
        log.info("Recordatorios desactivados (RECORDATORIOS_ACTIVOS != si)")
        return
    s = Settings.from_env()
    plantilla = os.environ.get("RECORDATORIO_PLANTILLA", "recordatorio_cita")
    koibox = KoiboxClient(s.koibox_api_key, s.koibox_base_url)
    wa = WhatsAppClient(s.wa_token, s.wa_phone_number_id, s.graph_api_version)
    store = Store(s.db_path)
    manana = datetime.now(ZoneInfo(s.timezone)).date() + timedelta(days=1)
    texto_dia = f"{DIAS[manana.weekday()]} {manana.day}/{manana.month}"
    enviados = 0
    for e in preparar(koibox, manana.isoformat()):
        if e["cita_id"] and store.recordatorio_enviado(e["cita_id"]):
            continue
        try:
            wa.enviar_plantilla(e["telefono"], plantilla,
                                [e["nombre"], f"{texto_dia} a las {e['hora']}", e["servicios"]])
            if e["cita_id"]:
                store.marcar_recordatorio(e["cita_id"])
            enviados += 1
        except Exception:
            log.exception("No se pudo enviar el recordatorio a %s", e["telefono"])
    log.info("Recordatorios enviados: %d", enviados)


if __name__ == "__main__":
    main()
