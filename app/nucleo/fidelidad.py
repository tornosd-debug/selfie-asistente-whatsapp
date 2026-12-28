"""App de clientas › puntos y amigas (Marketing › App clientes).

Los puntos ganados salen solos de lo que la clienta ha pagado (ventas con su ficha desde la fecha en que se
activó el programa, devoluciones incluidas). Los canjes y los premios por invitar a una amiga son apuntes
en `movimientos_puntos`. El premio es un descuento en euros que se aplica en caja a mano: nada se manda ni
se cobra solo.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, permiso, sesion
from .marketing import _ajustes
from .modelos import AjustesMarketing, Clienta, MovimientoPuntos, Venta

router = APIRouter(prefix="/api/v1/marketing/fidelidad", tags=["marketing"])


def _reglas(a: AjustesMarketing) -> dict:
    return {"activa": bool(a.fid_activa), "desde": a.fid_desde.isoformat() if a.fid_desde else None,
            "puntos_por_euro": a.fid_puntos_por_euro, "puntos_premio": a.fid_puntos_premio,
            "premio_euros": a.fid_premio_euros, "puntos_amiga": a.fid_puntos_amiga}


def saldo(s: Session, a: AjustesMarketing, clienta_id: int) -> dict:
    """Puntos de una clienta: ganados con sus pagos + apuntes (canjes en negativo, premios en positivo)."""
    ganados = 0
    if a.fid_activa and a.fid_desde:
        gastado = s.scalar(select(func.coalesce(func.sum(Venta.total), 0))
                           .where(Venta.clienta_id == clienta_id, func.date(Venta.fecha) >= a.fid_desde.isoformat())) or 0
        ganados = max(0, int(Decimal(str(gastado)) * a.fid_puntos_por_euro))
    apuntes = int(s.scalar(select(func.coalesce(func.sum(MovimientoPuntos.puntos), 0))
                           .where(MovimientoPuntos.clienta_id == clienta_id)) or 0)
    total = ganados + apuntes
    premio = max(1, a.fid_puntos_premio)
    return {"ganados": ganados, "apuntes": apuntes, "saldo": total, "premios_disponibles": max(0, total) // premio,
            "faltan": max(0, premio - total)}


def _mov(m: MovimientoPuntos, nombres: dict[int, str]) -> dict:
    return {"id": m.id, "clienta": nombres.get(m.clienta_id, ""), "clienta_id": m.clienta_id, "puntos": m.puntos, "motivo": m.motivo,
            "amiga": nombres.get(m.ref_clienta_id, "") if m.ref_clienta_id else "", "nota": m.nota, "usuario": m.usuario,
            "fecha": m.creado.date().isoformat()}


@router.get("", dependencies=[Depends(permiso("marketing_gestion"))])
def ver(s: Session = Depends(sesion)) -> dict:
    a = _ajustes(s)
    s.commit()
    movs = list(s.scalars(select(MovimientoPuntos).order_by(MovimientoPuntos.id.desc()).limit(30)))
    ids = {m.clienta_id for m in movs} | {m.ref_clienta_id for m in movs if m.ref_clienta_id}
    nombres = {c.id: c.etiqueta for c in s.scalars(select(Clienta).where(Clienta.id.in_(ids)))} if ids else {}
    canjes = s.scalar(select(func.count(MovimientoPuntos.id)).where(MovimientoPuntos.motivo == "canje")) or 0
    amigas = s.scalar(select(func.count(MovimientoPuntos.id)).where(MovimientoPuntos.motivo == "amiga")) or 0
    return {"reglas": _reglas(a), "premios_canjeados": canjes, "parejas_amigas": amigas // 2,
            "movimientos": [_mov(m, nombres) for m in movs]}


class Reglas(BaseModel):
    activa: bool
    puntos_por_euro: int = Field(ge=1, le=100)
    puntos_premio: int = Field(ge=1, le=100000)
    premio_euros: int = Field(ge=1, le=1000)
    puntos_amiga: int = Field(ge=0, le=100000)


@router.put("")
def guardar(r: Reglas, s: Session = Depends(sesion), _: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    a = _ajustes(s)
    if r.activa and not a.fid_desde:
        a.fid_desde = date.today()  # los puntos cuentan desde el día que se enciende, no hacia atrás
    a.fid_activa = r.activa
    a.fid_puntos_por_euro, a.fid_puntos_premio = r.puntos_por_euro, r.puntos_premio
    a.fid_premio_euros, a.fid_puntos_amiga = r.premio_euros, r.puntos_amiga
    s.commit()
    return _reglas(a)


@router.get("/clienta/{clienta_id}", dependencies=[Depends(permiso("marketing_gestion"))])
def de_clienta(clienta_id: int, s: Session = Depends(sesion)) -> dict:
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No encuentro esa clienta")
    a = _ajustes(s)
    s.commit()
    return {"clienta": c.etiqueta, "clienta_id": c.id, **saldo(s, a, c.id), "reglas": _reglas(a)}


class Canje(BaseModel):
    clienta_id: int


@router.post("/canje", status_code=201)
def canjear(d: Canje, s: Session = Depends(sesion), q: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    a = _ajustes(s)
    if not a.fid_activa:
        raise HTTPException(409, "El programa de puntos está apagado")
    c = s.get(Clienta, d.clienta_id)
    if c is None:
        raise HTTPException(404, "No encuentro esa clienta")
    if saldo(s, a, c.id)["saldo"] < a.fid_puntos_premio:
        raise HTTPException(409, "No llega a los puntos del premio")
    s.add(MovimientoPuntos(clienta_id=c.id, puntos=-a.fid_puntos_premio, motivo="canje", usuario=q.nombre,
                           nota=f"Descuento de {a.fid_premio_euros} € aplicado en caja"))
    s.commit()
    return {"clienta": c.etiqueta, "descuento_euros": a.fid_premio_euros, **saldo(s, a, c.id)}


class Amiga(BaseModel):
    invitadora_id: int
    invitada_id: int


@router.post("/amiga", status_code=201)
def amiga(d: Amiga, s: Session = Depends(sesion), q: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    """Las dos ganan los puntos de «amiga». Una clienta solo puede venir invitada una vez."""
    a = _ajustes(s)
    if not a.fid_activa:
        raise HTTPException(409, "El programa de puntos está apagado")
    if d.invitadora_id == d.invitada_id:
        raise HTTPException(400, "La amiga tiene que ser otra persona")
    quien_invita, invitada = s.get(Clienta, d.invitadora_id), s.get(Clienta, d.invitada_id)
    if quien_invita is None or invitada is None:
        raise HTTPException(404, "No encuentro a una de las dos")
    if s.scalar(select(MovimientoPuntos.id).where(MovimientoPuntos.motivo == "amiga", MovimientoPuntos.clienta_id == invitada.id,
                                                  MovimientoPuntos.nota.like("Vino invitada%"))):
        raise HTTPException(409, f"{invitada.etiqueta} ya figura como invitada")
    if a.fid_puntos_amiga:
        s.add_all([MovimientoPuntos(clienta_id=quien_invita.id, ref_clienta_id=invitada.id, puntos=a.fid_puntos_amiga, motivo="amiga",
                                    usuario=q.nombre, nota="Ha invitado a " + invitada.nombre_completo),
                   MovimientoPuntos(clienta_id=invitada.id, ref_clienta_id=quien_invita.id, puntos=a.fid_puntos_amiga, motivo="amiga",
                                    usuario=q.nombre, nota="Vino invitada por " + quien_invita.nombre_completo)])
    s.commit()
    return {"puntos": a.fid_puntos_amiga, "invitadora": quien_invita.etiqueta, "invitada": invitada.etiqueta}
