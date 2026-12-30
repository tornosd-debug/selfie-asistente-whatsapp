"""Códigos promocionales: se crean en Configuración › Control › Pagos y se canjean en la página de pago (/pagar).

El descuento afecta a las dos partes: la señal pasa a ser el % de señal del precio ya rebajado y el resto se rebaja igual
al cobrar en Caja. OlivIA guarda cuánto se rebaja del precio en cada pago (`promo_descuento_precio_cent`) para que
recepción lo aplique al cobrar; todavía no se descuenta solo en Caja. Un código no se junta con una tarjeta regalo.
Solo vale para señales y pagos «otro» (no para bonos ni tarjetas regalo). Los usos se cuentan cuando el pago se cobra.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import condiciones_pago
from .api import Quien, sesion, solo_admin
from .modelos import CodigoPromo, PagoRedsys

router = APIRouter(prefix="/api/v1/promos", tags=["promos"])
CODIGO = re.compile(r"^[A-Z0-9-]{3,20}$")


def _vale(c: CodigoPromo | None, hoy: date | None = None) -> str:
    """'' si el código se puede usar; si no, el motivo."""
    hoy = hoy or date.today()
    if c is None or not c.activo:
        return "Ese código no es válido."
    if c.caduca and c.caduca < hoy:
        return "Ese código ha caducado."
    if c.max_usos is not None and c.usos >= c.max_usos:
        return "Ese código ya se ha usado el máximo de veces."
    return ""


def calcular(c: CodigoPromo, importe_cent: int, tipo: str) -> tuple[int, int]:
    """(nueva señal/importe en céntimos, rebaja sobre el precio en céntimos)."""
    if tipo == "senal":
        pct = condiciones_pago.reglas()["porcentaje"]
        precio = Decimal(importe_cent) * 100 / pct
    else:
        pct, precio = 100, Decimal(importe_cent)
    if c.tipo == "pct":
        rebaja = precio * Decimal(c.valor) / 100
    else:
        rebaja = min(Decimal(c.valor) * 100, precio)
    rebaja = rebaja.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    nuevo = max(int((precio - rebaja) * pct / 100), 0) if tipo == "senal" else max(int(precio - rebaja), 0)
    return nuevo, int(rebaja)


def aplicar(s: Session, p: PagoRedsys, texto: str) -> tuple[bool, str]:
    """Aplica un código al pago. Devuelve (ok, mensaje para la clienta). No confirma la transacción."""
    codigo = texto.strip().upper()
    if p.tipo not in ("senal", "otro"):
        return False, "Los códigos promocionales no valen para este pago."
    if p.promo_codigo:
        return False, "Este pago ya tiene un código aplicado."
    if "tarjeta regalo" in p.concepto:
        return False, "Un código promocional no se puede juntar con una tarjeta regalo."
    c = s.scalar(select(CodigoPromo).where(CodigoPromo.codigo == codigo)) if CODIGO.match(codigo) else None
    motivo = _vale(c)
    if motivo:
        return False, motivo
    nuevo, rebaja = calcular(c, p.importe_cent, p.tipo)
    if nuevo <= 0:
        return False, "Con este código el pago quedaría a cero: escríbenos por WhatsApp."
    antes = p.importe_cent
    p.importe_cent, p.promo_codigo, p.promo_descuento_precio_cent = nuevo, c.codigo, rebaja
    p.concepto = f"{p.concepto} (código {c.codigo})"[:120]
    s.commit()
    return True, f"Código aplicado: tu pago pasa de {antes / 100:.2f} € a {nuevo / 100:.2f} €.".replace(".", ",")


def contar_uso(s: Session, p: PagoRedsys) -> None:
    """Suma un uso cuando el pago con código se cobra de verdad."""
    if p.promo_codigo:
        c = s.scalar(select(CodigoPromo).where(CodigoPromo.codigo == p.promo_codigo))
        if c is not None:
            c.usos += 1


# --- API de administración -------------------------------------------------------------------

class PromoIn(BaseModel):
    codigo: str = Field(min_length=3, max_length=20)
    tipo: str = Field(pattern="^(pct|eur)$")
    valor: float = Field(gt=0)
    caduca: date | None = None
    max_usos: int | None = Field(default=None, ge=1)
    nota: str = Field(default="", max_length=120)


def _ver(c: CodigoPromo) -> dict:
    return {"id": c.id, "codigo": c.codigo, "tipo": c.tipo, "valor": float(c.valor), "caduca": c.caduca.isoformat() if c.caduca else None,
            "max_usos": c.max_usos, "usos": c.usos, "activo": c.activo, "nota": c.nota, "motivo_no_vale": _vale(c)}


@router.get("")
def listar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    return [_ver(c) for c in s.scalars(select(CodigoPromo).order_by(CodigoPromo.id.desc()))]


@router.post("", status_code=201)
def crear(datos: PromoIn, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    codigo = datos.codigo.strip().upper()
    if not CODIGO.match(codigo):
        raise HTTPException(422, "El código solo puede llevar letras, números y guiones (3 a 20 caracteres)")
    if datos.tipo == "pct" and datos.valor > 100:
        raise HTTPException(422, "Un porcentaje no puede pasar de 100")
    if s.scalar(select(CodigoPromo).where(CodigoPromo.codigo == codigo)):
        raise HTTPException(409, "Ya existe un código con ese nombre")
    c = CodigoPromo(codigo=codigo, tipo=datos.tipo, valor=Decimal(str(datos.valor)), caduca=datos.caduca, max_usos=datos.max_usos, nota=datos.nota.strip())
    s.add(c)
    s.commit()
    return _ver(c)


class ActivoIn(BaseModel):
    activo: bool


@router.post("/{promo_id}/activo")
def activar(promo_id: int, datos: ActivoIn, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    c = s.get(CodigoPromo, promo_id)
    if c is None:
        raise HTTPException(404, "No existe ese código")
    c.activo = datos.activo
    s.commit()
    return _ver(c)
