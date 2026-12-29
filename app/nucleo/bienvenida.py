"""Descuento de bienvenida: un % solo para quien se da de alta por la web de reservas (/reservar/) y no tenía
ficha con ese móvil. Se marca en la ficha, se aplica una sola vez y de forma automática a los servicios de su
primera visita (en Caja y en el precio que ve al reservar). BIENVENIDA_PCT=0 lo apaga (por defecto 10)."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import quien, sesion, Quien
from .modelos import Clienta

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["bienvenida"])


def pct_configurado() -> int:
    try:
        return max(0, min(50, int(os.environ.get("BIENVENIDA_PCT", "10"))))
    except ValueError:
        return 10


def pct_pendiente(c: Clienta | None) -> int:
    """% de bienvenida que aún puede usar esta ficha (0 si no tiene o ya lo gastó)."""
    if c is None or not c.bienvenida_pct or c.bienvenida_usada_en is not None:
        return 0
    return int(c.bienvenida_pct)


def marcar_alta_web(n, ficha: dict) -> int:
    """Marca la ficha recién creada desde /reservar/. Devuelve el % concedido (0 si no se pudo). Nunca lanza."""
    pct = pct_configurado()
    if not pct or n is None or not ficha.get("id"):
        return 0
    try:
        with n.sesiones() as s:
            c = (s.get(Clienta, int(ficha["id"])) if n.modo_olivia
                 else s.scalar(select(Clienta).where(Clienta.koibox_id == int(ficha["id"]))))
            if c is None:
                return 0
            c.bienvenida_pct = pct
            s.commit()
            return pct
    except Exception:  # noqa: BLE001 - nunca debe estropear una reserva ya hecha
        log.exception("No se pudo marcar el descuento de bienvenida")
        return 0


def aplicar_en_venta(s: Session, clienta_id: int | None, lineas: list) -> int:
    """Pone el % de bienvenida en las líneas de servicio de la venta (si la clienta lo tiene pendiente).
    Devuelve el % aplicado (0 = nada). No lo gasta: eso lo hace `gastar` cuando la venta se guarda."""
    c = s.get(Clienta, clienta_id) if clienta_id else None
    pct = pct_pendiente(c)
    if not pct:
        return 0
    hecho = False
    for l in lineas:
        if l.servicio_id and not l.bono_servicio_id and not l.tipo in ("bono", "pack", "tarjeta_regalo"):
            l.descuento_pct = max(Decimal(l.descuento_pct or 0), Decimal(pct))
            hecho = True
    return pct if hecho else 0


def gastar(s: Session, clienta_id: int) -> None:
    c = s.get(Clienta, clienta_id)
    if c is not None and c.bienvenida_usada_en is None:
        c.bienvenida_usada_en = datetime.now(timezone.utc)


@router.get("/clientas/{clienta_id}/bienvenida")
def bienvenida(clienta_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe esa clienta")
    return {"pct": pct_pendiente(c)}
