"""Configuración › Tareas: tareas diarias y producto estrella para cada empleada.

La propietaria las crea (para todas o para algunas empleadas, ciertos días de la semana y entre dos fechas) y, al abrir
la app con su cuenta, a cada empleada le salta el aviso con lo que le toca ese día. Las tareas se marcan como hechas
(por día); el producto estrella solo se enseña.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, quien, sesion, solo_admin
from .modelos import AvisoEmpleada, AvisoHecho, Profesional, Usuaria

router = APIRouter(prefix="/api/v1", tags=["avisos"])
ZONA = ZoneInfo("Europe/Madrid")


def hoy() -> date:
    return datetime.now(ZONA).date()


class DatosAviso(BaseModel):
    tipo: str = Field(pattern="^(tarea|estrella)$")
    titulo: str = Field(min_length=1, max_length=200)
    detalle: str = Field(default="", max_length=2000)
    profesionales: list[int] = Field(default_factory=list)  # vacío = todas
    dias_semana: list[int] = Field(default_factory=list)  # 0 = lunes ... 6 = domingo; vacío = todos
    desde: date | None = None
    hasta: date | None = None
    # Repetir como en Horarios: N semanas seguidas desde la semana de «desde» (1-52), o solo las semanas nº elegidas
    # (1-53; cada una, la primera que llega desde esa semana). Sin ninguna de las dos, sigue hasta «hasta» o sin fin.
    semanas: int | None = Field(default=None, ge=1, le=52)
    numeros_semana: list[int] = Field(default_factory=list)
    activo: bool = True


def _lunes(d: date) -> date:
    return d - timedelta(days=d.weekday())


def lunes_concretos(desde: date, numeros: list[int]) -> set[date]:
    """Los lunes de las semanas nº elegidas (la primera que llega desde `desde`), más la semana de `desde`."""
    base = _lunes(desde)
    sal = {base}
    for n in numeros:
        for anio in (base.isocalendar()[0], base.isocalendar()[0] + 1):
            try:
                cand = date.fromisocalendar(anio, n, 1)
            except ValueError:
                continue
            if cand >= base:
                sal.add(cand)
                break
        else:
            raise HTTPException(400, f"La semana {n} no existe (usa de 1 a 53)")
    return sal


def aplica(a: AvisoEmpleada, profesional_id: int, dia: date) -> bool:
    if not (a.activo and (not a.profesionales or profesional_id in a.profesionales)
            and (not a.dias_semana or dia.weekday() in a.dias_semana)
            and (a.desde is None or a.desde <= dia) and (a.hasta is None or dia <= a.hasta)):
        return False
    if a.desde and a.numeros_semana:
        return _lunes(dia) in lunes_concretos(a.desde, a.numeros_semana)
    if a.desde and a.semanas:
        return _lunes(a.desde) <= dia < _lunes(a.desde) + timedelta(weeks=a.semanas)
    return True


def _aviso(a: AvisoEmpleada) -> dict:
    return {"id": a.id, "tipo": a.tipo, "titulo": a.titulo, "detalle": a.detalle, "profesionales": list(a.profesionales or []),
            "dias_semana": list(a.dias_semana or []), "desde": a.desde.isoformat() if a.desde else None,
            "hasta": a.hasta.isoformat() if a.hasta else None, "semanas": a.semanas,
            "numeros_semana": list(a.numeros_semana or []), "activo": a.activo}


def _rellenar(a: AvisoEmpleada, d: DatosAviso) -> None:
    if any(not 0 <= x <= 6 for x in d.dias_semana):
        raise HTTPException(400, "Día de la semana no válido")
    if d.desde and d.hasta and d.hasta < d.desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    a.tipo, a.titulo, a.detalle = d.tipo, d.titulo.strip(), d.detalle.strip()
    a.profesionales, a.dias_semana = sorted(set(d.profesionales)), sorted(set(d.dias_semana))
    if (d.semanas or d.numeros_semana) and d.desde is None:
        raise HTTPException(400, "Para repetir por semanas pon la fecha de inicio")
    if d.numeros_semana:
        if any(not 1 <= x <= 53 for x in d.numeros_semana):
            raise HTTPException(400, "Semana no válida (usa de 1 a 53)")
        lunes_concretos(d.desde, d.numeros_semana)
    a.desde, a.hasta, a.activo = d.desde, d.hasta, d.activo
    a.semanas = None if d.numeros_semana else d.semanas
    a.numeros_semana = sorted(set(d.numeros_semana))


@router.get("/avisos-equipo", dependencies=[Depends(solo_admin)])
def listar(s: Session = Depends(sesion)) -> list[dict]:
    return [_aviso(a) for a in s.scalars(select(AvisoEmpleada).order_by(AvisoEmpleada.tipo.desc(), AvisoEmpleada.id.desc()))]


@router.post("/avisos-equipo", status_code=201, dependencies=[Depends(solo_admin)])
def crear(d: DatosAviso, s: Session = Depends(sesion)) -> dict:
    a = AvisoEmpleada()
    _rellenar(a, d)
    s.add(a)
    s.commit()
    return _aviso(a)


@router.put("/avisos-equipo/{aviso_id}", dependencies=[Depends(solo_admin)])
def cambiar(aviso_id: int, d: DatosAviso, s: Session = Depends(sesion)) -> dict:
    a = s.get(AvisoEmpleada, aviso_id)
    if a is None:
        raise HTTPException(404, "No existe")
    _rellenar(a, d)
    s.commit()
    return _aviso(a)


@router.delete("/avisos-equipo/{aviso_id}", dependencies=[Depends(solo_admin)])
def borrar(aviso_id: int, s: Session = Depends(sesion)) -> dict:
    a = s.get(AvisoEmpleada, aviso_id)
    if a is None:
        raise HTTPException(404, "No existe")
    s.delete(a)
    s.commit()
    return {"ok": True}


def _profesional_de(q: Quien, s: Session) -> int | None:
    u = s.get(Usuaria, q.usuaria_id) if q.usuaria_id else None
    return u.profesional_id if u else None


def _producto_de(s: Session, titulo: str):
    """Producto del catálogo que corresponde al título del producto estrella (el nombre más largo que encaje)."""
    from .modelos import Producto
    t = titulo.strip().lower()
    if len(t) < 3:
        return None
    mejor = None
    for p in s.scalars(select(Producto).where(Producto.activo.is_(True), Producto.uso_interno.is_(False))):
        n = p.nombre.strip().lower()
        if n and (t in n or n in t) and (mejor is None or len(n) > len(mejor.nombre)):
            mejor = p
    return mejor


def _stock(p) -> dict:
    """Estado de existencias: sin control, agotado, pocas o bien."""
    if p.existencias is None:
        return {"estado": "sin_control", "existencias": None}
    total = p.existencias + (p.unidades_sueltas or 0 if p.unidades_por_envase else 0)
    minimo = p.stock_minimo or 0
    estado = "agotado" if total <= 0 else "pocas" if (minimo and total <= minimo) or total <= 2 else "bien"
    return {"estado": estado, "existencias": total}


def _estrella(s: Session, a: AvisoEmpleada) -> dict:
    sal = {"id": a.id, "titulo": a.titulo, "detalle": a.detalle, "producto": None}
    p = _producto_de(s, a.titulo)
    if p is not None:
        sal["producto"] = {"nombre": p.nombre, "precio": float(p.precio or 0), "para_que": p.para_que,
                           "argumentos": [x.strip() for x in (p.argumentos or "").splitlines() if x.strip()][:3],
                           **_stock(p)}
    return sal


def rendimiento(s: Session, prof: int, dia: date, estrellas: list[dict]) -> dict:
    """Lo vendido por la empleada hoy y en el mes frente a su objetivo, y consejos para el día (reglas fijas, sin IA)."""
    from .agenda import NO_CUENTA, dias_de_trabajo
    from .informe_personal import resumen_mes, resumen_rango, ventas
    from .modelos import Cita, NominaMes
    mes = f"{dia.year}-{dia.month:02d}"
    dias = dias_de_trabajo(s, mes)
    n_dias = len(dias) or 1
    pasados = sum(1 for d in dias if d < dia)  # días de trabajo ya cerrados
    hoy_abre = dia in dias
    restantes = max(n_dias - pasados, 1) if hoy_abre else max(n_dias - pasados, 0)
    v_dia = float(ventas(resumen_rango(s, dia, dia).get(prof)))
    res_mes = resumen_mes(s, mes).get(prof)
    v_mes = float(ventas(res_mes))
    obj = next((x.objetivo_individual for x in s.scalars(select(NominaMes).where(
        NominaMes.mes == mes, NominaMes.profesional_id == prof)) if x.objetivo_individual), None)
    obj = float(obj) if obj else None
    citas = [c for c in s.scalars(select(Cita).options(selectinload(Cita.estado)).where(
        Cita.profesional_id == prof, Cita.fecha == dia, Cita.borrada_en_koibox.is_(False)))
        if not NO_CUENTA.search(c.estado.nombre if c.estado else "")]
    sal = {"mes": mes, "vendido_dia": round(v_dia, 2), "vendido_mes": round(v_mes, 2), "objetivo_mes": obj,
           "objetivo_dia": round(obj / n_dias, 2) if obj else None, "citas_hoy": len(citas), "dias_restantes": restantes,
           "porcentaje": None, "esperado_hoy": None, "falta": None, "por_dia": None, "consejos": []}
    consejos = sal["consejos"]
    if not obj:
        consejos.append("Tu objetivo de este mes todavía no está cargado: pídeselo a administración para ver tu avance.")
    else:
        esperado = obj * pasados / n_dias
        sal.update(porcentaje=round(v_mes / obj * 100), esperado_hoy=round(esperado, 2), falta=round(max(obj - v_mes, 0), 2),
                   por_dia=round(max(obj - v_mes, 0) / restantes, 2) if restantes else None)
        if v_mes >= obj:
            consejos.append("¡Objetivo del mes conseguido! Cada venta de aquí en adelante suma extra: sigue proponiendo cosas a tus clientas.")
        elif pasados and v_mes >= esperado:
            consejos.append(f"Vas por delante del ritmo ({sal['porcentaje']} % del objetivo). Mantén lo que haces: repite el cierre de cada cita con una propuesta.")
        elif pasados:
            consejos.append(f"Vas {round(esperado - v_mes)} € por detrás del ritmo del mes. Para llegar necesitas unos {sal['por_dia']:.0f} € al día: "
                            "antes de cobrar, ofrece a cada clienta un producto de casa o un bono.")
        else:
            consejos.append(f"Empieza el mes con un objetivo de unos {sal['objetivo_dia']:.0f} € al día.")
        if sal["objetivo_dia"] and citas and v_dia < sal["objetivo_dia"]:
            consejos.append(f"Hoy llevas {v_dia:.0f} € de {sal['objetivo_dia']:.0f} € y te quedan citas: aprovecha cada una.")
    if res_mes:
        tot = v_mes or 1
        prod = float(sum((v[1] for v in res_mes["productos"].values()), Decimal(0)))
        bonos = float(sum((v[1] for v in res_mes["bonos"].values()), Decimal(0)))
        if v_mes > 100 and prod / tot < 0.05:
            consejos.append("Casi no has vendido producto este mes: es la forma más fácil de subir. Pregunta qué usa en casa y recomienda uno.")
        if v_mes > 100 and bonos / tot < 0.05:
            consejos.append("Aún no has vendido bonos este mes: a las clientas que repiten tratamiento ofréceles el bono.")
    if not citas and hoy_abre:
        consejos.append("No tienes citas hoy: llama a clientas que llevan tiempo sin venir o ayuda con producto y reposición.")
    for e in estrellas:
        p = e.get("producto")
        if not p:
            continue
        if p["estado"] == "agotado":
            consejos.append(f"«{p['nombre']}» está agotado: no lo ofrezcas hoy; apunta el interés de la clienta para avisarla cuando llegue.")
        elif p["estado"] == "pocas":
            consejos.append(f"Quedan pocas unidades de «{p['nombre']}» ({p['existencias']}): ofrécelo con prioridad a quien más lo necesite.")
        elif p["argumentos"]:
            consejos.append(f"Con «{p['nombre']}»: {p['argumentos'][0]}")
    return sal


@router.get("/mis-avisos")
def mis_avisos(q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Lo que le toca hoy a la empleada que ha entrado: tareas, producto estrella (con su stock) y su avance de ventas."""
    dia, prof = hoy(), _profesional_de(q, s)
    vacio = {"fecha": dia.isoformat(), "tareas": [], "estrella": [], "rendimiento": None}
    if prof is None:
        return vacio
    hechas = set(s.scalars(select(AvisoHecho.aviso_id).where(AvisoHecho.profesional_id == prof, AvisoHecho.fecha == dia)))
    propios = [a for a in s.scalars(select(AvisoEmpleada).order_by(AvisoEmpleada.id)) if aplica(a, prof, dia)]
    estrellas = [_estrella(s, a) for a in propios if a.tipo == "estrella"]
    return {"fecha": dia.isoformat(),
            "tareas": [{"id": a.id, "titulo": a.titulo, "detalle": a.detalle, "hecha": a.id in hechas} for a in propios if a.tipo == "tarea"],
            "estrella": estrellas, "rendimiento": rendimiento(s, prof, dia, estrellas)}


class DatosHecha(BaseModel):
    hecha: bool = True


@router.post("/mis-avisos/{aviso_id}/hecha")
def marcar(aviso_id: int, d: DatosHecha, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    dia, prof = hoy(), _profesional_de(q, s)
    a = s.get(AvisoEmpleada, aviso_id)
    if prof is None or a is None or a.tipo != "tarea" or not aplica(a, prof, dia):
        raise HTTPException(404, "Esa tarea no es tuya hoy")
    fila = s.scalar(select(AvisoHecho).where(AvisoHecho.aviso_id == a.id, AvisoHecho.profesional_id == prof, AvisoHecho.fecha == dia))
    if d.hecha and fila is None:
        s.add(AvisoHecho(aviso_id=a.id, profesional_id=prof, fecha=dia))
    elif not d.hecha and fila is not None:
        s.delete(fila)
    s.commit()
    return {"ok": True, "hecha": d.hecha}


@router.get("/avisos-equipo/hechas", dependencies=[Depends(solo_admin)])
def hechas_hoy(s: Session = Depends(sesion)) -> list[dict]:
    """Quién ha marcado qué tarea hoy, para que la propietaria lo vea en Configuración › Tareas."""
    dia = hoy()
    nombres = {p.id: p.nombre for p in s.scalars(select(Profesional))}
    return [{"aviso_id": h.aviso_id, "profesional": nombres.get(h.profesional_id, "")}
            for h in s.scalars(select(AvisoHecho).where(AvisoHecho.fecha == dia))]


@router.get("/avisos-equipo/semana", dependencies=[Depends(solo_admin)])
def semana(fecha: date | None = None, s: Session = Depends(sesion)) -> dict:
    """Cuadrícula de la semana: por cada empleada activa y cada día, qué tareas y producto estrella le tocan y si las hizo."""
    lunes = _lunes(fecha or hoy())
    dias = [lunes + timedelta(days=i) for i in range(7)]
    avisos = list(s.scalars(select(AvisoEmpleada).order_by(AvisoEmpleada.tipo, AvisoEmpleada.id)))
    hechas = {(h.aviso_id, h.profesional_id, h.fecha) for h in s.scalars(
        select(AvisoHecho).where(AvisoHecho.fecha >= dias[0], AvisoHecho.fecha <= dias[-1]))}
    profs = list(s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(
        Profesional.orden.is_(None), Profesional.orden, Profesional.nombre)))
    return {"lunes": lunes.isoformat(), "dias": [d.isoformat() for d in dias], "personas": [
        {"id": p.id, "nombre": p.nombre, "dias": [
            [{"id": a.id, "tipo": a.tipo, "titulo": a.titulo, "hecha": (a.id, p.id, d) in hechas}
             for a in avisos if aplica(a, p.id, d)] for d in dias]} for p in profs]}
