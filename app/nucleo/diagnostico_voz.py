"""Configuración › Llamadas › Diagnóstico de voz (solo la propietaria, solo lectura).

Lee con las API de Retell y Zadarma, usando variables de Railway (nunca se muestran ni se guardan):
- RETELL_API_KEY: últimas llamadas con su estado y motivo de desconexión (y el coste, para ver el gasto).
- ZADARMA_API_KEY + ZADARMA_API_SECRET: saldo, líneas SIP, desvíos configurados y últimas llamadas.
Cada bloque falla por separado: si falta la variable, dice cuál. Retell no ofrece el saldo por API; se ve en su Billing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends

from .api import Quien, solo_admin

router = APIRouter(prefix="/api/v1", tags=["llamadas"])
ZADARMA = "https://api.zadarma.com"
RETELL = "https://api.retellai.com"


def firma_zadarma(metodo: str, params: dict, secreto: str) -> str:
    """base64(hex(HMAC-SHA1(método + parámetros + md5(parámetros)))), como pide Zadarma."""
    cadena = urlencode(sorted(params.items()))
    datos = metodo + cadena + hashlib.md5(cadena.encode()).hexdigest()
    hexa = hmac.new(secreto.encode(), datos.encode(), hashlib.sha1).hexdigest()
    return base64.b64encode(hexa.encode()).decode()


def _zadarma(metodo: str, params: dict | None = None) -> dict:
    clave = os.environ.get("ZADARMA_API_KEY", "").strip()
    secreto = os.environ.get("ZADARMA_API_SECRET", "").strip()
    if not clave or not secreto:
        raise RuntimeError("Faltan ZADARMA_API_KEY y/o ZADARMA_API_SECRET en Railway")
    params = params or {}
    r = httpx.get(ZADARMA + metodo, params=sorted(params.items()), timeout=15,
                     headers={"Authorization": f"{clave}:{firma_zadarma(metodo, params, secreto)}"})
    r.raise_for_status()
    return r.json()


def _fecha(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return ""


def _items(cuerpo) -> list[dict]:
    """La v3 de Retell devuelve {"has_more", "items": [...]}; la antigua, una lista."""
    return cuerpo.get("items", []) if isinstance(cuerpo, dict) else list(cuerpo or [])


def retell() -> dict:
    clave = os.environ.get("RETELL_API_KEY", "").strip()
    if not clave:
        return {"error": "Falta RETELL_API_KEY en Railway"}
    try:
        r = httpx.post(f"{RETELL}/v3/list-calls", timeout=15, headers={"Authorization": f"Bearer {clave}"},
                       json={"limit": 25, "sort_order": "descending"})
        if r.status_code >= 400:
            return {"error": f"Retell {r.status_code}: {r.text[:300]}"}
        llamadas = [{"inicio": _fecha(c.get("start_timestamp")), "estado": c.get("call_status"),
                     "motivo_desconexion": c.get("disconnection_reason"), "desde": c.get("from_number"),
                     "hasta": c.get("to_number"), "coste": (c.get("call_cost") or {}).get("combined_cost")}
                    for c in _items(r.json())]
        out = {"llamadas": llamadas, "saldo": "Retell no da el saldo por API: míralo en Billing"}
        for nombre, ruta in (("concurrencia", "/get-concurrency"), ("numeros", "/list-phone-numbers")):
            try:
                x = httpx.get(RETELL + ruta, timeout=15, headers={"Authorization": f"Bearer {clave}"})
                out[nombre] = x.json() if x.status_code < 400 else f"{x.status_code}: {x.text[:200]}"
            except Exception as e:  # noqa: BLE001
                out[nombre] = f"{e.__class__.__name__}"
        return out
    except Exception as e:  # noqa: BLE001
        return {"error": f"Retell: {e.__class__.__name__}: {str(e)[:200]}"}


def zadarma() -> dict:
    out: dict = {}
    pedidos = {
        "saldo": ("/v1/info/balance/", {}),
        "lineas_sip": ("/v1/sip/", {}),
        "desvios": ("/v1/sip/redirection/", {}),
        "numeros": ("/v1/direct_numbers/", {}),
        "estado_sip": ("/v1/sip/278620/status/", {}),
        "centralita": ("/v1/pbx/internal/", {}),
        "estadisticas_pbx": ("/v1/statistics/pbx/", {"start": (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d 00:00:00"),
                                                     "end": datetime.now(timezone.utc).strftime("%Y-%m-%d 23:59:59")}),
        "llamadas": ("/v1/statistics/", {"start": (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d 00:00:00"),
                                          "end": datetime.now(timezone.utc).strftime("%Y-%m-%d 23:59:59")}),
    }
    for nombre, (metodo, params) in pedidos.items():
        try:
            datos = _zadarma(metodo, params)
            if nombre == "llamadas":
                datos = {"total": len(datos.get("stats") or []), "ultimas": (datos.get("stats") or [])[:25], "crudo": {k: v for k, v in datos.items() if k != "stats"}}
            out[nombre] = datos
        except Exception as e:  # noqa: BLE001
            out[nombre] = {"error": f"{e.__class__.__name__}: {str(e)[:200]}"}
    return out


@router.get("/llamadas/diagnostico-voz")
def diagnostico_voz(_q: Quien = Depends(solo_admin)) -> dict:
    from ..whatsapp import envios_automaticos
    return {"retell": retell(), "zadarma": zadarma(),
            "envios_automaticos": envios_automaticos(),
            "recordatorios_activos": os.environ.get("RECORDATORIOS_ACTIVOS", "no").lower() == "si"}
