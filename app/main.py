"""Servidor web: recibe los webhooks de WhatsApp y contesta con el asistente.

Arranque: uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse

from .assistant import Asistente
from .config import Settings
from .koibox import KoiboxClient
from .store import Store
from .whatsapp import WhatsAppClient, extraer_mensajes, firma_valida

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("selfie")

app = FastAPI(title="Selfie Beauty · asistente de WhatsApp")

SOLO_TEXTO = ("Por ahora solo puedo leer mensajes de texto. ¿Me lo escribes, por favor? "
              "Si prefieres, llámanos al 954 42 48 13.")


@lru_cache
def componentes() -> tuple[Settings, Store, WhatsAppClient, Asistente]:
    s = Settings.from_env()
    store = Store(s.db_path)
    wa = WhatsAppClient(s.wa_token, s.wa_phone_number_id, s.graph_api_version)
    koibox = KoiboxClient(s.koibox_api_key, s.koibox_base_url)

    def avisar_equipo(telefono: str, motivo: str) -> None:
        # Solo llega si la persona avisada escribió al número en las últimas 24 h (regla de Meta).
        for destino in s.avisos_a:
            wa.enviar_texto(destino, f"Atender por WhatsApp a +{telefono}: {motivo}")

    return s, store, wa, Asistente(s, koibox, store, avisar_equipo=avisar_equipo)


@app.get("/salud")
def salud() -> dict:
    return {"ok": True}


@app.get("/webhook")
def verificar(request: Request) -> Response:
    """Meta llama aquí una vez al configurar el webhook."""
    s = componentes()[0]
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == s.wa_verify_token:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=403)


@app.post("/webhook")
async def recibir(request: Request, tareas: BackgroundTasks) -> dict:
    s, store, _, _ = componentes()
    cuerpo = await request.body()
    if not firma_valida(s.wa_app_secret, cuerpo, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401)
    payload = json.loads(cuerpo)

    # Si recepción contesta desde la app del móvil (coexistencia), el asistente se calla.
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") == "smb_message_echoes":
                for eco in change.get("value", {}).get("message_echoes", []):
                    if eco.get("to"):
                        store.pasar_a_humano(eco["to"])
                        log.info("Recepción contestó a %s desde la app: asistente en pausa", eco["to"])

    for m in extraer_mensajes(payload):
        if m["id"] and store.marcar_procesado(m["id"]):
            tareas.add_task(procesar, m)
    # Meta necesita un 200 rápido; el trabajo se hace después.
    return {"ok": True}


def procesar(m: dict) -> None:
    _, store, wa, asistente = componentes()
    try:
        if m["tipo"] not in ("text", "button", "interactive") or not m["texto"].strip():
            if not store.en_manos_humanas(m["telefono"]):
                wa.enviar_texto(m["telefono"], SOLO_TEXTO)
            return
        respuesta = asistente.responder(m["telefono"], m["nombre"], m["texto"])
        if respuesta:
            wa.enviar_texto(m["telefono"], respuesta)
    except Exception:
        log.exception("Error procesando el mensaje %s", m.get("id"))
