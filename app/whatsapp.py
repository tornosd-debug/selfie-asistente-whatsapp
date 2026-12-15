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
                if tipo == "text":
                    texto = m.get("text", {}).get("body", "")
                elif tipo == "button":
                    texto = m.get("button", {}).get("text", "")
                elif tipo == "interactive":
                    inter = m.get("interactive", {})
                    elegido = inter.get("button_reply") or inter.get("list_reply") or {}
                    texto = elegido.get("title", "")
                salida.append({
                    "id": m.get("id"), "telefono": m.get("from"),
                    "nombre": nombres.get(m.get("from"), ""), "tipo": tipo, "texto": texto,
                })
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
                         idioma: str = "es") -> dict:
        """Mensajes que inicia el negocio (p. ej. recordatorios): necesitan plantilla aprobada por Meta."""
        return self._post({
            "messaging_product": "whatsapp", "to": telefono, "type": "template",
            "template": {
                "name": plantilla, "language": {"code": idioma},
                "components": [{
                    "type": "body",
                    "parameters": [{"type": "text", "text": p} for p in parametros],
                }],
            },
        })
