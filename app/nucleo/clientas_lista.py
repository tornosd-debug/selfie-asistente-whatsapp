"""Clientes como en Koibox: listado con filtros, y las cifras y pestañas de la ficha.

No sale el DNI (se consulta aparte, con registro) ni la información clínica (no se enseña). Los filtros
de servicios y productos miran el servicio o el concepto de la línea, nunca su importe: en las ventas que
vienen del JSON de Koibox el importe de cada línea es un reparto estimado.
"""
from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import exists, extract, func, or_, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, _cita, _consulta_citas, sesion, solo_admin, permiso
from .modelos import (DIAS_CLIENTA_NUEVA, BonoVendido, Cita, Clienta, EstadoCita, FirmaConsentimiento, LineaVenta, Venta,
                      cita_servicios)
from .nuevas import es_de_olivia
from .sync import normalizar_movil

router = APIRouter(prefix="/api/v1", tags=["clientas"])
ZONA = ZoneInfo("Europe/Madrid")
POR_PAGINA = 50
# Regla de david (18-dic-2026): no activo = sin fecha de última visita, o última visita de 2023 o antes con menos
# de 100 € gastados en total. También lo es quien Koibox tiene dado de baja (is_active = falso).
ULTIMO_ANIO_VIEJO = 2023
GASTO_MINIMO = 100


def _inicio(d: date) -> datetime:
    return datetime.combine(d, time.min, ZONA)


def _gastado():
    return (select(Venta.clienta_id.label("cid"), func.sum(Venta.total).label("total"),
                   func.count(Venta.id).label("tickets"), func.sum(Venta.deuda).label("deuda"),
                   func.min(Venta.fecha).label("primera"),
                   func.max(Venta.fecha).label("ultima"))
            .where(Venta.clienta_id.is_not(None), es_de_olivia(Venta.origen)).group_by(Venta.clienta_id).subquery())


def _si_no(valor: str | None) -> bool | None:
    return {"si": True, "no": False}.get((valor or "").lower())


def _consulta(q: str | None, nombre: str | None, apellido1: str | None, apellido2: str | None,
              telefono: str | None, email: str | None, importe_min: float | None, importe_max: float | None,
              activa: str | None, servicio_id: int | None, producto: str | None, bonos_activos: str | None,
              perdida: str | None, nueva: str | None, desde: date | None, hasta: date | None,
              mes_cumple: int | None, dia_cumple: int | None, con_email: str | None, rgpd: str | None,
              consentimientos: str | None):
    g = _gastado()
    ingresos = func.coalesce(g.c.total, Clienta.importe_ventas, 0)
    consulta = select(Clienta, ingresos.label("ingresos"), g.c.tickets, g.c.ultima, g.c.primera, g.c.deuda) \
        .outerjoin(g, g.c.cid == Clienta.id)
    condiciones = [Clienta.unida_a_id.is_(None)]  # las fichas unidas a otra no salen

    def texto(campo, valor):
        if valor and valor.strip():
            condiciones.append(campo.ilike(f"%{valor.strip()}%"))

    if q and q.strip():
        patron = f"%{q.strip()}%"
        partes = [Clienta.nombre.ilike(patron), Clienta.apellido1.ilike(patron), Clienta.apellido2.ilike(patron),
                  Clienta.email.ilike(patron), Clienta.movil.ilike(patron), Clienta.fijo.ilike(patron),
                  Clienta.codigo == q.strip()]
        numero = normalizar_movil(q)
        if len(numero) >= 6:
            partes.append(Clienta.movil_normalizado.contains(numero[-9:]))
        # Nombre y apellidos juntos («Marta García»)
        palabras = q.split()
        if len(palabras) > 1:
            partes.append(func.lower(Clienta.nombre + " " + Clienta.apellido1 + " " + Clienta.apellido2)
                          .contains(" ".join(palabras).lower()))
        condiciones.append(or_(*partes))
    texto(Clienta.nombre, nombre)
    texto(Clienta.apellido1, apellido1)
    texto(Clienta.apellido2, apellido2)
    texto(Clienta.email, email)
    if telefono and telefono.strip():
        digitos = "".join(ch for ch in telefono if ch.isdigit())
        condiciones.append(or_(Clienta.movil.contains(digitos), Clienta.fijo.contains(digitos),
                               Clienta.movil_normalizado.contains(digitos)))
    if importe_min is not None:
        condiciones.append(ingresos >= importe_min)
    if importe_max is not None:
        condiciones.append(ingresos <= importe_max)
    if _si_no(activa) is not None:
        ultima_texto = func.coalesce(func.nullif(Clienta.fecha_ultima_cita, ""), "")
        sin_fecha = g.c.ultima.is_(None) & (ultima_texto == "")
        vieja = func.coalesce(g.c.ultima < _inicio(date(ULTIMO_ANIO_VIEJO + 1, 1, 1)), False) | \
                (g.c.ultima.is_(None) & (ultima_texto != "") & (ultima_texto < f"{ULTIMO_ANIO_VIEJO + 1}-01-01"))
        inactiva = Clienta.activa.is_(False) | sin_fecha | (vieja & (ingresos < GASTO_MINIMO))
        condiciones.append(~inactiva if _si_no(activa) else inactiva)
    if servicio_id:
        en_cita = exists().where(Cita.clienta_id == Clienta.id, cita_servicios.c.cita_id == Cita.id,
                                 cita_servicios.c.servicio_id == servicio_id)
        en_venta = exists().where(Venta.clienta_id == Clienta.id, LineaVenta.venta_id == Venta.id,
                                  LineaVenta.servicio_id == servicio_id)
        condiciones.append(or_(en_cita, en_venta))
    if producto and producto.strip():
        condiciones.append(exists().where(Venta.clienta_id == Clienta.id, LineaVenta.venta_id == Venta.id,
                                          LineaVenta.servicio_id.is_(None),
                                          LineaVenta.concepto.ilike(f"%{producto.strip()}%")))
    if _si_no(bonos_activos) is not None:
        vivo = exists().where(BonoVendido.clienta_id == Clienta.id, BonoVendido.consumido.is_(False),
                              or_(BonoVendido.caducidad.is_(None), BonoVendido.caducidad >= date.today()))
        condiciones.append(vivo if _si_no(bonos_activos) else ~vivo)
    if _si_no(perdida) is not None:
        # Como en Cifras: venía (2 tickets o más) y lleva 6 meses sin volver
        limite = _inicio(date.today() - timedelta(days=183))
        es_perdida = (func.coalesce(g.c.tickets, 0) >= 2) & (g.c.ultima < limite)
        condiciones.append(es_perdida if _si_no(perdida) else ~es_perdida)
    if _si_no(nueva) is not None:
        # Primera venta dentro de las fechas (si no se dan, los últimos 90 días)
        ini = _inicio(desde or date.today() - timedelta(days=90))
        fin = _inicio((hasta or date.today()) + timedelta(days=1))
        es_nueva = (g.c.primera >= ini) & (g.c.primera < fin)
        condiciones.append(es_nueva if _si_no(nueva) else or_(g.c.primera.is_(None), ~es_nueva))
    elif desde or hasta:
        # Con alguna cita entre esas fechas
        c = [Cita.clienta_id == Clienta.id, Cita.borrada_en_koibox.is_(False)]
        if desde:
            c.append(Cita.fecha >= desde)
        if hasta:
            c.append(Cita.fecha <= hasta)
        condiciones.append(exists().where(*c))
    if mes_cumple:
        condiciones.append(extract("month", Clienta.fecha_nacimiento) == mes_cumple)
    if dia_cumple:
        condiciones.append(extract("day", Clienta.fecha_nacimiento) == dia_cumple)
    if _si_no(con_email) is not None:
        condiciones.append(Clienta.email != "" if _si_no(con_email) else Clienta.email == "")
    if _si_no(rgpd) is not None:
        condiciones.append(Clienta.acepta_rgpd.is_(_si_no(rgpd)))
    if _si_no(consentimientos) is not None:
        firmado = exists().where(FirmaConsentimiento.clienta_id == Clienta.id)
        condiciones.append(firmado if _si_no(consentimientos) else ~firmado)
    return consulta.where(*condiciones), condiciones, g


def _fila(c: Clienta, ingresos, tickets, ultima, primera=None, deuda=None) -> dict:
    # Nueva: alta de hace menos de 3 meses; si Koibox no dio la fecha de alta, su primera compra
    if c.alta is not None:
        nueva = c.es_nueva
    else:
        nueva = primera is not None and (date.today() - primera.astimezone(ZONA).date()).days < DIAS_CLIENTA_NUEVA
    visita = ultima.astimezone(ZONA).date().isoformat() if ultima else (c.fecha_ultima_cita or None)
    activa = bool(c.activa) and bool(visita) and not (visita[:4] <= str(ULTIMO_ANIO_VIEJO)
                                                       and float(ingresos or 0) < GASTO_MINIMO)
    return {"id": c.id, "nombre": c.nombre, "apellido1": c.apellido1, "apellido2": c.apellido2,
            "nombre_completo": c.nombre_completo, "movil": c.movil, "fijo": c.fijo, "email": c.email,
            "codigo": c.codigo or "", "etiqueta": c.etiqueta,
            "ingresos": round(float(ingresos or 0), 2), "tickets": int(tickets or 0),
            "ultima_visita": visita,
            "deuda": round(float(deuda or 0), 2), "activa": activa, "acepta_rgpd": c.acepta_rgpd, "nueva": nueva,
            "alta": c.alta.isoformat() if c.alta else None,
            "fecha_nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else None}


def _filtros(q: str | None = None, nombre: str | None = None, apellido1: str | None = None,
             apellido2: str | None = None, telefono: str | None = None, email: str | None = None,
             importe_min: float | None = None, importe_max: float | None = None, activa: str | None = "si",
             servicio_id: int | None = None, producto: str | None = None, bonos_activos: str | None = None,
             perdida: str | None = None, nueva: str | None = None, desde: date | None = None,
             hasta: date | None = None, mes_cumple: int | None = Query(None, ge=1, le=12),
             dia_cumple: int | None = Query(None, ge=1, le=31), con_email: str | None = None,
             rgpd: str | None = None, consentimientos: str | None = None) -> dict:
    return dict(locals())


def _orden(orden: str, sentido: str, g) -> list:
    """Como las cabeceras de Koibox: cada columna ordena de la A a la Z (o de menor a mayor) y al revés."""
    columnas = {"nombre": [Clienta.nombre, Clienta.apellido1], "apellido1": [Clienta.apellido1, Clienta.nombre],
                "apellido2": [Clienta.apellido2, Clienta.nombre], "movil": [Clienta.movil],
                "email": [Clienta.email], "codigo": [func.length(Clienta.codigo), Clienta.codigo],
                "ingresos": [func.coalesce(g.c.total, Clienta.importe_ventas, 0)], "ultima_visita": [g.c.ultima],
                "recientes": [Clienta.id]}
    if orden not in columnas:
        orden, sentido = "recientes", "desc"
    if orden == "recientes" and sentido not in ("asc", "desc"):
        sentido = "desc"
    return [x.desc() if sentido == "desc" else x.asc() for x in columnas[orden]] + [Clienta.id]


@router.get("/clientas-lista")
def lista(pagina: int = Query(1, ge=1), orden: str = "recientes", sentido: str = "asc", f: dict = Depends(_filtros),
          s: Session = Depends(sesion)) -> dict:
    consulta, condiciones, g = _consulta(**f)
    total = s.scalar(select(func.count()).select_from(Clienta).outerjoin(g, g.c.cid == Clienta.id)
                     .where(*condiciones))
    filas = s.execute(consulta.order_by(*_orden(orden, sentido, g))
                      .offset((pagina - 1) * POR_PAGINA).limit(POR_PAGINA)).all()
    return {"total": total, "pagina": pagina, "por_pagina": POR_PAGINA,
            "clientas": [_fila(*f) for f in filas]}


@router.get("/clientas-lista/exportar")
def exportar(orden: str = "nombre", sentido: str = "asc", f: dict = Depends(_filtros),
             _: Quien = Depends(permiso("clientas_exportar")), s: Session = Depends(sesion)) -> StreamingResponse:
    """CSV (para Excel) del listado filtrado. Solo administración. Sin DNI ni datos de salud."""
    consulta, _c, g = _consulta(**f)
    salida = io.StringIO()
    salida.write("\ufeff")
    w = csv.writer(salida, delimiter=";")
    w.writerow(["Nombre", "Primer apellido", "Segundo apellido", "Móvil", "Código", "Email", "Ingresos", "Tickets",
                "Última visita", "Nacimiento", "Acepta RGPD"])
    for fila in s.execute(consulta.order_by(*_orden(orden, sentido, g)).limit(20000)).all():
        d = _fila(*fila)
        w.writerow([d["nombre"], d["apellido1"], d["apellido2"], d["movil"], d["codigo"], d["email"],
                    str(d["ingresos"]).replace(".", ","), d["tickets"], d["ultima_visita"] or "",
                    d["fecha_nacimiento"] or "", "Sí" if d["acepta_rgpd"] else "No"])
    return StreamingResponse(iter([salida.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="clientas.csv"'})


# --- Ficha: cifras de cabecera y pestañas ---------------------------------------------------

def _clienta_o_404(s: Session, cid: int) -> Clienta:
    c = s.get(Clienta, cid)
    if c is None:
        raise HTTPException(404, "No existe")
    return c


@router.get("/clientas/{clienta_id}/resumen")
def resumen(clienta_id: int, s: Session = Depends(sesion)) -> dict:
    """Ventas, deuda, frecuencia entre citas y citas por estado (la cabecera de la ficha de Koibox)."""
    c = _clienta_o_404(s, clienta_id)
    total, deuda, tickets = s.execute(select(func.coalesce(func.sum(Venta.total), 0), func.coalesce(func.sum(Venta.deuda), 0),
                                             func.count(Venta.id))
                                      .where(Venta.clienta_id == c.id, es_de_olivia(Venta.origen))).one()
    filas = s.execute(select(Cita.fecha, EstadoCita.nombre).outerjoin(EstadoCita, EstadoCita.id == Cita.estado_id)
                      .where(Cita.clienta_id == c.id, Cita.borrada_en_koibox.is_(False)).order_by(Cita.fecha)).all()
    por_estado = Counter((e or "Sin estado") for _, e in filas)
    hechas = sorted({f for f, e in filas if e and "realizad" in e.lower()})
    frecuencia = round((hechas[-1] - hechas[0]).days / (len(hechas) - 1)) if len(hechas) > 1 else 0
    return {"ventas": round(float(total or 0), 2) if tickets else float(c.importe_ventas or 0), "tickets": tickets,
            "deuda": round(float(deuda or 0), 2), "frecuencia_dias": frecuencia, "citas": len(filas),
            "citas_por_estado": [{"estado": k, "n": v} for k, v in por_estado.most_common()],
            "primera_cita": hechas[0].isoformat() if hechas else None,
            "ultima_cita": hechas[-1].isoformat() if hechas else None}


@router.get("/clientas/{clienta_id}/citas")
def citas_de(clienta_id: int, desde: date | None = None, hasta: date | None = None, pagina: int = Query(1, ge=1),
             s: Session = Depends(sesion)) -> dict:
    c = _clienta_o_404(s, clienta_id)
    cond = [Cita.clienta_id == c.id, Cita.borrada_en_koibox.is_(False)]
    if desde:
        cond.append(Cita.fecha >= desde)
    if hasta:
        cond.append(Cita.fecha <= hasta)
    total = s.scalar(select(func.count(Cita.id)).where(*cond))
    filas = s.scalars(_consulta_citas().where(*cond).order_by(Cita.fecha.desc(), Cita.hora_inicio.desc())
                      .offset((pagina - 1) * 20).limit(20))
    return {"total": total, "pagina": pagina, "por_pagina": 20, "citas": [_cita(x) for x in filas]}


@router.get("/clientas/{clienta_id}/ventas")
def ventas_de(clienta_id: int, pagina: int = Query(1, ge=1), s: Session = Depends(sesion)) -> dict:
    c = _clienta_o_404(s, clienta_id)
    total = s.scalar(select(func.count(Venta.id)).where(Venta.clienta_id == c.id))
    filas = s.scalars(select(Venta).options(selectinload(Venta.lineas).selectinload(LineaVenta.realizada_por),
                                            selectinload(Venta.cobrada_por))
                      .where(Venta.clienta_id == c.id).order_by(Venta.fecha.desc()).offset((pagina - 1) * 20).limit(20))
    return {"total": total, "pagina": pagina, "por_pagina": 20, "ventas": [
        {"id": v.id, "ticket": v.ticket, "fecha": v.fecha.isoformat(), "total": float(v.total), "deuda": float(v.deuda),
         "forma_pago": v.forma_pago, "cobrada_por": v.cobrada_por.nombre if v.cobrada_por else "",
         "importes_estimados": v.origen in ("koibox_json", "koibox_api"), "de_olivia": v.origen == "olivia",
         "lineas": [{"concepto": l.concepto, "cantidad": float(l.cantidad or 1), "total": float(l.total),
                     "profesional": l.realizada_por.nombre if l.realizada_por else ""} for l in v.lineas]}
        for v in filas]}
