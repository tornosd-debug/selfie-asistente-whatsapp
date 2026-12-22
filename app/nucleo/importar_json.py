"""Importa la copia completa de Koibox en JSON (mismo formato que su API: {"id": {registro}, ...}).

Tres archivos, en este orden: clientas → citas → ventas. Se leen en streaming (ijson) para no cargar
cientos de MB en memoria y se guardan por tandas. Nunca escribe en Koibox ni contacta clientas, y lo
que devuelve son solo cifras.

- Clientas: se cruzan por id de Koibox; si no, por móvil o email *y* mismo nombre (las fichas que
  entraron por Excel no tenían el id de la API). La información clínica y el DNI se guardan cifrados.
  Una ficha ya leída de la API (más reciente que la copia) no se toca.
- Citas: todas, con servicios, profesional, estado y cabinas. Una cita que la copia automática ya tiene
  con una fecha de modificación igual o posterior no se toca.
- Ventas: tickets que aún no estén (los de la exportación en Excel se respetan). Koibox no da el importe
  de cada línea en este formato: se reparte el total del ticket según el precio de catálogo de cada línea.
"""
from __future__ import annotations

import gzip
import logging
import unicodedata
from collections.abc import Callable, Iterator
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import IO

from sqlalchemy import select
from sqlalchemy.orm import Session

from .uva import aplicar_uva
from .modelos import Cita, Clienta, EstadoCita, LineaVenta, Profesional, Servicio, Venta
from .sync import Sincronizador, _dinero, _fecha, _hora, _id, _recursos, _txt, normalizar_movil

log = logging.getLogger("selfie.nucleo.importar_json")

TANDA = 500
TIPOS = ("clientas", "citas", "ventas")


def registros(archivo: IO[bytes]) -> Iterator[dict]:
    """Recorre {"id": {...}, ...} o [{...}, ...] sin cargarlo entero. Admite .gz."""
    import ijson
    cabeza = archivo.read(2)
    archivo.seek(0)
    if cabeza == b"\x1f\x8b":
        archivo = gzip.GzipFile(fileobj=archivo)  # type: ignore[assignment]
    primero = b""
    while not primero.strip():
        primero = archivo.read(1)
        if not primero:
            return
    if isinstance(archivo, gzip.GzipFile):
        archivo.rewind()
    else:
        archivo.seek(0)
    if primero.strip() == b"[":
        for r in ijson.items(archivo, "item", use_float=True):
            if isinstance(r, dict):
                yield r
    elif primero.strip() == b"{":
        for _, r in ijson.kvitems(archivo, "", use_float=True):
            if isinstance(r, dict):
                yield r
    else:
        raise ValueError("No es un JSON de Koibox")


def _clave_nombre(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return " ".join(t.split())


def _momento(valor) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00")) if valor else None
    except ValueError:
        return None


class ImportadorJSON:
    def __init__(self, sesiones, cifrador=None, avance: Callable[[int], None] | None = None):
        self.sesiones = sesiones
        self.sync = Sincronizador(lector=None, sesiones=sesiones, cifrador=cifrador)  # type: ignore[arg-type]
        self.avance = avance or (lambda n: None)

    # --- Clientas ---------------------------------------------------------
    def clientas(self, archivo: IO[bytes]) -> dict:
        r = {"leidas": 0, "creadas": 0, "completadas": 0, "ya_al_dia": 0, "cruzadas_por_movil_o_email": 0,
             "omitidas": 0}
        with self.sesiones() as s:
            todas = list(s.scalars(select(Clienta)))
            por_id = {c.koibox_id: c for c in todas if c.koibox_id is not None}
            sin_id_movil: dict[str, list[Clienta]] = {}
            sin_id_email: dict[str, list[Clienta]] = {}
            for c in todas:
                if c.koibox_id is None:
                    if c.movil_normalizado:
                        sin_id_movil.setdefault(c.movil_normalizado, []).append(c)
                    if c.email:
                        sin_id_email.setdefault(c.email.lower(), []).append(c)
            for i, d in enumerate(registros(archivo), 1):
                r["leidas"] += 1
                kid = _id(d)
                if kid is None or not (_txt(d.get("nombre")) or _txt(d.get("apellido1"))):
                    r["omitidas"] += 1
                    continue
                fila = por_id.get(kid)
                if fila is None:
                    nombre = _clave_nombre(_txt(d.get("nombre")))
                    prefijo = _txt(d.get("prefijo_tel")) or "34"
                    movil = normalizar_movil(_txt(d.get("movil")), prefijo if prefijo.isdigit() else "34")
                    candidatas = (sin_id_movil.get(movil, []) if movil else []) + \
                        (sin_id_email.get(_txt(d.get("email")).lower(), []) if d.get("email") else [])
                    fila = next((c for c in candidatas if c.koibox_id is None
                                 and _clave_nombre(c.nombre) == nombre), None)
                    if fila is not None:
                        fila.koibox_id = kid
                        r["cruzadas_por_movil_o_email"] += 1
                if fila is not None and fila.ficha_leida_en is not None and fila.koibox_id == kid \
                        and kid in por_id:
                    r["ya_al_dia"] += 1  # leída de la API: más reciente que esta copia
                    codigo = d.get("manual_code") or d.get("code")
                    if codigo not in (None, "") and not fila.codigo:
                        fila.codigo = str(codigo)[:30]
                    continue
                nueva = fila is None
                fila = self.sync.guardar_clienta(s, d, completa=True)
                por_id[kid] = fila
                r["creadas" if nueva else "completadas"] += 1
                if i % TANDA == 0:
                    s.commit()
                    self.avance(i)
            s.commit()
        return r

    # --- Citas ------------------------------------------------------------
    def citas(self, archivo: IO[bytes]) -> dict:
        r = {"leidas": 0, "nuevas": 0, "actualizadas": 0, "ya_al_dia": 0, "clientas_nuevas": 0,
             "desde": None, "hasta": None}
        with self.sesiones() as s:
            citas = {kid: (cid, act) for cid, kid, act in
                     s.execute(select(Cita.id, Cita.koibox_id, Cita.actualizada_koibox)) if kid is not None}
            from .duplicados import principal_de
            clientas = {c.koibox_id: principal_de(s, c) for c in s.scalars(select(Clienta)) if c.koibox_id is not None}
            servicios = {x.koibox_id: x for x in s.scalars(select(Servicio)) if x.koibox_id is not None}
            estados = {e.koibox_id: e for e in s.scalars(select(EstadoCita)) if e.koibox_id is not None}
            profesionales = {p.koibox_id: p for p in s.scalars(select(Profesional)) if p.koibox_id is not None}

            for i, c in enumerate(registros(archivo), 1):
                r["leidas"] += 1
                kid = _id(c)
                fecha = _fecha(c.get("fecha"))
                if kid is None or fecha is None:
                    continue
                actualizada = _txt(c.get("updated"))
                previa = citas.get(kid)
                if previa and previa[1] and previa[1] >= actualizada:
                    r["ya_al_dia"] += 1
                    continue
                r["desde"] = min(r["desde"] or fecha.isoformat(), fecha.isoformat())
                r["hasta"] = max(r["hasta"] or fecha.isoformat(), fecha.isoformat())

                pid = _id(c.get("user"))
                profesional = profesionales.get(pid) if pid is not None else None
                if pid is not None and profesional is None:
                    profesional = self.sync._profesional(s, c.get("user"))
                    profesionales[pid] = profesional
                ckid = _id(c.get("cliente"))
                clienta = clientas.get(ckid) if ckid is not None else None
                if ckid is not None and clienta is None and isinstance(c.get("cliente"), dict):
                    clienta = self.sync.guardar_clienta(s, c["cliente"], completa=False)
                    clientas[ckid] = clienta
                    r["clientas_nuevas"] += 1
                eid = _id(c.get("estado"))
                estado = estados.get(eid) if eid is not None else None
                if eid is not None and estado is None:
                    e = c["estado"]
                    estado = EstadoCita(koibox_id=eid, nombre=_txt(e.get("nombre") or e.get("text")) or f"Estado {eid}")
                    s.add(estado)
                    s.flush()
                    estados[eid] = estado
                lista = []
                for sv in c.get("servicios") or []:
                    sid = _id(sv)
                    if sid is None:
                        continue
                    if sid not in servicios and isinstance(sv, dict) and sv.get("nombre"):
                        servicios[sid] = self.sync.guardar_servicio(s, sv)
                    if servicios.get(sid) is not None:
                        lista.append(servicios[sid])

                valores = dict(
                    fecha=fecha, hora_inicio=_hora(c.get("hora_inicio")), hora_fin=_hora(c.get("hora_fin")),
                    profesional_id=profesional.id if profesional else None,
                    clienta_id=clienta.id if clienta else None, estado_id=estado.id if estado else None,
                    titulo=_txt(c.get("titulo"))[:300], notas=_txt(c.get("notas")),
                    observaciones=_txt(c.get("observaciones")), precio=_dinero(c.get("precio")),
                    origen=_txt(c.get("origen"))[:60], padre_koibox_id=_id(c.get("parent")),
                    actualizada_koibox=actualizada[:40], borrada_en_koibox=False)
                if previa:
                    fila = s.get(Cita, previa[0])
                    for k, v in valores.items():
                        setattr(fila, k, v)
                    r["actualizadas"] += 1
                else:
                    fila = Cita(koibox_id=kid, **valores)
                    s.add(fila)
                    r["nuevas"] += 1
                fila.servicios = list({x.id: x for x in lista}.values())
                if c.get("recursos"):
                    fila.recursos = _recursos(s, c["recursos"]) + [x for x in fila.recursos if x.koibox_id is None]
                s.flush()
                citas[kid] = (fila.id, actualizada)
                if i % TANDA == 0:
                    s.commit()
                    self.avance(i)
            s.commit()
        return r

    # --- Ventas -----------------------------------------------------------
    def ventas(self, archivo: IO[bytes]) -> dict:
        r = {"leidos": 0, "importados": 0, "ya_estaban": 0, "devoluciones": 0, "lineas": 0, "sin_clienta": 0,
             "importe": 0.0, "desde": None, "hasta": None}
        with self.sesiones() as s:
            ya = set(s.scalars(select(Venta.ticket)))
            ids_koibox = set(s.scalars(select(Venta.koibox_id).where(Venta.koibox_id.is_not(None))))
            de_este_archivo: dict[str, object] = {}
            from .duplicados import mapa_koibox
            clientas = mapa_koibox(s)
            servicios = {x.koibox_id: x for x in s.scalars(select(Servicio)) if x.koibox_id is not None}
            profesionales = {p.koibox_id: p for p in s.scalars(select(Profesional)) if p.koibox_id is not None}

            def profesional(valor) -> Profesional | None:
                pid = _id(valor)
                if pid is None:
                    return None
                if pid not in profesionales:
                    profesionales[pid] = self.sync._profesional(s, valor)
                return profesionales[pid]

            for i, v in enumerate(registros(archivo), 1):
                r["leidos"] += 1
                serie, num = _txt(v.get("serie_ticket")), _txt(v.get("num_ticket"))
                if not num:
                    continue
                ticket = f"{serie}-{num}" if serie else num
                if ticket in de_este_archivo and de_este_archivo[ticket] != v.get("id"):
                    # Koibox ha repetido algún número de ticket en ventas distintas: se guardan las dos
                    ticket = f"{ticket}#{v.get('id')}"
                de_este_archivo.setdefault(ticket, v.get("id"))
                if ticket in ya:
                    r["ya_estaban"] += 1
                    continue
                venta = venta_de_koibox(v, ticket, clientas, servicios, profesional, "koibox_json")
                if venta is None:
                    continue
                if venta.koibox_id is not None and venta.koibox_id in ids_koibox:
                    venta.koibox_id = None  # la copia de cada 15 min ya la trajo con otro número
                if venta.koibox_id is not None:
                    ids_koibox.add(venta.koibox_id)
                cuando, total = venta.fecha, venta.total
                if venta.clienta_id is None:
                    r["sin_clienta"] += 1
                lineas = venta.lineas
                aplicar_uva(s, venta)
                s.add(venta)
                ya.add(ticket)
                r["importados"] += 1
                r["lineas"] += len(lineas)
                r["devoluciones"] += 1 if serie else 0
                r["importe"] += float(total)
                dia = cuando.date().isoformat()
                r["desde"] = min(r["desde"] or dia, dia)
                r["hasta"] = max(r["hasta"] or dia, dia)
                if i % TANDA == 0:
                    s.commit()
                    self.avance(i)
            s.commit()
        r["importe"] = round(r["importe"], 2)
        return r

    @staticmethod
    def _linea(l: dict, servicios: dict, profesional) -> LineaVenta:
        quien = profesional(l.get("assigned_to"))
        sv = l.get("servicio") if isinstance(l.get("servicio"), dict) else None
        servicio = servicios.get(_id(sv)) if sv else None
        concepto, categoria, precio, tipo, item = "", "", Decimal("0"), "", None
        for campo in ("servicio", "producto", "bono", "bono_vendido", "pack", "tarjeta_regalo",
                      "tarjeta_fidelidad_vendida", "suscripcion", "sesion"):
            o = l.get(campo)
            if isinstance(o, dict) and o:
                concepto = _txt(o.get("nombre") or o.get("text")) or campo.replace("_", " ")
                cat = o.get("categoria")
                categoria = _txt(cat.get("nombre") or cat.get("text")) if isinstance(cat, dict) else ""
                precio = _dinero(o.get("precio")) or Decimal("0")
                tipo, item = campo, _id(o)
                break
        imp = l.get("impuesto")
        pct = _dinero(imp.get("text")) if isinstance(imp, dict) else None
        linea = LineaVenta(concepto=(concepto or "Otro")[:300], categoria=categoria[:120],
                           servicio_id=servicio.id if servicio else None,
                           realizada_por_id=quien.id if quien else None, cantidad=Decimal("1"),
                           impuesto_pct=pct, tipo=tipo, item_koibox_id=item, precio_catalogo=precio or None)
        linea._precio = precio  # type: ignore[attr-defined]  # solo para repartir
        return linea

    @staticmethod
    def _repartir(lineas: list[LineaVenta], total: Decimal) -> None:
        """Reparte el total del ticket entre sus líneas según su precio de catálogo (estimado)."""
        if not lineas:
            return
        pesos = [getattr(l, "_precio", Decimal("0")) or Decimal("0") for l in lineas]
        suma = sum(pesos)
        if suma <= 0:
            pesos, suma = [Decimal("1")] * len(lineas), Decimal(len(lineas))
        resto = total
        for k, (l, p) in enumerate(zip(lineas, pesos)):
            parte = resto if k == len(lineas) - 1 else (total * p / suma).quantize(Decimal("0.01"), ROUND_HALF_UP)
            resto -= parte
            l.total = parte
            pct = l.impuesto_pct or Decimal("0")
            l.subtotal = (parte / (1 + pct / 100)).quantize(Decimal("0.01"), ROUND_HALF_UP)
            l.cuota = parte - l.subtotal

    def importar(self, tipo: str, archivo: IO[bytes]) -> dict:
        if tipo not in TIPOS:
            raise ValueError("Tipo desconocido")
        return getattr(self, tipo)(archivo)


def venta_de_koibox(v: dict, ticket: str, clientas: dict, servicios: dict, profesional,
                    origen: str) -> Venta | None:
    """Convierte una venta de Koibox (API o JSON, mismo formato) en Venta con sus líneas. Koibox no da el
    importe de cada línea: se reparte el total del ticket según el precio de catálogo (estimado)."""
    cuando = _momento(v.get("fecha")) or _momento(v.get("created"))
    if cuando is None:
        return None
    total = Decimal(str(v.get("total") or 0)).quantize(Decimal("0.01"))
    desc = Decimal(str((v.get("importe_descuento_porcentaje") or 0) + (v.get("importe_descuento_moneda") or 0)))
    cobra = profesional(v.get("assigned_to"))
    pago = v.get("forma_pago")
    venta = Venta(
        ticket=ticket[:40], fecha=cuando, clienta_id=clientas.get(_id(v.get("cliente"))),
        nombre_clienta=_txt((v.get("cliente") or {}).get("text") if isinstance(v.get("cliente"), dict) else "")[:200],
        cobrada_por_id=cobra.id if cobra else None,
        forma_pago=_txt(pago.get("text") or pago.get("nombre") if isinstance(pago, dict) else "")[:40],
        subtotal=Decimal(str(v.get("base_imponible") or 0)).quantize(Decimal("0.01")),
        impuestos=Decimal(str(v.get("importe_impuestos") or 0)).quantize(Decimal("0.01")),
        descuento=desc.quantize(Decimal("0.01")), total=total,
        deuda=Decimal("0") if v.get("is_pagada", True) else max(total - Decimal(str(v.get("entrega") or 0)), Decimal("0")).quantize(Decimal("0.01")),
        origen=origen, koibox_id=_id(v.get("id")) if v.get("id") is not None else None,
        observaciones=_txt(v.get("observaciones")))
    lineas = [ImportadorJSON._linea(l, servicios, profesional) for l in v.get("lineas_venta") or []]
    ImportadorJSON._repartir(lineas, total)
    venta.lineas = lineas
    return venta


def ticket_de_koibox(v: dict) -> str:
    serie, num = _txt(v.get("serie_ticket")), _txt(v.get("num_ticket"))
    if not num:
        return ""
    return f"{serie}-{num}" if serie else num
