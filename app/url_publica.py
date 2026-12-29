"""Dirección pública de la app (reservas, pagos, firmas). Un solo sitio para cambiarla.

Orden: variable URL_PUBLICA de Railway → DEFECTO. Cuando el subdominio propio esté activo
(CNAME en DonDominio + dominio personalizado en Railway) se pone aquí y deja de salir la dirección de Railway.
"""
from __future__ import annotations

import os

RAILWAY = "https://selfie-asistente-whatsapp-production.up.railway.app"
DEFECTO = "https://app.selfie-beauty.com"


def url_publica() -> str:
    return (os.environ.get("URL_PUBLICA", "").strip() or DEFECTO).rstrip("/")
