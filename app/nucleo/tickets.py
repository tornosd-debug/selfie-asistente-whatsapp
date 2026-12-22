"""Caja propia de OlivIA: cobrar y emitir tickets (facturas simplificadas) sin depender de Koibox.

Qué emite: SOLO facturas simplificadas (tipo F2, lo que el salón llama «ticket») y sus rectificativas simplificadas
(R5, las devoluciones). Nunca facturas completas: si alguna vez una clienta empresaria o profesional pide factura
con sus datos, eso no lo cubre este módulo (ver docs/tickets-y-verifactu.md).

Cumplimiento (RD 1619/2012 art. 4 y 7; RD 1007/2023; Orden HAC/1177/2024):
- Numeración correlativa por serie, sin huecos (el número se reserva en la misma transacción que el ticket).
- Registro de facturación inalterable (ORM + disparador en la base de datos) y encadenado con huella SHA-256 con
  los campos y el orden de la Orden HAC/1177/2024.
- Registro de eventos también encadenado.
- Rectificativa por diferencias, con referencia a la factura rectificada y el motivo.
No cubre aún (hace falta asesoría/certificado): firma electrónica de registros, envío a la AEAT (VERI*FACTU),
formato XML oficial y declaración responsable del productor del programa.

INTERRUPTOR: `ajustes_tickets.activo`. Apagado, nada de esto emite. Debe encenderse el día del corte con Koibox y no
antes, para no tener dos numeraciones legales a la vez.
"""
from __future__ import annotations

import hashlib
import html
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, quien, sesion, solo_admin, permiso
from .caja import FORMAS, ORIGEN_TICKET
from .uva import aplicar_uva
from .modelos import (MovimientoStock, Producto, AjustesTickets, BonoVendido, BonoVendidoServicio, Clienta, ContadorTicket, EventoSif,
                      LineaVenta, MovimientoCaja, MovimientoTarjetaRegalo, Servicio, TarjetaRegalo, TicketPropio,
                      Venta)
from .nuevas import LineaNueva, TarjetaRegaloNueva, VentaNueva, crear_venta

router = APIRouter(prefix="/api/v1", tags=["tickets"])
ZONA = ZoneInfo("Europe/Madrid")
ORIGEN_BONO = "olivia-bono"      # sesión de un bono ya vendido: sin ticket ni cobro
CHAIN = "_cadena"
CHAIN_EVENTOS = "_eventos"
CERO = Decimal("0")
LIMITE_SIMPLIFICADA = Decimal("3000")  # art. 4.1.d RD 1619/2012 (peluquerías e institutos de belleza); 400 € como regla general
FORMA_REGALO = "Tarjeta regalo"
URL_QR = "https://www2.agenciatributaria.gob.es/wlpl/TIKE-CONT/ValidarQR"


def _logo_ticket() -> str:
    """Logo en blanco y negro (1 bit, para impresora térmica de 80 mm) como imagen incrustada, o vacío si falta."""
    import base64
    from pathlib import Path
    ruta = Path(__file__).parent / "activos" / "logo-ticket.png"
    return base64.b64encode(ruta.read_bytes()).decode() if ruta.exists() else ""


LOGO_TICKET = _logo_ticket()


def _c(x) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# --- Huellas ---------------------------------------------------------------------------------

def huella_registro(nif: str, numero_serie: str, fecha: date, tipo: str, cuota_total: Decimal, importe_total: Decimal,
                    anterior: str, fecha_hora: str) -> str:
    """Huella de un registro de alta (Orden HAC/1177/2024): SHA-256 en mayúsculas de los campos, en este orden,
    como `nombre=valor` unidos con «&». `anterior` vacío en el primer registro."""
    cadena = (f"IDEmisorFactura={nif}&NumSerieFactura={numero_serie}&FechaExpedicionFactura={fecha.strftime('%d-%m-%Y')}"
              f"&TipoFactura={tipo}&CuotaTotal={_c(cuota_total)}&ImporteTotal={_c(importe_total)}&Huella={anterior}"
              f"&FechaHoraHusoGenRegistro={fecha_hora}")
    return hashlib.sha256(cadena.encode("utf-8")).hexdigest().upper()


def huella_evento(tipo: str, detalle: str, usuaria: str, anterior: str, fecha_hora: str) -> str:
    cadena = f"Tipo={tipo}&Detalle={detalle}&Usuaria={usuaria}&Huella={anterior}&FechaHoraHusoGenRegistro={fecha_hora}"
    return hashlib.sha256(cadena.encode("utf-8")).hexdigest().upper()


def _ahora_huso() -> tuple[datetime, str]:
    ahora = datetime.now(ZONA).replace(microsecond=0)
    return ahora, ahora.isoformat()


# --- Ajustes, contadores y eventos --------------------------------------------------------------

def ajustes(s: Session) -> AjustesTickets:
    a = s.get(AjustesTickets, 1)
    if a is None:
        a = AjustesTickets(id=1)
        s.add(a)
        s.flush()
    return a


def _vacios() -> AjustesTickets:
    return AjustesTickets(id=1, activo=False, nif="", razon_social="", nombre_comercial="Selfie Beauty", domicilio="", serie_ticket="T",
                          serie_rectificativa="R", pie="", con_qr=False)


def activo(s: Session) -> bool:
    a = s.get(AjustesTickets, 1)
    return bool(a and a.activo)


def _siguiente(s: Session, serie: str) -> int:
    """Reserva el siguiente número de la serie. Bloquea la fila hasta el final de la transacción: dos cobros a la
    vez no pueden sacar el mismo número ni dejar huecos."""
    fila = s.scalar(select(ContadorTicket).where(ContadorTicket.serie == serie).with_for_update())
    if fila is None:
        fila = ContadorTicket(serie=serie, ultimo=0)
        s.add(fila)
        s.flush()
        fila = s.scalar(select(ContadorTicket).where(ContadorTicket.serie == serie).with_for_update())
    fila.ultimo += 1
    s.flush()
    return fila.ultimo


def _bloquear(s: Session, clave: str) -> None:
    fila = s.scalar(select(ContadorTicket).where(ContadorTicket.serie == clave).with_for_update())
    if fila is None:
        s.add(ContadorTicket(serie=clave, ultimo=0))
        s.flush()
        s.scalar(select(ContadorTicket).where(ContadorTicket.serie == clave).with_for_update())


def registrar_evento(s: Session, tipo: str, detalle: str, usuaria: str) -> EventoSif:
    _bloquear(s, CHAIN_EVENTOS)
    ultimo = s.scalar(select(EventoSif).order_by(EventoSif.id.desc()).limit(1))
    _, fh = _ahora_huso()
    anterior = ultimo.huella if ultimo else ""
    e = EventoSif(fecha_hora=fh, tipo=tipo, detalle=detalle[:2000], usuaria=usuaria[:120], huella_anterior=anterior,
                  huella=huella_evento(tipo, detalle[:2000], usuaria[:120], anterior, fh))
    s.add(e)
    s.flush()
    return e


def evento_si_activo(s: Session, tipo: str, detalle: str, usuaria: str) -> None:
    """Para enganchar desde otros módulos (p. ej. el cierre de caja) sin emitir nada si el sistema está apagado."""
    if activo(s):
        registrar_evento(s, tipo, detalle, usuaria)


# --- Emisión ------------------------------------------------------------------------------------

class Pago(BaseModel):
    forma: str = Field(..., max_length=40)
    importe: Decimal = Field(..., gt=0, le=100000)
    codigo: str = Field("", max_length=30)  # solo tarjeta regalo


def _forma_valida(forma: str) -> str:
    if forma.strip().lower() == FORMA_REGALO.lower():
        return FORMA_REGALO
    for f in FORMAS:
        if f.lower() == forma.strip().lower():
            return f
    raise HTTPException(400, f"Forma de pago no válida: {forma}")


def _mover_tarjeta(s: Session, p: Pago, signo: int, q: Quien, nota: str) -> None:
    from .marketing import _estado_tarjeta
    t = s.scalar(select(TarjetaRegalo).where(TarjetaRegalo.codigo == p.codigo.strip().upper()).with_for_update())
    if t is None:
        raise HTTPException(400, "No existe esa tarjeta regalo")
    if signo < 0:
        estado = _estado_tarjeta(t)
        if estado != "activa":
            raise HTTPException(409, f"La tarjeta regalo está {estado}")
        if p.importe > t.saldo:
            raise HTTPException(409, f"A la tarjeta regalo solo le quedan {t.saldo} €")
    t.saldo += signo * p.importe
    t.movimientos.append(MovimientoTarjetaRegalo(tipo="canje" if signo < 0 else "alta", importe=p.importe,
                                                 nota=nota[:300], por=q.nombre))


def _mover_stock(s: Session, producto_id: int, unidades: Decimal, signo: int, q: Quien, nota: str) -> None:
    """Descuenta (venta) o devuelve (devolución) existencias. Sin existencias apuntadas no se lleva stock de ese
    producto. Una venta con el sistema a cero no lo deja en negativo: se queda en 0 y la nota lo dice."""
    p = s.get(Producto, producto_id)
    n = int(unidades)
    if p is None or p.existencias is None or n <= 0:
        return
    nuevas = p.existencias + signo * n
    if nuevas < 0:
        nota += " (había menos en el sistema: revisar recuento)"
        nuevas = 0
    p.existencias = nuevas
    p.gestion_local = True
    s.add(MovimientoStock(producto_id=p.id, tipo="entrada" if signo > 0 else "salida", cantidad=n, existencias_despues=nuevas,
                          nota=nota[:300], usuaria=q.nombre))


def _desglose(lineas: list[LineaVenta]) -> tuple[list[dict], Decimal]:
    por_iva: dict[Decimal, dict] = {}
    for l in lineas:
        d = por_iva.setdefault(Decimal(l.impuesto_pct or 0), {"iva": Decimal(l.impuesto_pct or 0), "base": CERO, "cuota": CERO})
        d["base"] += l.subtotal or CERO
        d["cuota"] += l.cuota or CERO
    filas = [{"iva": float(d["iva"]), "base": float(_c(d["base"])), "cuota": float(_c(d["cuota"]))}
             for d in sorted(por_iva.values(), key=lambda x: x["iva"])]
    return filas, sum((d["cuota"] for d in por_iva.values()), CERO)


def _emisor(a: AjustesTickets) -> dict:
    return {"nif": a.nif, "razon_social": a.razon_social, "domicilio": a.domicilio, "nombre_comercial": a.nombre_comercial or ""}


def _exigir_listo(a: AjustesTickets) -> None:
    if not a.activo:
        raise HTTPException(409, "Los tickets propios están apagados (siguen en Koibox hasta el día del corte)")
    if not (a.nif.strip() and a.razon_social.strip() and a.domicilio.strip()):
        raise HTTPException(409, "Faltan los datos del emisor (NIF, razón social y domicilio)")


def emitir(s: Session, venta: Venta, tipo: str, pagos: list[dict], q: Quien, rectifica: TicketPropio | None = None,
           motivo: str = "", lineas_snapshot: list[dict] | None = None) -> TicketPropio:
    a = ajustes(s)
    _exigir_listo(a)
    serie = a.serie_rectificativa if tipo == "R5" else a.serie_ticket
    _bloquear(s, CHAIN)
    numero = _siguiente(s, serie)
    numero_serie = f"{serie}-{numero:06d}"
    ahora, fh = _ahora_huso()
    desglose, cuota_total = _desglose(venta.lineas)
    anterior_t = s.scalar(select(TicketPropio).order_by(TicketPropio.id.desc()).limit(1))
    anterior = anterior_t.huella if anterior_t else ""
    importe = _c(venta.total)
    if lineas_snapshot is None:
        lineas_snapshot = [{"linea_id": l.id, "concepto": l.concepto, "tipo": l.tipo, "cantidad": float(l.cantidad),
                            "total": float(_c(l.total)), "iva": float(l.impuesto_pct or 0)} for l in venta.lineas]
    t = TicketPropio(serie=serie, numero=numero, numero_serie=numero_serie, tipo=tipo, fecha=ahora.date(), fecha_hora=fh,
                     venta_id=venta.id, rectifica_id=rectifica.id if rectifica else None, motivo=motivo[:300],
                     importe_total=importe, cuota_total=_c(cuota_total), desglose=desglose, lineas=lineas_snapshot,
                     pagos=pagos, emisor=_emisor(a), emitido_por=q.nombre[:120], huella_anterior=anterior,
                     huella=huella_registro(a.nif.strip(), numero_serie, ahora.date(), tipo, cuota_total, importe,
                                            anterior, fh))
    s.add(t)
    venta.ticket = numero_serie
    venta.fecha = ahora
    s.flush()
    return t


def _ticket_json(t: TicketPropio, completo: bool = True) -> dict:
    d = {"id": t.id, "numero_serie": t.numero_serie, "tipo": t.tipo, "fecha": t.fecha.isoformat(), "fecha_hora": t.fecha_hora,
         "total": float(t.importe_total), "cuota": float(t.cuota_total), "motivo": t.motivo, "venta_id": t.venta_id,
         "rectifica_id": t.rectifica_id, "emitido_por": t.emitido_por,
         "es_rectificativa": t.tipo == "R5", "huella": t.huella}
    if completo:
        d.update(desglose=t.desglose, lineas=t.lineas, pagos=t.pagos, emisor=t.emisor, huella_anterior=t.huella_anterior)
    return d


class CobroNuevo(VentaNueva):
    pagos: list[Pago] = Field(default_factory=list, max_length=8)
    forma_pago: str = Field("", max_length=40)  # el cobro de un solo pago por el total: atajo de «pagos»


def _preparar_pagos(s: Session, total: Decimal, datos: CobroNuevo, q: Quien) -> tuple[list[dict], Decimal]:
    pagos = datos.pagos
    if not pagos and datos.forma_pago:
        pagos = [Pago(forma=datos.forma_pago, importe=total)] if total > 0 else []
    lista, pagado = [], CERO
    for p in pagos:
        forma = _forma_valida(p.forma)
        lista.append({"forma": forma, "importe": float(_c(p.importe)), "codigo": p.codigo.strip().upper() if forma == FORMA_REGALO else ""})
        pagado += _c(p.importe)
    if pagado > total:
        raise HTTPException(400, f"Los pagos ({pagado} €) pasan del total ({total} €)")
    deuda = total - pagado
    if deuda > 0 and not datos.clienta_id:
        raise HTTPException(400, "Para dejar algo a deber hay que elegir el cliente")
    return lista, deuda


@router.post("/tickets/cobrar", status_code=201, dependencies=[Depends(permiso("cobrar"))])
def cobrar(datos: CobroNuevo, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    a = ajustes(s)
    _exigir_listo(a)
    datos = datos.model_copy(update={"fecha": None})  # un ticket lleva siempre la fecha de hoy
    if any(l.tipo in ("bono", "pack") for l in datos.lineas) and not datos.clienta_id:
        raise HTTPException(400, "Para vender un bono hay que elegir el cliente")
    venta = crear_venta(s, datos, origen=ORIGEN_TICKET)
    if venta.total <= 0:
        raise HTTPException(400, "El ticket no puede ser de 0 €")
    if venta.total > LIMITE_SIMPLIFICADA:
        raise HTTPException(409, f"Un ticket (factura simplificada) no puede pasar de {LIMITE_SIMPLIFICADA} €: "
                                 "divide la venta o consulta con la asesoría")
    pagos, deuda = _preparar_pagos(s, venta.total, datos, q)
    venta.deuda = deuda
    venta.forma_pago = pagos[0]["forma"] if len(pagos) == 1 else ("Mixto" if pagos else "A deber")
    for l_nueva, l in zip(datos.lineas, venta.lineas):
        if l_nueva.tipo == "tarjeta_regalo":
            from .marketing import _codigo
            tarjeta = l_nueva.tarjeta or TarjetaRegaloNueva()
            caduca = tarjeta.caduca or (datetime.now(ZONA).date() + timedelta(days=365))
            tr = TarjetaRegalo(codigo=_codigo(s), importe=l.total, saldo=l.total, servicio=tarjeta.servicio.strip(), de=tarjeta.de.strip(),
                               para=tarjeta.para.strip(), movil_para=tarjeta.movil_para.strip(), mensaje=tarjeta.mensaje.strip(),
                               caduca=caduca, creada_por=q.nombre)
            tr.movimientos.append(MovimientoTarjetaRegalo(tipo="alta", importe=l.total, por=q.nombre))
            s.add(tr)
            s.flush()
            l._tarjeta_id = tr.id  # type: ignore[attr-defined]
            l._tarjeta_codigo = tr.codigo  # type: ignore[attr-defined]
        if l_nueva.tipo in ("bono", "pack"):
            s.flush()
            sesiones = l_nueva.bono_servicios or []
            if not sesiones:
                raise HTTPException(400, "Un bono necesita indicar qué sesiones incluye")
            bono = BonoVendido(clienta_id=datos.clienta_id, nombre=l.concepto, fecha=venta.fecha.date(),
                               caducidad=l_nueva.bono_caducidad, limite_sesiones=sum(x.sesiones for x in sesiones))
            for x in sesiones:
                sv = s.get(Servicio, x.servicio_id)
                if sv is None:
                    raise HTTPException(400, "Algún servicio del bono no existe")
                bono.servicios.append(BonoVendidoServicio(servicio_id=sv.id, nombre=sv.nombre, consumidas=0, restantes=x.sesiones))
            s.add(bono)
            s.flush()
            l.precio_catalogo = l.total
            l._bono_id = bono.id  # type: ignore[attr-defined]
    s.flush()
    snapshot = [{"linea_id": l.id, "concepto": l.concepto, "tipo": l.tipo, "cantidad": float(l.cantidad), "total": float(_c(l.total)),
                 "iva": float(l.impuesto_pct or 0), "bono_id": getattr(l, "_bono_id", None), "producto_id": n.producto_id,
                 "tarjeta_id": getattr(l, "_tarjeta_id", None)} for n, l in zip(datos.lineas, venta.lineas)]
    for n, l in zip(datos.lineas, venta.lineas):
        if n.producto_id:
            _mover_stock(s, n.producto_id, l.cantidad, -1, q, f"Venta de ticket")
    for p in pagos:
        if p["forma"] == FORMA_REGALO:
            _mover_tarjeta(s, Pago(forma=p["forma"], importe=Decimal(str(p["importe"])), codigo=p["codigo"]), -1, q,
                           "Pago de un ticket")
    t = emitir(s, venta, "F2", pagos, q, lineas_snapshot=snapshot)
    profesional = datos.vendedora_id
    for p in pagos:
        s.add(MovimientoCaja(fecha=venta.fecha, tipo="venta", descripcion=f"Ticket {t.numero_serie}", importe=Decimal(str(p["importe"])),
                             forma_pago=p["forma"], venta_id=venta.id, profesional_id=profesional,
                             nombre_empleado=q.nombre, origen=ORIGEN_TICKET))
    s.commit()
    tarjetas = [{"id": getattr(l, "_tarjeta_id"), "codigo": getattr(l, "_tarjeta_codigo"), "importe": float(l.total)} for l in venta.lineas if hasattr(l, "_tarjeta_codigo")]
    return {"ticket": _ticket_json(t), "deuda": float(deuda), "venta_id": venta.id, "tarjetas": tarjetas}


# --- Devoluciones (rectificativa simplificada) ---------------------------------------------------

class LineaDevuelta(BaseModel):
    linea_id: int
    cantidad: Decimal = Field(..., gt=0, le=1000)


class Devolucion(BaseModel):
    motivo: str = Field(..., min_length=3, max_length=300)
    lineas: list[LineaDevuelta] = Field(default_factory=list, max_length=100)  # vacío = todo lo que queda
    pagos: list[Pago] = Field(default_factory=list, max_length=8)  # cómo se devuelve el dinero; vacío = como se pagó


def _ya_devuelto(s: Session, t: TicketPropio) -> dict[int, Decimal]:
    hechas: dict[int, Decimal] = {}
    for r in s.scalars(select(TicketPropio).where(TicketPropio.rectifica_id == t.id)):
        for l in r.lineas:
            hechas[l["origen_linea_id"]] = hechas.get(l["origen_linea_id"], CERO) + Decimal(str(abs(l["cantidad"])))
    return hechas


def _importe_devuelto(s: Session, t: TicketPropio) -> dict[int, Decimal]:
    hechas: dict[int, Decimal] = {}
    for r in s.scalars(select(TicketPropio).where(TicketPropio.rectifica_id == t.id)):
        for l in r.lineas:
            hechas[l["origen_linea_id"]] = hechas.get(l["origen_linea_id"], CERO) + Decimal(str(abs(l["total"])))
    return hechas


@router.post("/tickets/{ticket_id}/devolver", status_code=201, dependencies=[Depends(permiso("devolver"))])
def devolver(ticket_id: int, datos: Devolucion, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    a = ajustes(s)
    _exigir_listo(a)
    t = s.get(TicketPropio, ticket_id)
    if t is None:
        raise HTTPException(404, "No existe ese ticket")
    if t.tipo != "F2":
        raise HTTPException(409, "Una devolución no se puede devolver otra vez")
    original = s.get(Venta, t.venta_id)
    cant_hechas, imp_hecho = _ya_devuelto(s, t), _importe_devuelto(s, t)
    por_id = {l["linea_id"]: l for l in t.lineas}
    pedidas = {l.linea_id: l.cantidad for l in datos.lineas}
    if not pedidas:
        pedidas = {i: Decimal(str(l["cantidad"])) - cant_hechas.get(i, CERO) for i, l in por_id.items()
                   if Decimal(str(l["cantidad"])) - cant_hechas.get(i, CERO) > 0}
    if not pedidas:
        raise HTTPException(409, "Este ticket ya está devuelto del todo")
    venta = Venta(ticket=f"R-tmp-{datetime.now().timestamp()}", fecha=datetime.now(ZONA), clienta_id=original.clienta_id,
                  nombre_clienta=original.nombre_clienta, cobrada_por_id=original.cobrada_por_id,
                  forma_pago="", origen=ORIGEN_TICKET, observaciones=f"Devolución del ticket {t.numero_serie}: {datos.motivo.strip()}"[:2000])
    snapshot: list[dict] = []
    for linea_id, cantidad in pedidas.items():
        l = por_id.get(linea_id)
        if l is None:
            raise HTTPException(400, "Alguna línea no es de ese ticket")
        orig_cant = Decimal(str(l["cantidad"]))
        quedan = orig_cant - cant_hechas.get(linea_id, CERO)
        if cantidad > quedan:
            raise HTTPException(409, f"De «{l['concepto']}» solo quedan {quedan} por devolver")
        if l.get("bono_id"):
            bono = s.get(BonoVendido, l["bono_id"])
            if bono and any(x.consumidas for x in bono.servicios):
                raise HTTPException(409, f"El bono «{l['concepto']}» ya tiene sesiones usadas: no se puede devolver entero (consulta con la encargada)")
            if bono:
                bono.consumido = True
                for x in bono.servicios:
                    x.restantes = 0
        if l.get("tarjeta_id"):
            tr = s.get(TarjetaRegalo, l["tarjeta_id"])
            if tr and tr.saldo < Decimal(str(l["total"])):
                raise HTTPException(409, f"La tarjeta regalo «{l['concepto']}» ya se ha gastado en parte: no se puede devolver")
            if tr:
                tr.saldo = CERO
                tr.anulada = True
                tr.movimientos.append(MovimientoTarjetaRegalo(tipo="anulacion", importe=Decimal(str(l["total"])),
                                                              nota=f"Devolución del ticket {t.numero_serie}", por=q.nombre))
        if l.get("producto_id"):
            _mover_stock(s, l["producto_id"], cantidad, +1, q, f"Devolución del ticket {t.numero_serie}")
        total_orig = Decimal(str(l["total"]))
        importe = (total_orig - imp_hecho.get(linea_id, CERO)) if cantidad == quedan else _c(total_orig * cantidad / orig_cant)
        iva = Decimal(str(l["iva"]))
        base = _c(importe / (1 + iva / 100))
        linea_orig = s.get(LineaVenta, linea_id)
        venta.lineas.append(LineaVenta(concepto=l["concepto"], categoria=linea_orig.categoria if linea_orig else "",
                                       servicio_id=linea_orig.servicio_id if linea_orig else None,
                                       realizada_por_id=linea_orig.realizada_por_id if linea_orig else None,
                                       tipo=l["tipo"], cantidad=-cantidad, subtotal=-base, impuesto_pct=iva,
                                       cuota=-(importe - base), descuento=CERO, total=-importe))
        snapshot.append({"origen_linea_id": linea_id, "concepto": l["concepto"], "tipo": l["tipo"], "cantidad": float(-cantidad),
                         "total": float(-importe), "iva": float(iva)})
    venta.subtotal = sum((l.subtotal for l in venta.lineas), CERO)
    venta.impuestos = sum((l.cuota for l in venta.lineas), CERO)
    venta.total = sum((l.total for l in venta.lineas), CERO)
    devuelto = -venta.total
    # Lo que la clienta debía todavía se descuenta primero; solo se devuelve en dinero lo que ya había pagado
    quitar_deuda = min(original.deuda or CERO, devuelto)
    original.deuda = (original.deuda or CERO) - quitar_deuda
    dinero = devuelto - quitar_deuda
    pagos_dev = datos.pagos
    if not pagos_dev and dinero > 0:
        prev = [p for p in t.pagos if p["forma"] != FORMA_REGALO] or t.pagos
        forma = prev[0]["forma"] if prev else "Efectivo"
        pagos_dev = [Pago(forma=forma, importe=dinero, codigo=prev[0].get("codigo", "") if prev else "")]
    if sum((_c(p.importe) for p in pagos_dev), CERO) != dinero:
        raise HTTPException(400, f"Los pagos de la devolución tienen que sumar {dinero} €")
    pagos = []
    for p in pagos_dev:
        forma = _forma_valida(p.forma)
        pagos.append({"forma": forma, "importe": float(-_c(p.importe)), "codigo": p.codigo.strip().upper() if forma == FORMA_REGALO else ""})
        if forma == FORMA_REGALO:
            _mover_tarjeta(s, p, +1, q, f"Devolución del ticket {t.numero_serie}")
    venta.forma_pago = pagos[0]["forma"] if len(pagos) == 1 else ("Mixto" if pagos else "Deuda anulada")
    s.add(venta)
    s.flush()
    r = emitir(s, venta, "R5", pagos, q, rectifica=t, motivo=datos.motivo.strip(), lineas_snapshot=snapshot)
    for p in pagos:
        s.add(MovimientoCaja(fecha=venta.fecha, tipo="venta", descripcion=f"Devolución {r.numero_serie} de {t.numero_serie}",
                             importe=Decimal(str(p["importe"])), forma_pago=p["forma"], venta_id=venta.id,
                             profesional_id=original.cobrada_por_id, nombre_empleado=q.nombre, origen=ORIGEN_TICKET))
    registrar_evento(s, "rectificativa", f"{r.numero_serie} rectifica {t.numero_serie}: {datos.motivo.strip()}", q.nombre)
    s.commit()
    return {"ticket": _ticket_json(r), "devuelto": float(devuelto), "en_dinero": float(dinero), "deuda_quitada": float(quitar_deuda)}


# --- Cobro de deudas y sesiones de bono ---------------------------------------------------------

class CobroDeuda(BaseModel):
    forma: str = Field(..., max_length=40)
    importe: Decimal = Field(..., gt=0, le=100000)
    codigo: str = Field("", max_length=30)


@router.post("/tickets/deudas/{venta_id}/cobro", status_code=201, dependencies=[Depends(permiso("cobrar"))])
def cobrar_deuda(venta_id: int, datos: CobroDeuda, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Cobra (total o parcialmente) lo que una clienta quedó debiendo de una venta. No genera ticket nuevo: el ticket
    ya recogió el importe entero al venderse; esto solo es el cobro."""
    _exigir_listo(ajustes(s))
    v = s.get(Venta, venta_id)
    if v is None or (v.origen or "") == "olivia" or not (v.deuda and v.deuda > 0):
        raise HTTPException(404, "No hay una deuda pendiente en esa venta")
    forma = _forma_valida(datos.forma)
    importe = _c(datos.importe)
    if importe > v.deuda:
        raise HTTPException(409, f"Esa venta solo debe {v.deuda} €")
    if forma == FORMA_REGALO:
        _mover_tarjeta(s, Pago(forma=forma, importe=importe, codigo=datos.codigo), -1, q, f"Cobro de deuda de {v.ticket}")
    v.deuda -= importe
    cuando = datetime.now(ZONA)
    s.add(MovimientoCaja(fecha=cuando, tipo="deuda", descripcion=f"Cobro de deuda de {v.ticket}", importe=importe, forma_pago=forma,
                         venta_id=v.id, nombre_empleado=q.nombre, origen=ORIGEN_TICKET))
    s.commit()
    return {"venta_id": v.id, "ticket": v.ticket, "cobrado": float(importe), "queda": float(v.deuda)}


class SesionBono(BaseModel):
    bono_servicio_id: int
    profesional_id: int | None = None


@router.post("/bonos-olivia/{bono_id}/sesion", status_code=201)
def usar_sesion(bono_id: int, datos: SesionBono, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Gasta una sesión de un bono. No hay ticket ni cobro (el ticket salió al vender el bono): queda una venta de
    0 € para que la sesión cuente como producción de quien la hizo."""
    b = s.get(BonoVendido, bono_id)
    if b is None:
        raise HTTPException(404, "No existe ese bono")
    if b.caducidad and b.caducidad < datetime.now(ZONA).date():
        raise HTTPException(409, "El bono está caducado")
    x = next((x for x in b.servicios if x.id == datos.bono_servicio_id), None)
    if x is None:
        raise HTTPException(404, "Ese servicio no está en el bono")
    if x.restantes is not None and x.restantes <= 0:
        raise HTTPException(409, "No quedan sesiones de ese servicio")
    x.consumidas = (x.consumidas or 0) + 1
    if x.restantes is not None:
        x.restantes -= 1
    if all((y.restantes or 0) <= 0 for y in b.servicios):
        b.consumido = True
    cuando = datetime.now(ZONA)
    v = Venta(ticket=f"BONO-tmp-{cuando.timestamp()}", fecha=cuando, clienta_id=b.clienta_id, forma_pago="Bono", origen=ORIGEN_BONO,
              cobrada_por_id=datos.profesional_id, observaciones=f"Sesión del bono «{b.nombre}»")
    v.lineas.append(LineaVenta(concepto=x.nombre, servicio_id=x.servicio_id, realizada_por_id=datos.profesional_id, tipo="sesion_bono",
                               cantidad=1, subtotal=CERO, cuota=CERO, descuento=CERO, total=CERO))
    aplicar_uva(s, v)
    s.add(v)
    s.flush()
    v.ticket = f"BONO-{v.id:06d}"
    s.commit()
    return {"venta_id": v.id, "restantes": x.restantes, "bono_consumido": b.consumido}


# --- Consultas, ticket imprimible, ajustes ------------------------------------------------------

@router.get("/tickets/estado", dependencies=[Depends(permiso("tickets_ver"))])
def estado(q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    a = s.get(AjustesTickets, 1) or _vacios()
    ultimo = s.scalar(select(TicketPropio).order_by(TicketPropio.id.desc()).limit(1))
    d = {"activo": bool(a.activo), "emisor_completo": bool(a.nif.strip() and a.razon_social.strip() and a.domicilio.strip()),
         "serie_ticket": a.serie_ticket or "T", "serie_rectificativa": a.serie_rectificativa or "R",
         "limite": float(LIMITE_SIMPLIFICADA), "tickets": s.scalar(select(func.count()).select_from(TicketPropio)) or 0,
         "ultimo": ultimo.numero_serie if ultimo else None}
    if q.rol == "admin":
        d.update(nif=a.nif, razon_social=a.razon_social, nombre_comercial=a.nombre_comercial, domicilio=a.domicilio, pie=a.pie, con_qr=bool(a.con_qr),
                 activado_en=a.activado_en.isoformat() if a.activado_en else None)
    return d


class AjustesNuevos(BaseModel):
    nif: str | None = Field(None, max_length=20)
    razon_social: str | None = Field(None, max_length=200)
    domicilio: str | None = Field(None, max_length=300)
    nombre_comercial: str | None = Field(None, max_length=120)
    pie: str | None = Field(None, max_length=300)
    con_qr: bool | None = None
    serie_ticket: str | None = Field(None, min_length=1, max_length=6, pattern=r"^[A-Za-z0-9]+$")
    serie_rectificativa: str | None = Field(None, min_length=1, max_length=6, pattern=r"^[A-Za-z0-9]+$")
    activo: bool | None = None
    # Para encender: confirmar que ya no se emiten tickets en Koibox (si no, habría dos numeraciones legales)
    confirmo_corte_con_koibox: bool = False


@router.put("/tickets/ajustes")
def cambiar_ajustes(datos: AjustesNuevos, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    a = ajustes(s)
    emitidos = s.scalar(select(func.count()).select_from(TicketPropio)) or 0
    cambios = datos.model_dump(exclude_unset=True, exclude={"confirmo_corte_con_koibox", "activo"})
    if emitidos and any(k in cambios and cambios[k] != getattr(a, k) for k in ("serie_ticket", "serie_rectificativa", "nif")):
        raise HTTPException(409, "Con tickets ya emitidos no se puede cambiar el NIF ni las series")
    anotados = []
    for k, v in cambios.items():
        v = v.strip() if isinstance(v, str) else v
        if k == "nif":
            v = v.upper().replace(" ", "").replace("-", "")
        if getattr(a, k) != v:
            anotados.append(f"{k}: «{getattr(a, k)}» → «{v}»")
            setattr(a, k, v)
    if datos.activo is not None and datos.activo != a.activo:
        if datos.activo:
            if not (a.nif.strip() and a.razon_social.strip() and a.domicilio.strip()):
                raise HTTPException(409, "Antes de encender hay que rellenar NIF, razón social y domicilio")
            if not datos.confirmo_corte_con_koibox:
                raise HTTPException(409, "Confirma que desde este momento los tickets dejan de emitirse en Koibox")
            a.activado_en = datetime.now(ZONA)
        a.activo = datos.activo
        anotados.append("ENCENDIDO" if datos.activo else "APAGADO")
    if anotados:
        registrar_evento(s, "ajustes", "; ".join(anotados), q.nombre)
    s.commit()
    return estado(q, s)


@router.get("/tickets", dependencies=[Depends(permiso("tickets_ver"))])
def listar(desde: date | None = None, hasta: date | None = None, pagina: int = Query(1, ge=1),
           s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    hoy = datetime.now(ZONA).date()
    desde, hasta = desde or hoy, hasta or hoy
    consulta = select(TicketPropio).where(TicketPropio.fecha >= desde, TicketPropio.fecha <= hasta)
    total = s.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    filas = s.scalars(consulta.order_by(TicketPropio.id.desc()).offset((pagina - 1) * 50).limit(50)).all()
    return {"total": total, "tickets": [_ticket_json(t, completo=False) for t in filas]}


@router.get("/tickets/venta/{venta_id}", dependencies=[Depends(permiso("tickets_ver"))])
def de_venta(venta_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    t = s.scalar(select(TicketPropio).where(TicketPropio.venta_id == venta_id))
    if t is None:
        raise HTTPException(404, "Esa venta no tiene ticket de OlivIA")
    d = _ticket_json(t)
    d["devuelto"] = {str(k): float(v) for k, v in _ya_devuelto(s, t).items()}
    return d


@router.get("/tickets/{ticket_id}", dependencies=[Depends(permiso("tickets_ver"))])
def ver(ticket_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    t = s.get(TicketPropio, ticket_id)
    if t is None:
        raise HTTPException(404, "No existe ese ticket")
    d = _ticket_json(t)
    d["devuelto"] = {str(k): float(v) for k, v in _ya_devuelto(s, t).items()}
    return d


def _eur(x) -> str:
    return f"{Decimal(str(x)).quantize(Decimal('0.01')):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


@router.get("/tickets/{ticket_id}/imprimir", response_class=HTMLResponse, dependencies=[Depends(permiso("tickets_ver"))])
def imprimir(ticket_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> HTMLResponse:
    """Ticket listo para imprimir (rollo de 80 mm) o guardar como PDF desde el navegador."""
    t = s.get(TicketPropio, ticket_id)
    if t is None:
        raise HTTPException(404, "No existe ese ticket")
    a = s.get(AjustesTickets, 1) or _vacios()
    e = html.escape
    original = s.get(TicketPropio, t.rectifica_id) if t.rectifica_id else None
    filas = "".join(f"<tr><td>{e(str(l['concepto']))}</td><td class='n'>{Decimal(str(l['cantidad'])).normalize():f}</td>"
                    f"<td class='n'>{_eur(l['total'])}</td></tr>" for l in t.lineas)
    desg = "".join(f"<tr><td>IVA {Decimal(str(d['iva'])).normalize():f} %</td><td class='n'>base {_eur(d['base'])}</td>"
                   f"<td class='n'>cuota {_eur(d['cuota'])}</td></tr>" for d in t.desglose)
    pagos = "".join(f"<tr><td>{e(p['forma'])}</td><td></td><td class='n'>{_eur(p['importe'])}</td></tr>" for p in t.pagos)
    qr = ""
    if a.con_qr:
        import segno
        url = f"{URL_QR}?{urlencode({'nif': t.emisor.get('nif', ''), 'numserie': t.numero_serie, 'fecha': t.fecha.strftime('%d-%m-%Y'), 'importe': f'{t.importe_total:.2f}'})}"
        qr = f"<div class='qr'>{segno.make(url, error='m').svg_inline(scale=3, border=1)}</div>"
    titulo = "FACTURA RECTIFICATIVA SIMPLIFICADA" if t.tipo == "R5" else "FACTURA SIMPLIFICADA"
    ref = (f"<p>Rectifica: <b>{e(original.numero_serie)}</b> de {original.fecha.strftime('%d/%m/%Y')}<br>Motivo: {e(t.motivo)}</p>"
           if original else "")
    nombre = t.emisor.get("nombre_comercial", "")
    if LOGO_TICKET:
        cabecera = f"<img src='data:image/png;base64,{LOGO_TICKET}' alt='{e(nombre or 'Selfie Beauty')}' style='width:34mm;display:block;margin:0 auto 4px'>"
    else:
        cabecera = f"<b style='font-size:15px'>{e(nombre)}</b><br>" if nombre else ""
    cuerpo = f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>{e(t.numero_serie)}</title>
<style>@page{{size:80mm auto;margin:3mm}}body{{font:12px/1.35 monospace;width:74mm;margin:0 auto;color:#000}}
h1{{font-size:13px;text-align:center;margin:4px 0}}p{{margin:3px 0}}table{{width:100%;border-collapse:collapse}}td{{vertical-align:top;padding:1px 0}}
.n{{text-align:right;white-space:nowrap}}hr{{border:0;border-top:1px dashed #000}}.t{{font-size:15px;font-weight:bold}}.c{{text-align:center}}
.qr{{text-align:center;margin-top:6px}}.qr svg{{width:30mm;height:30mm}}button{{margin:8px 0}}@media print{{button{{display:none}}}}</style>
<button onclick="print()">Imprimir</button>
<p class="c">{cabecera}<b>{e(t.emisor.get('razon_social', ''))}</b><br>NIF {e(t.emisor.get('nif', ''))}<br>{e(t.emisor.get('domicilio', ''))}</p>
<hr><h1>{titulo}</h1><p>Nº <b>{e(t.numero_serie)}</b><br>Fecha {t.fecha.strftime('%d/%m/%Y')} {e(t.fecha_hora[11:16])}</p>{ref}<hr>
<table>{filas}</table><hr><table><tr class="t"><td>TOTAL</td><td></td><td class="n">{_eur(t.importe_total)}</td></tr></table>
<p>IVA incluido</p><table>{desg}</table><hr><table>{pagos}</table>
<p class="c">{e(a.pie)}</p>{qr}</html>"""
    return HTMLResponse(cuerpo)


# --- Integridad, eventos y exportación (solo administración) --------------------------------------

def comprobar_cadenas(s: Session) -> dict:
    problemas, anterior = [], ""
    huecos: dict[str, int] = {}
    n = 0
    for t in s.scalars(select(TicketPropio).order_by(TicketPropio.id)):
        n += 1
        if t.huella_anterior != anterior:
            problemas.append(f"{t.numero_serie}: la huella anterior no coincide con el registro previo")
        esperada = huella_registro(t.emisor.get("nif", ""), t.numero_serie, t.fecha, t.tipo, t.cuota_total, t.importe_total,
                                   t.huella_anterior, t.fecha_hora)
        if esperada != t.huella:
            problemas.append(f"{t.numero_serie}: la huella no corresponde a sus datos (registro alterado)")
        if t.numero != huecos.get(t.serie, 0) + 1:
            problemas.append(f"{t.numero_serie}: la numeración de la serie {t.serie} no es correlativa")
        huecos[t.serie] = t.numero
        anterior = t.huella
    anterior, eventos = "", 0
    for e in s.scalars(select(EventoSif).order_by(EventoSif.id)):
        eventos += 1
        if e.huella_anterior != anterior or huella_evento(e.tipo, e.detalle, e.usuaria, e.huella_anterior, e.fecha_hora) != e.huella:
            problemas.append(f"Evento {e.id} ({e.tipo}): cadena rota")
        anterior = e.huella
    return {"ok": not problemas, "tickets_revisados": n, "eventos_revisados": eventos, "problemas": problemas}


@router.get("/tickets/sistema/integridad")
def integridad(q: Quien = Depends(permiso("tickets_ver")), s: Session = Depends(sesion)) -> dict:
    r = comprobar_cadenas(s)
    registrar_evento(s, "verificacion", "Cadenas correctas" if r["ok"] else f"{len(r['problemas'])} problemas", q.nombre)
    s.commit()
    return r


@router.get("/tickets/sistema/eventos")
def eventos(pagina: int = Query(1, ge=1), s: Session = Depends(sesion), _: Quien = Depends(solo_admin)) -> dict:
    total = s.scalar(select(func.count()).select_from(EventoSif)) or 0
    filas = s.scalars(select(EventoSif).order_by(EventoSif.id.desc()).offset((pagina - 1) * 100).limit(100)).all()
    return {"total": total, "eventos": [{"id": e.id, "fecha_hora": e.fecha_hora, "tipo": e.tipo, "detalle": e.detalle,
                                         "usuaria": e.usuaria, "huella": e.huella} for e in filas]}


@router.get("/tickets/sistema/exportar")
def exportar(desde: date | None = None, hasta: date | None = None, q: Quien = Depends(permiso("tickets_ver")),
             s: Session = Depends(sesion)) -> dict:
    """Todos los registros con su huella, para entregarlos a la asesoría o a la inspección (JSON; el XML oficial
    de la AEAT está pendiente)."""
    consulta = select(TicketPropio).order_by(TicketPropio.id)
    if desde:
        consulta = consulta.where(TicketPropio.fecha >= desde)
    if hasta:
        consulta = consulta.where(TicketPropio.fecha <= hasta)
    filas = [_ticket_json(t) for t in s.scalars(consulta)]
    registrar_evento(s, "exportacion", f"{len(filas)} registros ({desde or 'inicio'} a {hasta or 'hoy'})", q.nombre)
    s.commit()
    return {"generado": _ahora_huso()[1], "registros": filas}
