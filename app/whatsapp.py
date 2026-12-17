"""Envío y recepción de mensajes con la WhatsApp Cloud API de Meta (sin intermediarios)."""

from __future__ import annotations

import hashlib
import hmac
import logging

import httpx


def firma_valida(app_secret: str, cuerpo: bytes, cabecera: str | None) -> bool:
    """Comprueba la cabecera X-Hub-Signature-256 que Meta añade a cada webhook."""
    if not cabecera or not cabecera.startswith("sha256="):
        return False
    esperado = hmac.new(app_secret.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera.removeprefix("sha256="))


def extraer_mensajes(payload: dict) -> list[dict]:
    """Devuelve [{id, telefono, nombre, tipo, texto}] de un webhook de Meta."""
    salida = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            nombres = {c.get("wa_id"): c.get("profile", {}).get("name", "")
                       for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                tipo = m.get("type")
                texto = ""
                # Botones: Meta devuelve el texto del botón y el "payload"/"id" que pusimos al enviarlo
                payload = ""
                if tipo == "text":
                    texto = m.get("text", {}).get("body", "")
                elif tipo == "button":
                    texto = m.get("button", {}).get("text", "")
                    payload = m.get("button", {}).get("payload", "")
                elif tipo == "interactive":
                    inter = m.get("interactive", {})
                    elegido = inter.get("button_reply") or inter.get("list_reply") or {}
                    texto = elegido.get("title", "")
                    payload = elegido.get("id", "")
                fila = {
                    "id": m.get("id"), "telefono": m.get("from"),
                    "nombre": nombres.get(m.get("from"), ""), "tipo": tipo, "texto": texto,
                }
                if payload:
                    fila["payload"] = payload
                salida.append(fila)
    return salida


def extraer_cobros(payload: dict) -> list[dict]:
    """[{wamid, categoria}] de los avisos de estado que Meta marca como cobrables (pricing.billable)."""
    salida = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []) or []:
                pricing = st.get("pricing") or {}
                if pricing.get("billable") and st.get("id"):
                    salida.append({"wamid": st["id"], "categoria": str(pricing.get("category", ""))})
    return salida

log = logging.getLogger("selfie.whatsapp")


class WhatsAppClient:
    def __init__(self, token: str, phone_number_id: str, version: str = "v25.0",
                 http: httpx.Client | None = None):
        self._http = http or httpx.Client(timeout=20.0)
        self._url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
        self._headers = {"Authorization": f"Bearer {token}"}

    def _post(self, cuerpo: dict) -> dict:
        resp = self._http.post(self._url, headers=self._headers, json=cuerpo)
        if resp.is_error:
            # El cuerpo de Meta explica el motivo (número no permitido, ventana de 24 h, token caducado...).
            log.error("WhatsApp rechazó el envío (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    def enviar_texto(self, telefono: str, texto: str) -> dict:
        return self._post({
            "messaging_product": "whatsapp", "to": telefono, "type": "text",
            "text": {"body": texto[:4096], "preview_url": False},
        })

    def enviar_plantilla(self, telefono: str, plantilla: str, parametros: list[str],
                         idioma: str = "es", botones: list[str] | None = None) -> dict:
        """Mensajes que inicia el negocio (p. ej. recordatorios): necesitan plantilla aprobada por Meta.

        botones: payload de cada botón de respuesta rápida de la plantilla, en orden; Meta lo
        devuelve tal cual cuando la clienta lo pulsa."""
        componentes = [{
            "type": "body",
            "parameters": [{"type": "text", "text": p} for p in parametros],
        }]
        for i, carga in enumerate(botones or []):
            componentes.append({"type": "button", "sub_type": "quick_reply", "index": str(i),
                                "parameters": [{"type": "payload", "payload": carga}]})
        return self._post({
            "messaging_product": "whatsapp", "to": telefono, "type": "template",
            "template": {"name": plantilla, "language": {"code": idioma}, "components": componentes},
        })

    def enviar_botones(self, telefono: str, texto: str, botones: list[tuple[str, str]]) -> dict:
        """Mensaje con hasta 3 botones [(id, título ≤20 letras)]. Solo dentro de las 24 h."""
        return self._post({
            "messaging_product": "whatsapp", "to": telefono, "type": "interactive",
            "interactive": {
                "type": "button", "body": {"text": texto[:1024]},
                "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t[:20]}}
                                       for i, t in botones[:3]]},
            },
        })


def wamid_de(respuesta: dict) -> str:
    """Id del mensaje que devuelve Meta al aceptar un envío."""
    mensajes = respuesta.get("messages") or [{}]
    return str(mensajes[0].get("id") or "")
