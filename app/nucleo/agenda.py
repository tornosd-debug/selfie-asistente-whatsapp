"""Agenda como en Koibox: ingresos del día, clientas en el centro, lista de espera, alarmas y notas.

Las citas se siguen creando y cambiando en Koibox; aquí solo se leen. La lista de espera, las alarmas
y las notas son de OlivIA (no se escriben en Koibox).
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, quien, sesion, solo_admin, _cita, permiso
from .modelos import AlarmaAgenda, Cita, Clienta, EsperaAgenda, NotaAgenda, Profesional

router = APIRouter(prefix="/api/v1", tags=["agenda"])

ZONA = ZoneInfo("Europe/Madrid")
REALIZADA = re.compile(r"realizad", re.I)
NO_CUENTA = re.compile(r"anulad|perdid|eliminad", re.I)


def _ahora_local() -> datetime:
    return datetime.now(ZONA)


def _importe(c: Cita) -> Decimal:
    """Lo que vale la cita: el precio de sus servicios, como hace Koibox en «Ingresos pendientes».
    El campo «precio» de la cita en la API de Koibox no es el importe (sale a 0 en muchas), así que
    solo se usa si la cita no tiene servicios."""
    if c.servicios:
        return sum((Decimal(s.precio or 0) for s in c.servicios), Decimal("0"))
    return Decimal(c.precio or 0)


# --- Ingresos del día (realizados / pendientes), solo administración --------------------------

@router.get("/agenda/ingresos")
def ingresos(desde: date, hasta: date | None = None, _: Quien = Depends(permiso("cifras")),
             s: Session = Depends(sesion)) -> dict:
    hasta = hasta or desde
    if (hasta - desde).days > 62:
        raise HTTPException(400, "Como mucho dos meses por consulta")
    # «Ingresos realizados» de Koibox = lo cobrado esos días: la suma de los tickets (la columna «Caja»),
    # no el precio de las citas realizadas. «Pendientes» = precio de los servicios de las citas aún sin hacer.
    from .caja import _ventas_por_dia  # aquí para no crear un ciclo de imports
    realizados = sum(_ventas_por_dia(s, desde, hasta).values(), Decimal("0"))
    pendientes = Decimal("0")
    for c in s.scalars(select(Cita).options(selectinload(Cita.estado), selectinload(Cita.servicios))
                       .where(Cita.fecha >= desde, Cita.fecha <= hasta, Cita.borrada_en_koibox.is_(False),
                              func.coalesce(Cita.origen, "") != "olivia")):
        nombre = c.estado.nombre if c.estado else ""
        if NO_CUENTA.search(nombre) or REALIZADA.search(nombre):
            continue
        pendientes += _importe(c)
    return {"realizados": float(realizados), "pendientes": float(pendientes)}


# --- Objetivos del día y del mes (agenda) ------------------------------------------------------

def dias_de_trabajo(s: Session, mes: str) -> list[date]:
    """Días del mes en que el centro abre: sin domingos ni días cerrados (festivos)."""
    from .horarios import dia_del_centro
    from .informe_personal import rango
    d, fin = rango(mes)
    dias = []
    while d <= fin:
        if d.weekday() != 6 and not dia_del_centro(s, d).cerrado:
            dias.append(d)
        d = d + timedelta(days=1)
    return dias


@router.get("/agenda/objetivos")
def objetivos(fecha: date, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Objetivo diario y mensual del centro (solo con permiso de cifras) y de la usuaria que está en la app.
    El diario es el del mes repartido entre los días que abre el centro; se mide sobre lo vendido (con IVA)."""
    from .informe_personal import resumen_mes, resumen_rango, ventas
    from .modelos import NominaMes, Usuaria
    from .permisos import areas_de
    mes = f"{fecha.year}-{fecha.month:02d}"
    dias = dias_de_trabajo(s, mes)
    n_dias = len(dias) or 1
    cero = Decimal(0)
    hoy_resumen = resumen_rango(s, fecha, fecha)
    mes_resumen = resumen_mes(s, mes)

    def tramo(objetivo: Decimal | None, dia: Decimal, mes_: Decimal) -> dict:
        obj = Decimal(objetivo) if objetivo else None
        return {"objetivo_mes": float(obj) if obj else None, "objetivo_dia": round(float(obj) / n_dias, 2) if obj else None,
                "vendido_dia": float(dia), "vendido_mes": float(mes_)}

    nominas = list(s.scalars(select(NominaMes).where(NominaMes.mes == mes)))
    salida: dict = {"fecha": fecha.isoformat(), "mes": mes, "dias_mes": len(dias), "centro": None, "personal": None}
    if q.rol == "admin" or "cifras" in areas_de(q.rol):
        obj = next((x.objetivo_centro for x in nominas if x.objetivo_centro), None)
        salida["centro"] = tramo(obj, sum((ventas(x) for x in hoy_resumen.values()), cero),
                                 sum((ventas(x) for x in mes_resumen.values()), cero))
    pid = None
    if q.usuaria_id:
        u = s.get(Usuaria, q.usuaria_id)
        pid = u.profesional_id if u else None
    if pid:
        prof = s.get(Profesional, pid)
        obj = next((x.objetivo_individual for x in nominas if x.profesional_id == pid and x.objetivo_individual), None)
        salida["personal"] = {"nombre": prof.nombre if prof else q.nombre,
                              **tramo(obj, ventas(hoy_resumen.get(pid)), ventas(mes_resumen.get(pid)))}
    return salida


# --- Clientas en el centro: citas de hoy en curso ------------------------------------------------

@router.get("/agenda/en-el-centro")
def en_el_centro(s: Session = Depends(sesion)) -> list[dict]:
    """Sin fichaje de llegada todavía: se toma como «en el centro» la cita de hoy que está en su hora."""
    ahora = _ahora_local()
    hoy, hora = ahora.date(), ahora.time().replace(tzinfo=None)
    filas = []
    for c in s.scalars(select(Cita).options(selectinload(Cita.profesional), selectinload(Cita.clienta),
                                            selectinload(Cita.estado), selectinload(Cita.servicios),
                                            selectinload(Cita.recursos))
                       .where(Cita.fecha == hoy, Cita.borrada_en_koibox.is_(False)).order_by(Cita.hora_inicio)):
        if not c.hora_inicio or NO_CUENTA.search(c.estado.nombre if c.estado else ""):
            continue
        fin = c.hora_fin or c.hora_inicio
        if c.hora_inicio <= hora <= fin:
            dentro = (ahora.hour * 60 + ahora.minute) - (c.hora_inicio.hour * 60 + c.hora_inicio.minute)
            filas.append({**_cita(c), "minutos_en_centro": max(dentro, 0)})
    return filas


# --- Lista de espera ----------------------------------------------------------------------------

FRANJAS = ("", "mañana", "mediodía", "tarde")


def _espera(e: EsperaAgenda) -> dict:
    return {"id": e.id, "clienta_id": e.clienta_id,
            "nombre": e.nombre or (e.clienta.nombre_completo if e.clienta else ""),
            "telefono": e.telefono or (e.clienta.movil if e.clienta else ""),
            "profesional_id": e.profesional_id, "profesional": e.profesional.nombre if e.profesional else "",
            "servicios": e.servicios, "fecha": e.fecha.isoformat() if e.fecha else None, "franja": e.franja,
            "duracion_min": e.duracion_min, "notas": e.notas, "atendida": e.atendida, "creada_por": e.creada_por,
            "creada_en": e.creada_en.isoformat() if e.creada_en else None}


class DatosEspera(BaseModel):
    clienta_id: int | None = None
    nombre: str = Field("", max_length=200)
    telefono: str = Field("", max_length=30)
    profesional_id: int | None = None
    servicios: str = Field("", max_length=300)
    fecha: date | None = None
    franja: str = Field("", max_length=20)
    duracion_min: int | None = Field(None, ge=0, le=600)
    notas: str = Field("", max_length=2000)


class CambioEspera(BaseModel):
    atendida: bool | None = None
    notas: str | None = Field(None, max_length=2000)


@router.get("/agenda/espera")
def lista_espera(todas: bool = False, s: Session = Depends(sesion)) -> list[dict]:
    q = select(EsperaAgenda).options(selectinload(EsperaAgenda.clienta), selectinload(EsperaAgenda.profesional))
    if not todas:
        q = q.where(EsperaAgenda.atendida.is_(False))
    return [_espera(e) for e in s.scalars(q.order_by(EsperaAgenda.fecha.is_(None), EsperaAgenda.fecha,
                                                     EsperaAgenda.creada_en))]


@router.post("/agenda/espera", status_code=201)
def apuntar_espera(d: DatosEspera, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    if d.franja not in FRANJAS:
        raise HTTPException(400, "Franja no válida")
    if d.clienta_id is not None and s.get(Clienta, d.clienta_id) is None:
        raise HTTPException(404, "No existe ese cliente")
    if d.profesional_id is not None and s.get(Profesional, d.profesional_id) is None:
        raise HTTPException(404, "No existe esa profesional")
    if d.clienta_id is None and not d.nombre.strip():
        raise HTTPException(400, "Falta el cliente o un nombre")
    e = EsperaAgenda(**{**d.model_dump(), "nombre": d.nombre.strip(), "telefono": d.telefono.strip()},
                     creada_por=q.nombre)
    s.add(e)
    s.commit()
    s.refresh(e)
    return _espera(e)


@router.patch("/agenda/espera/{eid}")
def cambiar_espera(eid: int, d: CambioEspera, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    e = s.get(EsperaAgenda, eid)
    if e is None:
        raise HTTPException(404, "No existe")
    if d.atendida is not None:
        e.atendida = d.atendida
    if d.notas is not None:
        e.notas = d.notas
    s.commit()
    return _espera(e)


@router.delete("/agenda/espera/{eid}", status_code=204)
def quitar_espera(eid: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> None:
    e = s.get(EsperaAgenda, eid)
    if e is None:
        raise HTTPException(404, "No existe")
    s.delete(e)
    s.commit()


# --- Alarmas ------------------------------------------------------------------------------------

REPETIR = ("no", "dia", "semana", "mes")


def toca(a: AlarmaAgenda, dia: date) -> bool:
    if dia < a.fecha:
        return False
    if a.repetir == "dia":
        return True
    if a.repetir == "semana":
        return dia.weekday() == a.fecha.weekday()
    if a.repetir == "mes":
        return dia.day == a.fecha.day
    return dia == a.fecha


def _alarma(a: AlarmaAgenda, dia: date | None = None) -> dict:
    return {"id": a.id, "titulo": a.titulo, "detalle": a.detalle, "fecha": a.fecha.isoformat(),
            "hora": a.hora.strftime("%H:%M") if a.hora else None, "repetir": a.repetir, "para": a.para,
            "confirmada": a.confirmada, "creada_por": a.creada_por, "toca": toca(a, dia) if dia else None}


class DatosAlarma(BaseModel):
    titulo: str = Field(min_length=1, max_length=200)
    detalle: str = Field("", max_length=2000)
    fecha: date
    hora: time | None = None
    repetir: str = "no"
    para: str = Field("", max_length=300)


@router.get("/agenda/alarmas")
def alarmas(dia: date | None = None, s: Session = Depends(sesion)) -> list[dict]:
    """Todas, o (con dia) las que tocan ese día y no están confirmadas."""
    filas = list(s.scalars(select(AlarmaAgenda).order_by(AlarmaAgenda.fecha, AlarmaAgenda.hora)))
    if dia is None:
        return [_alarma(a) for a in filas]
    return [_alarma(a, dia) for a in filas if toca(a, dia) and not (a.repetir == "no" and a.confirmada)]


@router.post("/agenda/alarmas", status_code=201)
def crear_alarma(d: DatosAlarma, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    if d.repetir not in REPETIR:
        raise HTTPException(400, "Repetición no válida")
    a = AlarmaAgenda(**d.model_dump(), creada_por=q.nombre)
    s.add(a)
    s.commit()
    s.refresh(a)
    return _alarma(a)


class CambioAlarma(BaseModel):
    confirmada: bool


@router.patch("/agenda/alarmas/{aid}")
def confirmar_alarma(aid: int, d: CambioAlarma, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    a = s.get(AlarmaAgenda, aid)
    if a is None:
        raise HTTPException(404, "No existe")
    a.confirmada = d.confirmada
    s.commit()
    return _alarma(a)


@router.delete("/agenda/alarmas/{aid}", status_code=204)
def borrar_alarma(aid: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> None:
    a = s.get(AlarmaAgenda, aid)
    if a is None:
        raise HTTPException(404, "No existe")
    s.delete(a)
    s.commit()


# --- Notas --------------------------------------------------------------------------------------

def _nota(n: NotaAgenda) -> dict:
    return {"id": n.id, "titulo": n.titulo, "observaciones": n.observaciones, "propietaria": n.propietaria,
            "creada_en": n.creada_en.isoformat() if n.creada_en else None}


class DatosNota(BaseModel):
    titulo: str = Field(min_length=1, max_length=200)
    observaciones: str = Field("", max_length=5000)


@router.get("/agenda/notas")
def notas(s: Session = Depends(sesion)) -> list[dict]:
    return [_nota(n) for n in s.scalars(select(NotaAgenda).order_by(NotaAgenda.creada_en.desc()))]


@router.post("/agenda/notas", status_code=201)
def crear_nota(d: DatosNota, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    n = NotaAgenda(titulo=d.titulo.strip(), observaciones=d.observaciones, propietaria=q.nombre,
                   usuaria_id=q.usuaria_id)
    s.add(n)
    s.commit()
    s.refresh(n)
    return _nota(n)


def _nota_propia(s: Session, nid: int, q: Quien) -> NotaAgenda:
    n = s.get(NotaAgenda, nid)
    if n is None:
        raise HTTPException(404, "No existe")
    if q.rol != "admin" and n.usuaria_id != q.usuaria_id:
        raise HTTPException(403, "Solo quien la escribió o administración")
    return n


@router.patch("/agenda/notas/{nid}")
def cambiar_nota(nid: int, d: DatosNota, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    n = _nota_propia(s, nid, q)
    n.titulo, n.observaciones = d.titulo.strip(), d.observaciones
    s.commit()
    return _nota(n)


@router.delete("/agenda/notas/{nid}", status_code=204)
def borrar_nota(nid: int, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> None:
    s.delete(_nota_propia(s, nid, q))
    s.commit()
