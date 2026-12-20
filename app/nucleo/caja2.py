"""Caja 2 (reserva): apoya a la caja del día para no tener tantas monedas y billetes en ella y guarda los sobres
de retirada hasta que se llevan al banco.

- Cambio: lo que se pasa de la caja 1 a la caja 2 (o al revés) con su recuento de billetes y monedas. Cuenta en el
  arqueo del día: el efectivo real de la caja 1 suma lo traspasado a la caja 2 (está fuera pero no se ha perdido).
- Sobres: la «retirada» del arqueo de cada día se guarda aquí como un sobre pendiente hasta que se marca como
  llevado al banco. Se crean y cambian solo desde el arqueo (ya contaban como efectivo contado).
Registro interno de OlivIA: no toca Koibox ni los totales de Caja.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import Quien, permiso, quien, sesion
from .modelos import CierreCaja, MovimientoReserva, Profesional

router = APIRouter(prefix="/api/v1", tags=["caja2"])
ZONA = ZoneInfo("Europe/Madrid")
CERO = Decimal("0")
BILLETES = ("0.01", "0.02", "0.05", "0.1", "0.2", "0.5", "1", "2", "5", "10", "20", "50", "100", "200", "500")
CAMBIO = ("cambio_entra", "cambio_sale")


def _e(v) -> float:
    return float(Decimal(v or 0).quantize(Decimal("0.01")))


def suma_recuento(rec: dict) -> Decimal:
    return sum((Decimal(k) * v for k, v in (rec or {}).items()), CERO)


def traspaso_neto(s: Session, fecha: date) -> Decimal:
    """Efectivo pasado a la caja 2 ese día (entra − sale): falta en la caja 1 pero hay que contarlo en su arqueo."""
    movs = s.scalars(select(MovimientoReserva).where(MovimientoReserva.fecha == fecha, MovimientoReserva.tipo.in_(CAMBIO)))
    return sum(((m.importe if m.tipo == "cambio_entra" else -m.importe) for m in movs), CERO)


def recalcular_cierre(s: Session, fecha: date) -> None:
    """Si el día ya tiene cierre, su efectivo real vuelve a sumar billetes + monedas + retirada + traspaso."""
    c = s.scalar(select(CierreCaja).where(CierreCaja.fecha == fecha))
    if c is not None:
        c.efectivo_real = (c.retirada or CERO) + suma_recuento(c.recuento) + traspaso_neto(s, fecha)


def sincronizar_sobre(s: Session, fecha: date, retirada: Decimal, quien_: str) -> None:
    """Deja en la caja 2 el sobre de la retirada de ese cierre (lo crea, lo cambia o lo quita)."""
    sobre = s.scalar(select(MovimientoReserva).where(MovimientoReserva.cierre_fecha == fecha))
    retirada = Decimal(retirada or 0).quantize(Decimal("0.01"))
    if sobre is not None and sobre.importe != retirada and _sacado(s, sobre.id) > 0:
        raise HTTPException(409, "De ese sobre ya se sacó dinero en la caja 2 (pagos o adelantos): no se puede cambiar la retirada")
    if sobre is not None and sobre.llevado_banco is not None:
        if sobre.importe != retirada:
            raise HTTPException(409, "El sobre de ese día ya se llevó al banco: desmárcalo en Caja 2 antes de cambiar la retirada")
        return
    if retirada <= 0:
        if sobre is not None:
            s.delete(sobre)
        return
    if sobre is None:
        sobre = MovimientoReserva(fecha=fecha, tipo="sobre", cierre_fecha=fecha)
        s.add(sobre)
    sobre.importe = retirada
    sobre.descripcion = f"Sobre del cierre del {fecha.strftime('%d/%m/%Y')}"
    sobre.hecho_por = quien_[:120]


def _sacado(s: Session, sobre_id: int) -> Decimal:
    """Lo que ya se ha sacado de un sobre con extracciones de la caja 2."""
    return sum((m.importe for m in s.scalars(select(MovimientoReserva).where(
        MovimientoReserva.tipo == "extraccion", MovimientoReserva.sobre_id == sobre_id))), CERO)


def _composicion(s: Session) -> tuple[Counter, Decimal]:
    """Billetes y monedas de cambio que hay en la caja 2 y el importe total del cambio (con o sin recuento)."""
    comp: Counter = Counter()
    total = CERO
    for m in s.scalars(select(MovimientoReserva).where(
            MovimientoReserva.tipo.in_(CAMBIO + ("extraccion",)), MovimientoReserva.sobre_id.is_(None))):
        signo = 1 if m.tipo == "cambio_entra" else -1
        total += signo * (m.importe or CERO)
        for k, v in (m.recuento or {}).items():
            comp[k] += signo * v
    return comp, total


def _mov(m: MovimientoReserva, nombres: dict | None = None) -> dict:
    return {"motivo": m.motivo, "sobre_id": m.sobre_id, "profesional_id": m.profesional_id,
            "profesional": (nombres or {}).get(m.profesional_id, ""), "mes_descuento": m.mes_descuento, "descontado": bool(m.descontado), "id": m.id, "fecha": m.fecha.isoformat(), "tipo": m.tipo, "importe": _e(m.importe), "recuento": m.recuento or {},
            "descripcion": m.descripcion, "hecho_por": m.hecho_por, "cierre_fecha": m.cierre_fecha.isoformat() if m.cierre_fecha else None,
            "llevado_banco": m.llevado_banco.isoformat() if m.llevado_banco else None, "llevado_por": m.llevado_por}


@router.get("/caja2", dependencies=[Depends(permiso("caja_ver"))])
def ver_caja2(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    comp, cambio = _composicion(s)
    nombres = {p.id: p.nombre for p in s.scalars(select(Profesional))}
    sobres = list(s.scalars(select(MovimientoReserva).where(MovimientoReserva.tipo == "sobre")
                            .order_by(MovimientoReserva.fecha.desc(), MovimientoReserva.id.desc())))
    sacado = {m.id: _sacado(s, m.id) for m in sobres}
    pendientes = [m for m in sobres if m.llevado_banco is None and m.importe - sacado[m.id] > 0]
    llevados = [m for m in sobres if m.llevado_banco is not None][:20]
    en_sobres = sum((m.importe - sacado[m.id] for m in pendientes), CERO)
    desde = datetime.now(ZONA).date() - timedelta(days=90)
    movs = list(s.scalars(select(MovimientoReserva).where(MovimientoReserva.fecha >= desde)
                          .order_by(MovimientoReserva.fecha.desc(), MovimientoReserva.id.desc())))
    return {"total": _e(cambio + en_sobres), "cambio": _e(cambio), "en_sobres": _e(en_sobres),
            "composicion": {k: comp[k] for k in BILLETES if comp[k]},
            "sobres_pendientes": [{**_mov(m, nombres), "sacado": _e(sacado[m.id]), "pendiente": _e(m.importe - sacado[m.id])} for m in pendientes],
            "sobres_llevados": [{**_mov(m, nombres), "sacado": _e(sacado[m.id]), "pendiente": _e(m.importe - sacado[m.id])} for m in llevados],
            "movimientos": [_mov(m, nombres) for m in movs],
            "trabajadoras": [{"id": p.id, "nombre": p.nombre} for p in s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(Profesional.nombre))]}


class Traspaso(BaseModel):
    sentido: str = Field(pattern="^(a_caja2|a_caja1)$")
    fecha: date | None = None
    importe: Decimal | None = Field(None, gt=0, le=100000)  # solo si no se cuenta billete a billete
    recuento: dict[str, int] = Field(default_factory=dict)
    descripcion: str = Field("", max_length=300)


@router.post("/caja2/traspasos", status_code=201, dependencies=[Depends(permiso("caja"))])
def nuevo_traspaso(d: Traspaso, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    if any(k not in BILLETES or not 0 <= v <= 100000 for k, v in d.recuento.items()):
        raise HTTPException(422, "Recuento de billetes y monedas no válido")
    rec = {k: v for k, v in d.recuento.items() if v}
    importe = suma_recuento(rec) if rec else d.importe
    if not importe or importe <= 0:
        raise HTTPException(422, "Cuenta los billetes y monedas o escribe el importe")
    if rec and d.importe is not None and d.importe != importe:
        raise HTTPException(422, "El importe no coincide con los billetes y monedas contados")
    importe = Decimal(importe).quantize(Decimal("0.01"))
    fecha = d.fecha or datetime.now(ZONA).date()
    if fecha > datetime.now(ZONA).date() + timedelta(days=1):
        raise HTTPException(422, "La fecha no puede ser futura")
    if d.sentido == "a_caja1":
        comp, total = _composicion(s)
        if importe > total:
            raise HTTPException(409, f"En la caja 2 solo hay {_e(total)} € de cambio")
        falta = [k for k, v in rec.items() if v > comp[k]]
        if falta:
            raise HTTPException(409, "En la caja 2 no hay tantos billetes o monedas de " + ", ".join(k.replace(".", ",") + " €" for k in falta))
    m = MovimientoReserva(fecha=fecha, tipo="cambio_entra" if d.sentido == "a_caja2" else "cambio_sale", importe=importe,
                          recuento=rec, hecho_por=q.nombre[:120],
                          descripcion=d.descripcion.strip() or ("Cambio pasado a la caja 2" if d.sentido == "a_caja2" else "Cambio pasado a la caja 1"))
    s.add(m)
    s.flush()
    recalcular_cierre(s, fecha)
    s.commit()
    s.refresh(m)
    return _mov(m)


@router.delete("/caja2/traspasos/{mid}", status_code=204, dependencies=[Depends(permiso("caja"))])
def borrar_traspaso(mid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> None:
    m = s.get(MovimientoReserva, mid)
    if m is None or m.tipo not in CAMBIO:
        raise HTTPException(404, "No existe")
    fecha, entra = m.fecha, m.tipo == "cambio_entra"
    s.delete(m)
    s.flush()
    if entra:  # quitar una entrada no puede dejar la caja 2 en negativo
        comp, total = _composicion(s)
        if total < 0 or any(v < 0 for v in comp.values()):
            s.rollback()
            raise HTTPException(409, "No se puede borrar: después ya se pasó cambio de la caja 2 a la caja 1")
    recalcular_cierre(s, fecha)
    s.commit()


class Banco(BaseModel):
    fecha: date | None = None


@router.put("/caja2/sobres/{mid}/banco", dependencies=[Depends(permiso("caja"))])
def llevar_al_banco(mid: int, d: Banco, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    m = s.get(MovimientoReserva, mid)
    if m is None or m.tipo != "sobre":
        raise HTTPException(404, "No existe")
    m.llevado_banco = d.fecha or datetime.now(ZONA).date()
    m.llevado_por = q.nombre[:120]
    s.commit()
    return _mov(m)


class LlevarBanco(BaseModel):
    sobre_ids: list[int] = Field(min_length=1, max_length=60)
    fecha: date | None = None


@router.post("/caja2/banco", dependencies=[Depends(permiso("caja"))])
def llevar_sobres_al_banco(d: LlevarBanco, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    """Motivo «a banco»: se eligen los días (sobres) que se llevan al banco y se marcan todos juntos."""
    sobres = [s.get(MovimientoReserva, i) for i in dict.fromkeys(d.sobre_ids)]
    if any(m is None or m.tipo != "sobre" for m in sobres):
        raise HTTPException(404, "Algún sobre no existe")
    if any(m.llevado_banco is not None for m in sobres):
        raise HTTPException(409, "Algún sobre ya se llevó al banco")
    dia = d.fecha or datetime.now(ZONA).date()
    for m in sobres:
        m.llevado_banco = dia
        m.llevado_por = q.nombre[:120]
    s.commit()
    return {"sobres": len(sobres), "importe": _e(sum((m.importe for m in sobres), CERO)), "fecha": dia.isoformat()}


@router.delete("/caja2/sobres/{mid}/banco", dependencies=[Depends(permiso("caja"))])
def desmarcar_banco(mid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    m = s.get(MovimientoReserva, mid)
    if m is None or m.tipo != "sobre":
        raise HTTPException(404, "No existe")
    m.llevado_banco = None
    m.llevado_por = ""
    s.commit()
    return _mov(m)


# --- Extracciones de la caja 2: pagos varios y adelantos a trabajadoras ----------------------

class Extraccion(BaseModel):
    motivo: str = Field(pattern="^(pago|adelanto)$")
    fecha: date | None = None
    importe: Decimal | None = Field(None, gt=0, le=100000)
    recuento: dict[str, int] = Field(default_factory=dict)  # solo si sale del cambio suelto y se cuenta billete a billete
    sobre_id: int | None = None  # de qué sobre sale; vacío = del cambio suelto de la caja 2
    descripcion: str = Field("", max_length=300)
    profesional_id: int | None = None  # adelantos: a quién
    mes_descuento: str | None = Field(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")  # adelantos: nómina donde se descuenta


@router.post("/caja2/extracciones", status_code=201, dependencies=[Depends(permiso("caja"))])
def nueva_extraccion(d: Extraccion, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    if any(k not in BILLETES or not 0 <= v <= 100000 for k, v in d.recuento.items()):
        raise HTTPException(422, "Recuento de billetes y monedas no válido")
    rec = {k: v for k, v in d.recuento.items() if v}
    if d.sobre_id is not None:
        raise HTTPException(422, "Los pagos y adelantos salen del efectivo de la caja 2, no de los sobres de retirada")
    importe = suma_recuento(rec) if rec else d.importe
    if not importe or importe <= 0:
        raise HTTPException(422, "Escribe el importe")
    if rec and d.importe is not None and d.importe != importe:
        raise HTTPException(422, "El importe no coincide con los billetes y monedas contados")
    importe = Decimal(importe).quantize(Decimal("0.01"))
    hoy = datetime.now(ZONA).date()
    fecha = d.fecha or hoy
    if fecha > hoy + timedelta(days=1):
        raise HTTPException(422, "La fecha no puede ser futura")
    nombre = ""
    if d.motivo == "adelanto":
        prof = s.get(Profesional, d.profesional_id) if d.profesional_id else None
        if prof is None:
            raise HTTPException(422, "Elige la trabajadora del adelanto")
        nombre = prof.nombre
    elif d.profesional_id:
        raise HTTPException(422, "Solo los adelantos llevan trabajadora")
    if d.sobre_id is not None:
        sobre = s.get(MovimientoReserva, d.sobre_id)
        if sobre is None or sobre.tipo != "sobre":
            raise HTTPException(404, "No existe ese sobre")
        if sobre.llevado_banco is not None:
            raise HTTPException(409, "Ese sobre ya se llevó al banco")
        pendiente = sobre.importe - _sacado(s, sobre.id)
        if importe > pendiente:
            raise HTTPException(409, f"En ese sobre solo quedan {_e(pendiente)} €")
    else:
        comp, total = _composicion(s)
        if importe > total:
            raise HTTPException(409, f"En la caja 2 solo hay {_e(total)} € de cambio suelto")
        falta = [k for k, v in rec.items() if v > comp[k]]
        if falta:
            raise HTTPException(409, "En la caja 2 no hay tantos billetes o monedas de " + ", ".join(k.replace(".", ",") + " €" for k in falta))
    mes = (d.mes_descuento or fecha.strftime("%Y-%m")) if d.motivo == "adelanto" else None
    texto = d.descripcion.strip() or (f"Adelanto a {nombre}" if d.motivo == "adelanto" else "Pago desde la caja 2")
    m = MovimientoReserva(fecha=fecha, tipo="extraccion", motivo=d.motivo, importe=importe, recuento=rec, sobre_id=d.sobre_id,
                          profesional_id=d.profesional_id if d.motivo == "adelanto" else None, mes_descuento=mes,
                          descripcion=texto, hecho_por=q.nombre[:120])
    s.add(m)
    s.commit()
    s.refresh(m)
    return _mov(m, {d.profesional_id: nombre})


@router.delete("/caja2/extracciones/{mid}", status_code=204, dependencies=[Depends(permiso("caja"))])
def borrar_extraccion(mid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> None:
    m = s.get(MovimientoReserva, mid)
    if m is None or m.tipo != "extraccion":
        raise HTTPException(404, "No existe")
    if m.descontado:
        raise HTTPException(409, "Ese adelanto ya se descontó en la nómina: desmárcalo antes de quitarlo")
    if m.sobre_id is not None:
        sobre = s.get(MovimientoReserva, m.sobre_id)
        if sobre is not None and sobre.llevado_banco is not None:
            raise HTTPException(409, "Ese sobre ya se llevó al banco: desmárcalo antes de quitar la extracción")
    s.delete(m)
    s.commit()


@router.get("/caja2/adelantos", dependencies=[Depends(permiso("caja_ver"))])
def adelantos(mes: str | None = None, pendientes: bool = False, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    """Adelantos dados desde la caja 2, por trabajadora y mes de nómina donde se restan."""
    consulta = select(MovimientoReserva).where(MovimientoReserva.tipo == "extraccion", MovimientoReserva.motivo == "adelanto")
    if mes:
        consulta = consulta.where(MovimientoReserva.mes_descuento == mes)
    if pendientes:
        consulta = consulta.where(MovimientoReserva.descontado.is_(False))
    nombres = {p.id: p.nombre for p in s.scalars(select(Profesional))}
    filas = list(s.scalars(consulta.order_by(MovimientoReserva.mes_descuento.desc(), MovimientoReserva.fecha.desc())))
    por_mes: dict[str, dict] = {}
    for m in filas:
        g = por_mes.setdefault(m.mes_descuento or "", {"mes": m.mes_descuento or "", "total": CERO, "por_descontar": CERO, "adelantos": []})
        g["total"] += m.importe
        if not m.descontado:
            g["por_descontar"] += m.importe
        g["adelantos"].append(_mov(m, nombres))
    return {"meses": [{**g, "total": _e(g["total"]), "por_descontar": _e(g["por_descontar"])} for g in por_mes.values()]}


class Descontado(BaseModel):
    descontado: bool = True


@router.put("/caja2/adelantos/{mid}/descontado", dependencies=[Depends(permiso("caja"))])
def marcar_descontado(mid: int, d: Descontado, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    m = s.get(MovimientoReserva, mid)
    if m is None or m.tipo != "extraccion" or m.motivo != "adelanto":
        raise HTTPException(404, "No existe")
    m.descontado = d.descontado
    s.commit()
    return _mov(m)
