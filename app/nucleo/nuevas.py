"""Nueva cita y Nueva venta hechas en OlivIA (como las ventanas de Koibox), SIN escribir nada en Koibox.

Decisión de david (18-dic-2026): montarlo todo en OlivIA y que Koibox no cambie. Por eso:
- Las citas se guardan con origen «olivia» y sin koibox_id: la copia de Koibox nunca las toca. Koibox no las ve,
  así que al guardar se avisa si chocan con otra cita (de Koibox o de OlivIA) de la misma empleada o cabina.
- Las ventas son un REGISTRO INTERNO («No es ticket»): el ticket legal sigue saliendo de Koibox hasta que OlivIA cobre
  con Verifactu (fase 4). No cuentan en Cifras ni en los ingresos, para no sumar dos veces lo que también se cobra
  en Koibox.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from .api import Quien, _cita, _consulta_citas, quien, sesion, permiso
from . import puente_koibox
from .uva import aplicar_uva
from .modelos import (Cita, Clienta, EstadoCita, LineaVenta, Producto, Profesional, Recurso, Servicio, Venta,
                      cita_recursos)

router = APIRouter(prefix="/api/v1", tags=["nuevas"])
ZONA = ZoneInfo("Europe/Madrid")
ORIGEN = "olivia"
IVA_GENERAL = Decimal("21")


def es_de_olivia(origen_columna):
    """Para dejar fuera de las sumas lo creado en OlivIA (ya se cobra en Koibox)."""
    return func.coalesce(origen_columna, "") != ORIGEN


# --- Citas ---------------------------------------------------------------------------------

class CitaNueva(BaseModel):
    clienta_id: int | None = None
    profesional_id: int | None = None
    servicio_ids: list[int] = Field(default_factory=list)
    recurso_ids: list[int] = Field(default_factory=list)
    fecha: date
    hora_inicio: time
    hora_fin: time | None = None
    titulo: str = Field("", max_length=300)
    observaciones: str = Field("", max_length=4000)
    estado_id: int | None = None
    bloqueo: bool = False  # «Bloquear franja»: sin clienta ni servicios
    profesional_pedida: bool = False  # la clienta pidió expresamente a esta empleada: no se mueve
    forzar: bool = False   # guardar aunque choque con otra cita
    # Solo bloqueos: repetirlo cada día / semana / dos semanas / mes hasta `hasta` (por defecto 3 meses o 1 año)
    repetir: str = Field("nunca", pattern="^(nunca|dia|semana|2semanas|mes)$")
    hasta: date | None = None


class CitaCambio(BaseModel):
    clienta_id: int | None = None
    profesional_id: int | None = None
    servicio_ids: list[int] | None = None
    recurso_ids: list[int] | None = None
    fecha: date | None = None
    hora_inicio: time | None = None
    hora_fin: time | None = None
    titulo: str | None = Field(None, max_length=300)
    observaciones: str | None = Field(None, max_length=4000)
    estado_id: int | None = None
    profesional_pedida: bool | None = None
    forzar: bool = False


MAX_REPETICIONES = 400


def fechas_de_serie(inicio: date, repetir: str, hasta: date | None) -> list[date]:
    """Las fechas de un bloqueo repetido, la primera incluida. Sin `hasta`: 3 meses si es diario, 1 año si no."""
    if repetir == "nunca":
        return [inicio]
    limite = hasta or (inicio + timedelta(days=92 if repetir == "dia" else 366))
    if limite < inicio:
        raise HTTPException(400, "«Hasta» tiene que ser después de la fecha")
    if limite > inicio + timedelta(days=366 * 2):
        raise HTTPException(400, "Como mucho se repite dos años")
    fechas, i = [], 0
    while True:
        if repetir == "mes":
            mes0 = inicio.month - 1 + i
            anio, mes = inicio.year + mes0 // 12, mes0 % 12 + 1
            try:
                f = date(anio, mes, inicio.day)
            except ValueError:  # 31 en un mes de 30: ese mes se salta
                i += 1
                if i > 30:
                    break
                continue
        else:
            f = inicio + timedelta(days=i * {"dia": 1, "semana": 7, "2semanas": 14}[repetir])
        if f > limite:
            break
        fechas.append(f)
        i += 1
        if len(fechas) > MAX_REPETICIONES:
            raise HTTPException(400, f"Demasiadas repeticiones (máximo {MAX_REPETICIONES}): pon un «Hasta» más cercano")
    return fechas


def _sumar(h: time, minutos: int) -> time:
    return (datetime.combine(date(2000, 1, 1), h) + timedelta(minutes=minutos)).time()


def _min(h: time) -> int:
    return h.hour * 60 + h.minute


def tramos_de_trabajo(inicio: int, fin: int, esperas: list | None) -> list[tuple[int, int]]:
    """El rato [inicio, fin) menos los tramos de espera: lo que ocupa de verdad a la profesional."""
    trabajo, cursor = [], inicio
    for a, b in sorted((max(a, inicio), min(b, fin)) for a, b in (esperas or []) if b > inicio and a < fin):
        if a > cursor:
            trabajo.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < fin:
        trabajo.append((cursor, fin))
    return trabajo


def _se_pisan(xs: list[tuple[int, int]], ys: list[tuple[int, int]]) -> bool:
    return any(a1 < b2 and a2 < b1 for a1, b1 in xs for a2, b2 in ys)


def esperas_de(servicios: list[Servicio], inicio: time) -> list[list[int]] | None:
    """Tramos de espera (minutos del día) de los servicios con fases, uno detrás de otro."""
    cursor, esperas = _min(inicio), []
    for sv in servicios:
        if not sv.fases:
            cursor += sv.duracion_min or 0
            continue
        for f in sv.fases:
            if f.tipo == "espera":
                esperas.append([cursor, cursor + f.duracion_min])
            cursor += f.duracion_min
    return esperas or None


def choques(s: Session, fecha: date, inicio: time, fin: time, profesional_id: int | None,
            recurso_ids: list[int], sin_id: int | None = None, esperas: list | None = None) -> list[dict]:
    """Citas vivas que se pisan con ese hueco. La empleada solo cuenta en sus tramos de trabajo (en una espera
    queda libre, la suya y la de la otra cita); la cabina cuenta todo el rato."""
    quien_ = []
    if profesional_id:
        quien_.append(Cita.profesional_id == profesional_id)
    if recurso_ids:
        quien_.append(Cita.id.in_(select(cita_recursos.c.cita_id).where(cita_recursos.c.recurso_id.in_(recurso_ids))))
    if not quien_:
        return []
    q = (_consulta_citas().outerjoin(EstadoCita, EstadoCita.id == Cita.estado_id)
         .where(Cita.fecha == fecha, Cita.borrada_en_koibox.is_(False), Cita.hora_inicio < fin,
                func.coalesce(Cita.hora_fin, Cita.hora_inicio) > inicio, or_(*quien_),
                or_(EstadoCita.nombre.is_(None), ~func.lower(EstadoCita.nombre).contains("anulad")))
         .order_by(Cita.hora_inicio))
    if sin_id:
        q = q.where(Cita.id != sin_id)
    mios = tramos_de_trabajo(_min(inicio), _min(fin), esperas)
    pisadas = []
    for c in s.scalars(q):
        misma_cabina = bool(set(recurso_ids) & {r.id for r in c.recursos})
        if not misma_cabina:
            suyos = tramos_de_trabajo(_min(c.hora_inicio), _min(c.hora_fin or c.hora_inicio), c.esperas)
            if not _se_pisan(mios, suyos):
                continue
        pisadas.append(_cita(c))
    return pisadas


def aptas_para(servicios: list[Servicio]) -> set[int] | None:
    """Ids de las profesionales que hacen TODOS los servicios. None = sin restricción (ningún servicio
    lista a nadie: así un servicio sin configurar no deja la agenda vacía)."""
    aptas: set[int] | None = None
    for sv in servicios:
        ids = {p.id for p in sv.profesionales}
        if ids:
            aptas = ids if aptas is None else aptas & ids
    return aptas


def comprobar_habilidad(s: Session, profesional_id: int | None, servicios: list[Servicio]) -> None:
    aptas = aptas_para(servicios)
    if profesional_id and aptas is not None and profesional_id not in aptas:
        p = s.get(Profesional, profesional_id)
        raise HTTPException(400, f"{p.nombre if p else 'Esa empleada'} no hace "
                                 f"{' + '.join(x.nombre for x in servicios)}. Elige otra empleada o cambia los "
                                 "servicios que hace en Catálogo.")


def _rellenar(s: Session, cita: Cita, d: dict) -> None:
    if "clienta_id" in d:
        if d["clienta_id"] and s.get(Clienta, d["clienta_id"]) is None:
            raise HTTPException(400, "Ese cliente no existe")
        cita.clienta_id = d["clienta_id"]
    if "profesional_id" in d:
        if d["profesional_id"] and s.get(Profesional, d["profesional_id"]) is None:
            raise HTTPException(400, "Esa empleada no existe")
        cita.profesional_id = d["profesional_id"]
    if d.get("profesional_pedida") is not None:
        cita.profesional_pedida = bool(d["profesional_pedida"])
    if d.get("servicio_ids") is not None:
        servicios = list(s.scalars(select(Servicio).where(Servicio.id.in_(d["servicio_ids"]))))
        if len(servicios) != len(set(d["servicio_ids"])):
            raise HTTPException(400, "Algún servicio no existe")
        orden = {sid: i for i, sid in enumerate(d["servicio_ids"])}
        cita.servicios = sorted(servicios, key=lambda x: orden[x.id])
        cita.precio = sum((x.precio or Decimal(0) for x in servicios), Decimal(0)) if servicios else None
    if cita.servicios:
        comprobar_habilidad(s, cita.profesional_id, list(cita.servicios))
    if d.get("recurso_ids") is not None:
        cita.recursos = list(s.scalars(select(Recurso).where(Recurso.id.in_(d["recurso_ids"]))))
    for campo in ("fecha", "hora_inicio", "titulo", "observaciones"):
        if d.get(campo) is not None:
            setattr(cita, campo, d[campo])
    if "estado_id" in d and d["estado_id"] is not None:
        if s.get(EstadoCita, d["estado_id"]) is None:
            raise HTTPException(400, "Ese estado no existe")
        cita.estado_id = d["estado_id"]
    if d.get("hora_fin") is not None:
        cita.hora_fin = d["hora_fin"]
    elif cita.hora_fin is None or d.get("servicio_ids") is not None or d.get("hora_inicio") is not None:
        minutos = sum(x.duracion_min or 0 for x in cita.servicios) or 30
        cita.hora_fin = _sumar(cita.hora_inicio, minutos)
    if cita.hora_fin <= cita.hora_inicio:
        raise HTTPException(400, "La hora de fin tiene que ser después de la de inicio")
    # Las esperas solo valen si la hora de fin es la que suman los servicios (si no, se ocupa todo el rato)
    previstos = sum(x.duracion_min or 0 for x in cita.servicios) if cita.servicios else 0
    cita.esperas = (esperas_de(list(cita.servicios), cita.hora_inicio)
                    if previstos and _min(cita.hora_fin) - _min(cita.hora_inicio) == previstos else None)


def _guardar_si_no_choca(s: Session, cita: Cita, forzar: bool) -> dict:
    s.flush()
    pisadas = choques(s, cita.fecha, cita.hora_inicio, cita.hora_fin, cita.profesional_id,
                      [r.id for r in cita.recursos], sin_id=cita.id, esperas=cita.esperas)
    if pisadas and not forzar:
        s.rollback()
        raise HTTPException(409, {"mensaje": "Ese hueco ya está ocupado", "choques": pisadas})
    s.commit()
    s.refresh(cita)
    return {"cita": _cita(cita), "choques": pisadas}


@router.get("/estados-cita")
def estados(s: Session = Depends(sesion)) -> list[dict]:
    return [{"id": e.id, "nombre": e.nombre} for e in s.scalars(select(EstadoCita).order_by(EstadoCita.id))
            if e.nombre.lower() != "eliminada"]


@router.get("/citas-olivia/choques")
def ver_choques(fecha: date, hora_inicio: time, hora_fin: time, profesional_id: int | None = None,
                recurso_ids: list[int] = Query(default=[]), sin_id: int | None = None,
                servicio_ids: list[int] = Query(default=[]), s: Session = Depends(sesion)) -> list[dict]:
    """Con `servicio_ids`, los tramos de espera de sus fases dejan libre a la empleada."""
    esperas = None
    if servicio_ids:
        por_id = {x.id: x for x in s.scalars(select(Servicio).where(Servicio.id.in_(servicio_ids)))}
        lista = [por_id[i] for i in servicio_ids if i in por_id]
        if _min(hora_fin) - _min(hora_inicio) == sum(x.duracion_min or 0 for x in lista):
            esperas = esperas_de(lista, hora_inicio)
    return choques(s, fecha, hora_inicio, hora_fin, profesional_id, recurso_ids, sin_id, esperas)


@router.post("/citas-olivia", status_code=201)
def nueva_cita(datos: CitaNueva, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    d = datos.model_dump()
    if datos.bloqueo:
        d.update(clienta_id=None, servicio_ids=[], titulo=datos.titulo or "Bloqueo")
    elif not datos.clienta_id and not datos.titulo.strip():
        raise HTTPException(400, "Elige un cliente o escribe un título")
    if not datos.bloqueo and not datos.servicio_ids and not datos.titulo.strip():
        raise HTTPException(400, "Elige al menos un servicio")
    if not datos.profesional_id and not datos.recurso_ids:
        raise HTTPException(400, "Elige la empleada o la cabina")
    if not datos.estado_id:
        pendiente = s.scalar(select(EstadoCita).where(func.lower(EstadoCita.nombre) == "pendiente"))
        d["estado_id"] = pendiente.id if pendiente else None
    cita = Cita(origen=ORIGEN, notas=f"Creada en OlivIA por {q.nombre}", bloqueo=datos.bloqueo)
    fechas = fechas_de_serie(datos.fecha, datos.repetir, datos.hasta) if datos.bloqueo else [datos.fecha]
    if len(fechas) > 1:
        cita.serie = uuid.uuid4().hex
    with s.no_autoflush:
        _rellenar(s, cita, d)
    s.add(cita)
    r = _guardar_si_no_choca(s, cita, datos.forzar)
    if not datos.bloqueo:
        puente_koibox.lanzar_cita(sessionmaker(bind=s.get_bind(), expire_on_commit=False), cita.id)
    # Repeticiones: se crean sin mirar choques (un bloqueo de comida se pone encima de lo que haya)
    for f in fechas[1:]:
        s.add(Cita(origen=ORIGEN, notas=cita.notas, bloqueo=True, serie=cita.serie, fecha=f,
                   hora_inicio=cita.hora_inicio, hora_fin=cita.hora_fin, profesional_id=cita.profesional_id,
                   titulo=cita.titulo, observaciones=cita.observaciones, estado_id=cita.estado_id,
                   recursos=list(cita.recursos)))
    if len(fechas) > 1:
        s.commit()
    r["repeticiones"] = len(fechas)
    return r


def _de_olivia(s: Session, cita_id: int) -> Cita:
    c = s.get(Cita, cita_id)
    if c is None:
        raise HTTPException(404, "No existe")
    if c.origen != ORIGEN or c.koibox_id is not None:
        raise HTTPException(409, "Esta cita es de Koibox: se cambia en Koibox")
    return c


@router.patch("/citas-olivia/{cita_id}")
def cambiar_cita(cita_id: int, datos: CitaCambio, s: Session = Depends(sesion)) -> dict:
    cita = _de_olivia(s, cita_id)
    with s.no_autoflush:
        _rellenar(s, cita, datos.model_dump(exclude_unset=True, exclude={"forzar"}))
    return _guardar_si_no_choca(s, cita, datos.forzar)


@router.delete("/citas-olivia/{cita_id}", status_code=204)
def borrar_cita(cita_id: int, serie: bool = False, s: Session = Depends(sesion)) -> Response:
    """Con `serie`, también las repeticiones de ese bloqueo desde esta fecha en adelante."""
    c = _de_olivia(s, cita_id)
    if serie and c.serie:
        for x in s.scalars(select(Cita).where(Cita.serie == c.serie, Cita.fecha >= c.fecha, Cita.id != c.id,
                                              Cita.koibox_id.is_(None))):
            s.delete(x)
    s.delete(c)
    s.commit()
    return Response(status_code=204)


# --- Ventas (registro interno, no es ticket) -------------------------------------------------

class BonoServicioNuevo(BaseModel):
    servicio_id: int
    sesiones: int = Field(..., ge=1, le=200)


class TarjetaRegaloNueva(BaseModel):
    de: str = Field("", max_length=200)
    para: str = Field("", max_length=200)
    movil_para: str = Field("", max_length=30)
    mensaje: str = Field("", max_length=500)
    servicio: str = Field("", max_length=200)
    caduca: date | None = None


class LineaNueva(BaseModel):
    servicio_id: int | None = None
    producto_id: int | None = None
    concepto: str = Field("", max_length=300)
    cantidad: Decimal = Field(Decimal(1), gt=0, le=1000)
    precio: Decimal = Field(..., ge=0, le=100000)  # precio unidad con IVA
    descuento_pct: Decimal = Field(Decimal(0), ge=0, le=100)
    profesional_id: int | None = None  # quien hizo el servicio (producción)
    tipo: str = Field("", max_length=30)  # servicio | producto | bono | pack | tarjeta_regalo | libre (vacío = según el id)
    # Solo para tipo «bono»: qué sesiones incluye (se crea el bono de la clienta al cobrar)
    bono_servicios: list["BonoServicioNuevo"] = Field(default_factory=list, max_length=30)
    bono_caducidad: date | None = None
    tarjeta: TarjetaRegaloNueva | None = None  # solo para tipo «tarjeta_regalo»
    # Gasta sesiones de este servicio de un bono vigente de la clienta (la línea sale a 0 €, como la estrella de Koibox)
    bono_servicio_id: int | None = None


class VentaNueva(BaseModel):
    clienta_id: int | None = None
    fecha: date | None = None
    vendedora_id: int | None = None  # quien vende / cobra
    lineas: list[LineaNueva] = Field(..., min_length=1, max_length=100)
    descuento: Decimal = Field(Decimal(0), ge=0)
    tipo_descuento: str = Field("porcentaje", pattern="^(porcentaje|importe)$")
    forma_pago: str = Field("Efectivo", max_length=40)
    observaciones: str = Field("", max_length=2000)
    cita_id: int | None = None


def _centimos(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def crear_venta(s: Session, datos: VentaNueva, origen: str = ORIGEN) -> Venta:
    """Calcula y guarda la venta (sin confirmar la transacción). Con origen «olivia» es un registro interno; los
    tickets propios la crean con otro origen para que cuenten en Caja y Cifras (ver tickets.py)."""
    if datos.clienta_id and s.get(Clienta, datos.clienta_id) is None:
        raise HTTPException(400, "Ese cliente no existe")
    from .bienvenida import aplicar_en_venta, gastar
    bienvenida = aplicar_en_venta(s, datos.clienta_id, datos.lineas)  # 10 % de quien se dio de alta por la web
    lineas, bruto = [], Decimal(0)
    usadas_bono: dict[int, int] = {}
    for l in datos.lineas:
        iva, categoria, concepto = IVA_GENERAL, "", l.concepto.strip()
        x_bono = None
        if l.servicio_id:
            sv = s.get(Servicio, l.servicio_id)
            if sv is None:
                raise HTTPException(400, "Algún servicio no existe")
            concepto, categoria = concepto or sv.nombre, sv.categoria.nombre if sv.categoria else ""
        elif l.producto_id:
            pr = s.get(Producto, l.producto_id)
            if pr is None:
                raise HTTPException(400, "Algún producto no existe")
            concepto, categoria, iva = concepto or pr.nombre, pr.categoria, pr.iva if pr.iva is not None else IVA_GENERAL
        if not concepto:
            raise HTTPException(400, "Cada línea necesita un concepto")
        total = _centimos(l.precio * l.cantidad * (1 - l.descuento_pct / 100))
        if l.bono_servicio_id:
            from .bonos_sesiones import validar_uso
            if l.cantidad != l.cantidad.to_integral_value():
                raise HTTPException(400, "Las sesiones de un bono se gastan de una en una (cantidad entera)")
            x_bono = validar_uso(s, l.bono_servicio_id, datos.clienta_id, int(l.cantidad), usadas_bono)
            total = Decimal(0)
        bruto += total
        lineas.append((l, concepto, categoria, iva, total, x_bono))
    if datos.tipo_descuento == "porcentaje":
        if datos.descuento > 100:
            raise HTTPException(400, "El descuento no puede pasar del 100 %")
        factor = 1 - datos.descuento / 100
    else:
        if datos.descuento > bruto:
            raise HTTPException(400, "El descuento no puede ser mayor que el total")
        factor = (bruto - datos.descuento) / bruto if bruto else Decimal(1)
    fecha = datetime.combine(datos.fecha, datetime.now(ZONA).time(), ZONA) if datos.fecha else datetime.now(ZONA)
    venta = Venta(ticket=f"OLIVIA-tmp-{datetime.now().timestamp()}", fecha=fecha, clienta_id=datos.clienta_id,
                  nombre_clienta=s.get(Clienta, datos.clienta_id).nombre_completo if datos.clienta_id else "",
                  cobrada_por_id=datos.vendedora_id, forma_pago=datos.forma_pago, origen=origen)
    subtotal_venta = impuestos_venta = total_venta = Decimal(0)
    usos = []
    for l, concepto, categoria, iva, total, x_bono in lineas:
        total = _centimos(total * factor)
        base = _centimos(total / (1 + iva / 100))
        linea = LineaVenta(concepto=concepto, categoria=categoria, servicio_id=l.servicio_id,
                                       realizada_por_id=l.profesional_id or datos.vendedora_id, cantidad=l.cantidad,
                                       tipo="sesion_bono" if x_bono else (l.tipo or ("servicio" if l.servicio_id else "producto" if l.producto_id else "")),
                                       subtotal=base, impuesto_pct=iva, cuota=total - base,
                                       descuento=Decimal(0) if x_bono else _centimos(l.precio * l.cantidad) - total, total=total)
        venta.lineas.append(linea)
        if x_bono:
            usos.append((x_bono, int(l.cantidad), l.profesional_id or datos.vendedora_id))
        subtotal_venta += base
        impuestos_venta += total - base
        total_venta += total
    venta.subtotal, venta.impuestos, venta.total = subtotal_venta, impuestos_venta, total_venta
    aplicar_uva(s, venta)  # UVA no se apunta a ninguna empleada, ni a quien la cobra
    venta.descuento = _centimos(bruto - total_venta)
    solo_bono = bool(usos) and len(usos) == len(lineas)
    if solo_bono and origen == ORIGEN:
        from .bonos_sesiones import ORIGEN_BONO
        venta.origen, venta.forma_pago = ORIGEN_BONO, "Bono"  # solo sesiones de bono: como una sesión suelta
    if bienvenida:
        gastar(s, datos.clienta_id)
        venta.observaciones = (venta.observaciones + " " if venta.observaciones else "") + f"Descuento de bienvenida {bienvenida} % (alta por la web)."
    s.add(venta)
    s.flush()
    venta.ticket = f"{'BONO' if solo_bono and origen == ORIGEN else 'OLIVIA'}-{venta.id:06d}"
    if usos:
        from .bonos_sesiones import consumir
        for x_bono, cantidad, prof in usos:
            consumir(s, x_bono, cantidad, prof, venta.id)
    if datos.cita_id:
        cita = s.get(Cita, datos.cita_id)
        if cita and cita.origen == ORIGEN:
            realizada = s.scalar(select(EstadoCita).where(func.lower(EstadoCita.nombre) == "realizada"))
            if realizada:
                cita.estado_id = realizada.id
    return venta


@router.post("/ventas-olivia", status_code=201, dependencies=[Depends(permiso("cobrar"))])
def nueva_venta(datos: VentaNueva, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    venta = crear_venta(s, datos)
    s.commit()
    return {"id": venta.id, "ticket": venta.ticket, "total": float(venta.total), "base": float(venta.subtotal),
            "impuestos": float(venta.impuestos), "descuento": float(venta.descuento), "forma_pago": venta.forma_pago,
            "no_es_ticket": True, "creada_por": q.nombre}


@router.get("/ventas-olivia", dependencies=[Depends(permiso("cobrar"))])
def ventas_olivia(desde: date | None = None, s: Session = Depends(sesion)) -> list[dict]:
    q = select(Venta).where(Venta.origen == ORIGEN).order_by(Venta.fecha.desc()).limit(200)
    if desde:
        q = q.where(Venta.fecha >= datetime.combine(desde, time.min, ZONA))
    return [{"id": v.id, "ticket": v.ticket, "fecha": v.fecha.isoformat(), "clienta": v.nombre_clienta,
             "total": float(v.total), "forma_pago": v.forma_pago} for v in s.scalars(q)]


@router.delete("/ventas-olivia/{venta_id}", status_code=204, dependencies=[Depends(permiso("devolver"))])
def borrar_venta(venta_id: int, s: Session = Depends(sesion)) -> Response:
    v = s.get(Venta, venta_id)
    if v is None or v.origen != ORIGEN:
        raise HTTPException(404, "No existe una venta de OlivIA con ese número")
    s.delete(v)
    s.commit()
    return Response(status_code=204)
