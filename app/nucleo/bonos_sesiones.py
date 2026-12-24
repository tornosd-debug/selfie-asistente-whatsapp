"""Gastar y deshacer sesiones de un bono (como la estrella de la línea de venta y «Ver sesiones» de Koibox)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .modelos import BonoSesion, BonoVendido, BonoVendidoServicio, Venta

ORIGEN_BONO = "olivia-bono"      # sesión de un bono ya vendido: sin ticket ni cobro
ZONA = ZoneInfo("Europe/Madrid")


def validar_uso(s: Session, bono_servicio_id: int, clienta_id: int | None, cantidad: int,
                ya_usadas: dict[int, int] | None = None) -> BonoVendidoServicio:
    """Comprueba que se pueden gastar `cantidad` sesiones de ese servicio del bono. `ya_usadas` cuenta las de otras
    líneas de la misma venta."""
    x = s.get(BonoVendidoServicio, bono_servicio_id)
    b = s.get(BonoVendido, x.bono_id) if x else None
    if x is None or b is None:
        raise HTTPException(404, "Ese servicio no está en el bono")
    if b.clienta_id != clienta_id:
        raise HTTPException(409, "Ese bono no es del cliente de la venta")
    if b.consumido or (b.caducidad and b.caducidad < datetime.now(ZONA).date()):
        raise HTTPException(409, f"El bono «{b.nombre}» está caducado o consumido")
    if cantidad < 1:
        raise HTTPException(400, "Cantidad no válida")
    previas = (ya_usadas or {}).get(x.id, 0)
    if x.restantes is not None and x.restantes < previas + cantidad:
        raise HTTPException(409, f"Al bono «{b.nombre}» solo le quedan {x.restantes} sesiones de «{x.nombre}»")
    if ya_usadas is not None:
        ya_usadas[x.id] = previas + cantidad
    return x


def consumir(s: Session, x: BonoVendidoServicio, cantidad: int, profesional_id: int | None,
             venta_id: int | None, por: str = "") -> BonoSesion:
    b = s.get(BonoVendido, x.bono_id)
    x.consumidas = (x.consumidas or 0) + cantidad
    if x.restantes is not None:
        x.restantes -= cantidad
    if all((y.restantes or 0) <= 0 for y in b.servicios):
        b.consumido = True
    ses = BonoSesion(bono_id=b.id, servicio_id=x.servicio_id, servicio_nombre=x.nombre, cantidad=cantidad,
                     fecha=datetime.now(ZONA), profesional_id=profesional_id, venta_id=venta_id, por=por)
    s.add(ses)
    return ses


def deshacer(s: Session, ses: BonoSesion) -> None:
    """Devuelve la sesión al bono y borra la venta de 0 € que la apuntó (si era solo de bono)."""
    if ses.deshecha:
        raise HTTPException(409, "Esa sesión ya está deshecha")
    b = s.get(BonoVendido, ses.bono_id)
    x = next((y for y in b.servicios if (ses.servicio_id and y.servicio_id == ses.servicio_id) or y.nombre == ses.servicio_nombre), None)
    if x is None:
        raise HTTPException(409, "El bono se ha vuelto a leer de Koibox y ya no se puede deshacer esta sesión aquí")
    x.consumidas = max((x.consumidas or 0) - ses.cantidad, 0)
    if x.restantes is not None:
        x.restantes += ses.cantidad
    b.consumido = False
    ses.deshecha = True
    v = s.get(Venta, ses.venta_id) if ses.venta_id else None
    if v is not None:
        otras = s.scalar(select(BonoSesion.id).where(BonoSesion.venta_id == v.id, BonoSesion.id != ses.id,
                                                     BonoSesion.deshecha.is_(False)).limit(1))
        if v.origen == ORIGEN_BONO and otras is None:
            ses.venta_id = None
            s.flush()
            s.delete(v)
