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


def preparar_local(sesiones, dia: str) -> list[dict]:
    """Lo mismo desde la agenda de OlivIA (modo OlivIA): citas de origen «olivia» y las copiadas de Koibox.
    Una cita no sale dos veces: son filas distintas y las de OlivIA no tienen koibox_id. La marca de «ya
    enviado» usa el id de Koibox si lo hay (conserva las marcas de antes) y, si no, el id de OlivIA en negativo."""
    from datetime import date as _date

    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from .nucleo.modelos import Cita

    por_clienta: dict[int, list] = defaultdict(list)
    with sesiones() as s:
        q = (select(Cita).options(selectinload(Cita.clienta), selectinload(Cita.estado))
             .where(Cita.fecha == _date.fromisoformat(dia), Cita.borrada_en_koibox.is_(False),
                    Cita.clienta_id.is_not(None), Cita.hora_inicio.is_not(None)))
        for c in s.scalars(q):
            if _activa({"estado": {"nombre": c.estado.nombre if c.estado else ""}}):
                por_clienta[c.clienta_id].append(c)
        envios = []
        for citas in por_clienta.values():
            citas.sort(key=lambda c: c.hora_inicio)
            cl = citas[0].clienta
            movil = cl.movil_normalizado
            if not movil or not cl.activa or cl.unida_a_id:
                continue
            primera = citas[0]
            envios.append({
                "cita_id": primera.koibox_id or -primera.id, "telefono": movil,
                "nombre": (cl.nombre or "").strip() or "hola", "hora": primera.hora_inicio.strftime("%H:%M"),
                "servicios": ", ".join(c.titulo or "" for c in citas)[:200],
            })
    return envios


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if os.environ.get("RECORDATORIOS_ACTIVOS", "no").lower() != "si" or os.environ.get("ENVIOS_AUTOMATICOS", "si").strip().lower() == "no":
        log.info("Recordatorios desactivados (RECORDATORIOS_ACTIVOS != si)")
        return
    s = Settings.from_env()
    plantilla = os.environ.get("RECORDATORIO_PLANTILLA", "recordatorio_cita")
    wa = WhatsAppClient(s.wa_token, s.wa_phone_number_id, s.graph_api_version)
    store = Store(s.db_path)
    manana = datetime.now(ZoneInfo(s.timezone)).date() + timedelta(days=1)
    texto_dia = f"{DIAS[manana.weekday()]} {manana.day}/{manana.month}"
    enviados = 0
    if s.modo_olivia:
        from .nucleo.nucleo import nucleo_global
        n = nucleo_global()
        if n is None:
            log.error("Modo OlivIA sin núcleo: no se envía nada")
            return
        pendientes = preparar_local(n.sesiones, manana.isoformat())
    else:
        pendientes = preparar(KoiboxClient(s.koibox_api_key, s.koibox_base_url), manana.isoformat())
    for e in pendientes:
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
