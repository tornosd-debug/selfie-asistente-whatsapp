"""Servidor web: recibe los webhooks de WhatsApp y contesta con el asistente.

Arranque: uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import anthropic
import httpx

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse

from . import plantillas, recordatorios
from .assistant import Asistente
from .config import Settings
from .koibox import KoiboxClient
from .store import Store
from .whatsapp import WhatsAppClient, extraer_cobros, extraer_mensajes, firma_valida

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("selfie")

app = FastAPI(title="Selfie Beauty · asistente de WhatsApp")

# Mismo mensaje que la respuesta rápida "audiosyllamadas" del equipo
SOLO_TEXTO = ("Buenas, no podemos escuchar audios ni llamadas de WhatsApp (llamadas normales sí). "
              "¿Nos lo escribes, por favor? Si prefieres, llámanos al 954 42 48 13.")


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


@lru_cache
def contexto_recordatorios() -> recordatorios.Contexto:
    s, store, wa, asistente = componentes()
    return recordatorios.Contexto(s, asistente.agenda, store, wa,
                                  avisar_equipo=asistente.avisar_equipo, asistente=asistente)


@app.on_event("startup")
def programar_recordatorios() -> None:
    """Con RECORDATORIOS_ACTIVOS=si, manda cada día los recordatorios de mañana (ver app/recordatorios.py)."""
    if os.environ.get("RECORDATORIOS_ACTIVOS", "no").strip().lower() not in ("si", "sí", "1", "true"):
        log.info("Recordatorios apagados (RECORDATORIOS_ACTIVOS != si)")
        return
    recordatorios.arrancar_programador(contexto_recordatorios)


@app.on_event("startup")
def suscribir_waba() -> None:
    """Pide a Meta que mande los mensajes de la cuenta de WhatsApp (WA_WABA_ID) a esta app.

    Es idempotente: si ya estaba suscrita, no cambia nada. Sin esto, Meta no reenvía
    los mensajes reales al webhook aunque el webhook esté verificado.
    """
    waba = os.environ.get("WA_WABA_ID", "").strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not (waba.isdigit() and token):
        return
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    try:
        r = httpx.post(f"https://graph.facebook.com/{version}/{waba}/subscribed_apps",
                       headers={"Authorization": f"Bearer {token}"}, timeout=15)
        log.info("Suscripción de la cuenta de WhatsApp %s a la app: %s %s",
                 waba, r.status_code, r.text[:300])
    except httpx.HTTPError:
        log.exception("No se pudo suscribir la cuenta de WhatsApp %s", waba)


@app.get("/salud")
def salud() -> dict:
    return {"ok": True}


VARIABLES = ("KOIBOX_API_KEY", "ANTHROPIC_API_KEY", "WA_TOKEN", "WA_PHONE_NUMBER_ID",
             "WA_VERIFY_TOKEN", "WA_APP_SECRET")


@app.get("/diagnostico")
def diagnostico(waba: str | None = None) -> dict:
    """Comprueba que cada servicio responde con las claves puestas, sin mostrar ninguna clave."""
    env = {k: bool(os.environ.get(k, "").strip()) for k in VARIABLES}
    resultado: dict = {"variables_puestas": env}

    if env["KOIBOX_API_KEY"]:
        try:
            k = KoiboxClient(os.environ["KOIBOX_API_KEY"].strip(),
                             os.environ.get("KOIBOX_BASE_URL", Settings.koibox_base_url))
            resultado["koibox"] = {"ok": True, "servicios_online": len(k.servicios())}
        except Exception as e:  # noqa: BLE001 - se informa del tipo de error, nada más
            resultado["koibox"] = {"ok": False, "error": type(e).__name__, "detalle": str(e)[:200]}

    if env["ANTHROPIC_API_KEY"]:
        modelo = os.environ.get("CLAUDE_MODEL", Settings.claude_model)
        try:
            anthropic.Anthropic().models.retrieve(modelo)
            resultado["claude"] = {"ok": True, "modelo": modelo}
        except anthropic.APIError as e:
            resultado["claude"] = {"ok": False, "modelo": modelo, "error": type(e).__name__}

    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    if env["WA_TOKEN"] and env["WA_PHONE_NUMBER_ID"]:
        try:
            r = httpx.get(
                f"https://graph.facebook.com/{version}/{os.environ['WA_PHONE_NUMBER_ID'].strip()}",
                params={"fields": "display_phone_number,verified_name"},
                headers={"Authorization": f"Bearer {os.environ['WA_TOKEN'].strip()}"},
                timeout=15,
            )
            datos = r.json()
            resultado["whatsapp"] = ({"ok": True, "numero": datos.get("display_phone_number"),
                                      "nombre": datos.get("verified_name")}
                                     if r.status_code == 200 else
                                     {"ok": False, "error": datos.get("error", {}).get("message", r.status_code)})
        except httpx.HTTPError as e:
            resultado["whatsapp"] = {"ok": False, "error": type(e).__name__}

    # ¿Está la cuenta de WhatsApp (WABA) enviando sus webhooks a alguna app? Solo lectura.
    if waba and waba.isdigit() and env["WA_TOKEN"]:
        try:
            r = httpx.get(
                f"https://graph.facebook.com/{version}/{waba}/subscribed_apps",
                headers={"Authorization": f"Bearer {os.environ['WA_TOKEN'].strip()}"},
                timeout=15,
            )
            datos = r.json()
            resultado["waba_apps_suscritas"] = (
                [a.get("whatsapp_business_api_data", {}).get("name") for a in datos.get("data", [])]
                if r.status_code == 200 else {"error": datos.get("error", {}).get("message")})
        except httpx.HTTPError as e:
            resultado["waba_apps_suscritas"] = {"error": type(e).__name__}
    return resultado


@app.get("/diagnostico/estados")
def estados_de_citas() -> dict:
    """Estados de cita que usa este centro en Koibox (id, nombre y cuántas citas), para
    saber qué id poner en ESTADO_ANULADA_ID. Solo lectura y sin datos de clientas."""
    clave = os.environ.get("KOIBOX_API_KEY", "").strip()
    if not clave:
        raise HTTPException(503, "Falta KOIBOX_API_KEY")
    k = KoiboxClient(clave, os.environ.get("KOIBOX_BASE_URL", Settings.koibox_base_url))
    hoy = date.today()
    citas = k.citas_entre((hoy - timedelta(days=30)).isoformat(), (hoy + timedelta(days=15)).isoformat())
    cuenta: dict[tuple, int] = {}
    for c in citas:
        e = c.get("estado")
        if isinstance(e, dict):
            clave_e = (e.get("id", e.get("value")), e.get("nombre") or e.get("text") or "")
            cuenta[clave_e] = cuenta.get(clave_e, 0) + 1
    return {"citas_revisadas": len(citas),
            "estados": [{"id": i, "nombre": n, "citas": c}
                        for (i, n), c in sorted(cuenta.items(), key=lambda x: -x[1])]}


@app.get("/diagnostico/recordatorios")
def diagnostico_recordatorios() -> dict:
    """Qué haría la próxima tanda y cuánto llevamos gastado este mes. Solo lectura, sin datos de clientas."""
    ctx = contexto_recordatorios()
    s = ctx.settings
    ahora = datetime.now(ZoneInfo(s.timezone))
    mes = recordatorios.mes_de(ahora)
    gasto = ctx.store.gasto_mes(mes, s.precios_eur)
    resultado: dict = {
        "activos": s.recordatorios_activos,
        "modo_prueba_solo_a": len(s.recordatorios_solo_a),
        "plantilla": s.recordatorio_plantilla, "idioma": s.recordatorio_idioma,
        "hora": s.recordatorio_hora, "hora_limite": s.recordatorio_hora_limite,
        "anular_desde_recordatorio": bool(s.recordatorio_anular and s.estado_anulada_id),
        "confirmar_en_koibox": bool(s.estado_confirmada_id),
        "gasto_whatsapp_mes": {**gasto, "tope_euros": s.tope_whatsapp_eur_mes},
        "respuestas_mes": ctx.store.resumen_respuestas(mes),
    }
    try:
        sim = recordatorios.enviar_tanda(ctx, simular=True)
        resultado["proxima_tanda"] = {
            **{k: sim[k] for k in ("fecha_citas", "clientas", "omitidos", "parado_por_tope")},
            "se_mandarian": sim["enviados"],
            "coste_estimado_euros": round(sim["enviados"] * s.precios_eur.get("utility", 0), 2),
        }
    except Exception as e:  # noqa: BLE001
        resultado["proxima_tanda"] = {"error": type(e).__name__, "detalle": str(e)[:200]}
    waba = os.environ.get("WA_WABA_ID", "").strip()
    if waba.isdigit():
        try:
            resultado["plantilla_en_meta"] = [
                {"idioma": p.get("language"), "estado": p.get("status"), "categoria": p.get("category"),
                 "motivo_rechazo": p.get("rejected_reason")}
                for p in plantillas.estado(s.recordatorio_plantilla)] or "no existe todavía"
        except Exception as e:  # noqa: BLE001
            resultado["plantilla_en_meta"] = {"error": type(e).__name__}
    return resultado


@app.get("/webhook")
def verificar(request: Request) -> Response:
    """Meta llama aquí una vez al configurar el webhook."""
    s = componentes()[0]
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == s.wa_verify_token:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=403)


def solo_nuestro_numero(payload: dict, phone_number_id: str) -> dict:
    """Quita los avisos de otros números de la app (p. ej. el de prueba de Meta):
    el asistente solo atiende, y solo contesta, por el número configurado."""
    if not phone_number_id:
        return payload
    entradas = []
    for entry in payload.get("entry", []):
        cambios = [c for c in entry.get("changes", [])
                   if (c.get("value", {}).get("metadata", {}) or {}).get("phone_number_id", phone_number_id)
                   == phone_number_id]
        if len(cambios) != len(entry.get("changes", [])):
            log.info("Ignorado aviso de otro número de WhatsApp (no es %s)", phone_number_id)
        entradas.append({**entry, "changes": cambios})
    return {**payload, "entry": entradas}


@app.post("/webhook")
async def recibir(request: Request, tareas: BackgroundTasks) -> dict:
    s, store, _, _ = componentes()
    cuerpo = await request.body()
    if not firma_valida(s.wa_app_secret, cuerpo, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401)
    payload = solo_nuestro_numero(json.loads(cuerpo), s.wa_phone_number_id)

    # Si recepción contesta desde la app del móvil (coexistencia), el asistente se calla.
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") == "smb_message_echoes":
                for eco in change.get("value", {}).get("message_echoes", []):
                    if eco.get("to"):
                        store.pasar_a_humano(eco["to"])
                        log.info("Recepción contestó a %s desde la app: asistente en pausa", eco["to"])
                        # Se guarda como ejemplo de cómo habla el equipo (ver app/estilo.py)
                        if eco.get("type") == "text":
                            store.anotar_respuesta_equipo(eco["to"], eco.get("text", {}).get("body", ""))

    # Lo que Meta dice que cobra: para llevar la cuenta del gasto del mes (tope de recordatorios)
    mes = recordatorios.mes_de(datetime.now(ZoneInfo(s.timezone)))
    for cobro in extraer_cobros(payload):
        store.anotar_facturable(cobro["wamid"], cobro["categoria"], mes)

    # Estados de entrega (sent/delivered/read/failed): si Meta no pudo entregar, que conste el motivo.
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []) or []:
                if st.get("status") == "failed":
                    log.error("WhatsApp no pudo entregar a %s: %s", st.get("recipient_id"),
                              json.dumps(st.get("errors", []), ensure_ascii=False)[:500])
                else:
                    log.info("Estado del mensaje a %s: %s", st.get("recipient_id"), st.get("status"))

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
        if recordatorios.es_respuesta(m.get("payload")):
            recordatorios.atender_boton(contexto_recordatorios(), m["telefono"], m["nombre"],
                                        m["payload"], m["texto"])
            return
        if recordatorios.es_baja(m["texto"]):
            recordatorios.atender_baja(contexto_recordatorios(), m["telefono"])
            return
        store.anotar_mensaje_clienta(m["telefono"], m["texto"])
        respuesta = asistente.responder(m["telefono"], m["nombre"], m["texto"])
        if respuesta:
            wa.enviar_texto(m["telefono"], respuesta)
    except Exception:
        log.exception("Error procesando el mensaje %s", m.get("id"))
