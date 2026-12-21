"""Envío de SMS con un móvil Android (app «SMS Gateway for Android», código abierto) y su SIM.

OlivIA llama por HTTP a la app, que manda el SMS con la tarifa de la SIM. Dos modos, con la misma API:
- nube de la app: SMS_GATEWAY_URL vacío (usa https://api.sms-gate.app/3rdparty/v1), accesible desde Railway;
- servidor local del móvil: solo sirve si OlivIA puede alcanzar su IP (no es el caso desde Railway).

Variables: SMS_GATEWAY_USER, SMS_GATEWAY_PASSWORD (y opcional SMS_GATEWAY_URL). Sin usuario y contraseña, el canal
SMS queda apagado.
"""

from __future__ import annotations

import logging
import os

import httpx

log = logging.getLogger("olivia.sms")

URL_NUBE = "https://api.sms-gate.app/3rdparty/v1"


def sms_configurado() -> bool:
    return bool(os.environ.get("SMS_GATEWAY_USER", "").strip() and os.environ.get("SMS_GATEWAY_PASSWORD", "").strip())


def enviar_sms(telefono: str, texto: str) -> None:
    """Manda `texto` al móvil `telefono` (con o sin +; solo cifras con prefijo de país). Lanza si falla."""
    if not sms_configurado():
        raise RuntimeError("El canal SMS no está configurado")
    base = (os.environ.get("SMS_GATEWAY_URL", "").strip() or URL_NUBE).rstrip("/")
    numero = "+" + "".join(ch for ch in telefono if ch.isdigit())
    r = httpx.post(f"{base}/messages", timeout=15,
                   auth=(os.environ["SMS_GATEWAY_USER"].strip(), os.environ["SMS_GATEWAY_PASSWORD"].strip()),
                   json={"textMessage": {"text": texto}, "phoneNumbers": [numero]})
    r.raise_for_status()
