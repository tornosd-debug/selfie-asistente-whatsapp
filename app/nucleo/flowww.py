"""Histórico de Flowww (programa anterior a Koibox): importación, emparejado con las fichas y totales.

Reglas de david (19-dic-2026):
- El historial de Flowww se guarda aparte; los datos originales se conservan tal cual.
- Se une por persona: email > teléfono > nombre. Un teléfono compartido no basta (familias) y el nombre
  solo nunca une. Las coincidencias dudosas van a revisión manual y no se unen. Se reutilizan las reglas de
  `duplicados.comparar` (Lucy ≠ Lucía, la fecha de nacimiento separa a familiares).
- Koibox manda en los datos de contacto: aquí nunca se modifica una ficha de OlivIA.
- Un ticket tiene varias líneas: los tickets se cuentan por número único, el importe suma las líneas.
- La serie mensual «fiscal» no se usa; enero de 2022 se toma de la serie anual (15.470 €) y se reparte
  entre los días laborables para el análisis diario.
- Los vendedores de Flowww: «3 ROCIO» y «RRRROCIO» son la misma persona; «LUCY» y «LUCIA» no; «DAVID» es el
  peluquero, no el propietario.

Entrada: el paquete que genera `scripts/flowww_empaquetar.py` (JSON, opcionalmente .gz).
"""
from __future__ import annotations

import gzip
import io
import json
import logging
import re
import threading
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, quien, sesion, solo_admin
from .duplicados import _email, _telefono, comparar
from .modelos import (Clienta, FacturacionFamilia, FacturacionMensual, FlowwwClienta, FlowwwLinea, FlowwwPago,
                      Sincronizacion, ahora)
from .nucleo import Nucleo
from .sync import normalizar_movil

log = logging.getLogger("selfie.nucleo.flowww")
router = APIRouter(prefix="/api/v1", tags=["flowww"])

ENERO_2022 = (2022, 1)
MAX_PAQUETE = 80 * 1024 * 1024
_en_marcha = threading.Lock()

# Alias de vendedores/profesionales de Flowww (clave normalizada → nombre). Solo los acordados.
ALIAS_EQUIPO = {"RRRROCIO": "ROCIO"}


def normalizar_equipo(texto: str | None) -> str:
    """'3 ROCIO' → 'ROCIO'; '2 DAVID,4 MAITE' → 'DAVID, MAITE'. Sin tocar Lucy/Lucía."""
    partes = []
    for p in str(texto or "").split(","):
        p = re.sub(r"^\s*\d+\s+", "", p).strip().upper()
        if p and p != "NAN":
            partes.append(ALIAS_EQUIPO.get(p, p))
    return ", ".join(partes)


def _dec(v) -> Decimal | None:
    return None if v is None else Decimal(str(v)).quantize(Decimal("0.01"))


def _fecha(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


# --- Carga -------------------------------------------------------------------------------------

def _por_tandas(s: Session, modelo, filas: list[dict], tanda: int = 2000) -> None:
    for i in range(0, len(filas), tanda):
        s.execute(insert(modelo), filas[i:i + tanda])


def cargar(s: Session, paquete: dict) -> dict:
    """Sustituye el histórico por el del paquete y vuelve a emparejar. Respeta las decisiones manuales."""
    manuales = {f.id_flowww: (f.estado, f.motivo, f.clienta_id, f.revisada_por, f.revisada_en)
                for f in s.scalars(select(FlowwwClienta).where(FlowwwClienta.manual.is_(True)))}
    for t in (FlowwwLinea, FlowwwPago, FacturacionMensual, FacturacionFamilia, FlowwwClienta):
        s.execute(delete(t))

    clientas = []
    for c in paquete.get("clientas", []):
        clientas.append(dict(
            id_flowww=int(c["id"]), nombre=(c.get("nombre") or "").strip(), apellido1=(c.get("apellido1") or "").strip(),
            apellido2=(c.get("apellido2") or "").strip(), email=(c.get("email") or "").strip().lower(),
            movil_normalizado=normalizar_movil(c.get("movil")) if c.get("movil") else "",
            fecha_nacimiento=_fecha(c.get("nacimiento")), fecha_alta=_fecha(c.get("alta")),
            facturacion_total=_dec(c.get("total")), notas=(c.get("notas") or "").strip(),
            en_listado=bool(c.get("en_listado")), estado="sin_vincular", motivo="", manual=False))
    _por_tandas(s, FlowwwClienta, clientas)

    lineas = []
    for r in paquete.get("lineas", []):
        lineas.append(dict(
            ticket=str(r["ticket"]), fecha=_fecha(r.get("fecha")), id_flowww=r.get("cliente"),
            familia=(r.get("familia") or "").strip(), producto=(r.get("producto") or "").strip(),
            tipo=(r.get("tipo") or "").strip(), unidades=_dec(r.get("unidades")), total=_dec(r.get("total")) or 0,
            base=_dec(r.get("base")), iva=_dec(r.get("iva")),
            vendedor=normalizar_equipo(r.get("vendedor")), profesional=normalizar_equipo(r.get("profesional")),
            vendedor_original=str(r.get("vendedor") or "")[:80], profesional_original=str(r.get("profesional") or "")[:80],
            sesion=r.get("sesion"), rectificada=bool(r.get("rect"))))
    _por_tandas(s, FlowwwLinea, lineas)

    pagos = [dict(ticket=str(r["ticket"]), fecha=_fecha(r.get("fecha")), id_flowww=r.get("cliente"),
                  forma_pago=(r.get("forma") or "").strip(), total=_dec(r.get("total")) or 0)
             for r in paquete.get("pagos", [])]
    _por_tandas(s, FlowwwPago, pagos)

    serie = [dict(anio=int(r["anio"]), mes=int(r["mes"]), importe=_dec(r.get("importe")), fiscal=bool(r.get("fiscal")),
                  nota=(r.get("nota") or "")[:200]) for r in paquete.get("serie", [])]
    _por_tandas(s, FacturacionMensual, serie)
    _por_tandas(s, FacturacionFamilia, [dict(anio=int(r["anio"]), familia=r["familia"], importe=_dec(r.get("importe")))
                                        for r in paquete.get("familias", [])])
    s.flush()
    cifras = emparejar(s, manuales)
    s.commit()
    return {"clientas": len(clientas), "lineas": len(lineas), "pagos": len(pagos), "meses_serie": len(serie),
            **cifras}


# --- Emparejado --------------------------------------------------------------------------------

def _sombra(f: FlowwwClienta) -> Clienta:
    """La ficha de Flowww como una Clienta sin guardar, para reutilizar las reglas de `duplicados`."""
    return Clienta(nombre=f.nombre, apellido1=f.apellido1, apellido2=f.apellido2, email=f.email,
                   movil_normalizado=f.movil_normalizado, fecha_nacimiento=f.fecha_nacimiento)


def _clave_nombre(c: Clienta) -> str:
    from .duplicados import _apellido, _nombre
    n, a = _nombre(c), _apellido(c)
    return f"{n}|{a}" if n and a else ""


def emparejar(s: Session, manuales: dict | None = None) -> dict:
    """Clasifica cada clienta de Flowww: vinculada (segura), dudosa (a revisión) o sin_vincular."""
    fichas = list(s.scalars(select(Clienta).where(Clienta.unida_a_id.is_(None))))
    por_email: dict[str, list[Clienta]] = defaultdict(list)
    por_tel: dict[str, list[Clienta]] = defaultdict(list)
    por_nombre: dict[str, list[Clienta]] = defaultdict(list)
    for c in fichas:
        if _email(c):
            por_email[_email(c)].append(c)
        if _telefono(c):
            por_tel[_telefono(c)].append(c)
        if _clave_nombre(c):
            por_nombre[_clave_nombre(c)].append(c)

    flowww = list(s.scalars(select(FlowwwClienta)))
    tel_flowww: dict[str, int] = defaultdict(int)
    for f in flowww:
        if len(f.movil_normalizado) >= 9:
            tel_flowww[f.movil_normalizado] += 1
    manuales = manuales or {}
    cuenta = defaultdict(int)
    for f in flowww:
        if f.id_flowww in manuales:
            estado, motivo, clienta_id, por, cuando = manuales[f.id_flowww]
            if clienta_id is None or s.get(Clienta, clienta_id) is not None:
                f.estado, f.motivo, f.clienta_id, f.manual = estado, motivo, clienta_id, True
                f.revisada_por, f.revisada_en = por, cuando
                cuenta[estado] += 1
                continue
        sombra = _sombra(f)
        candidatas: dict[int, Clienta] = {}
        if _email(sombra):
            candidatas.update({c.id: c for c in por_email.get(_email(sombra), [])})
        if _telefono(sombra):
            candidatas.update({c.id: c for c in por_tel.get(_telefono(sombra), [])})
        if _clave_nombre(sombra):
            candidatas.update({c.id: c for c in por_nombre.get(_clave_nombre(sombra), [])})
        fuertes, dudosas, vinculos = [], [], []
        for c in candidatas.values():
            r = comparar(sombra, c)
            if r is None:
                continue
            {"fuerte": fuertes, "dudosa": dudosas, "vinculo": vinculos}[r["nivel"]].append((c, r))
        f.clienta_id = f.candidata_id = None
        tel_unico = bool(_telefono(sombra)) and tel_flowww[_telefono(sombra)] == 1 \
            and len(por_tel.get(_telefono(sombra), [])) == 1
        if len(fuertes) == 1 and not dudosas:
            c, r = fuertes[0]
            f.estado, f.clienta_id, f.motivo = "vinculada", c.id, "; ".join(r["motivos"])
        elif fuertes or dudosas:
            c, r = (fuertes + dudosas)[0]
            # Teléfono que solo tiene una persona a cada lado y mismo nombre y apellido: es ella
            if (len(dudosas) == 1 and not fuertes and tel_unico
                    and "mismo teléfono" in r["motivos"] and "mismo nombre y primer apellido" in r["motivos"]):
                f.estado, f.clienta_id, f.motivo = "vinculada", c.id, "teléfono único y mismo nombre y primer apellido"
            else:
                f.estado, f.candidata_id = "dudosa", c.id
                f.motivo = ("varias candidatas: " if len(fuertes) + len(dudosas) > 1 else "") + "; ".join(r["motivos"])
        elif vinculos:
            c, r = vinculos[0]
            f.estado, f.candidata_id = "sin_vincular", c.id
            f.motivo = "misma persona de contacto, otra persona (posible familiar): " + "; ".join(r["motivos"])
        else:
            f.estado, f.motivo = "sin_vincular", "sin coincidencia"
        cuenta[f.estado] += 1
    return {"vinculadas": cuenta["vinculada"], "dudosas": cuenta["dudosa"], "sin_vincular": cuenta["sin_vincular"]}


# --- Totales -----------------------------------------------------------------------------------

def _dias_laborables(s: Session) -> set[int]:
    """Días de la semana (0=lunes) en que Flowww vende de verdad: al menos el 2 % de los tickets (febrero-diciembre 2022)."""
    filas = s.execute(select(FlowwwLinea.fecha, FlowwwLinea.ticket).where(
        FlowwwLinea.fecha >= date(2022, 2, 1), FlowwwLinea.fecha < date(2023, 1, 1))).all()
    cuenta: dict[int, set] = defaultdict(set)
    for fecha, ticket in filas:
        if fecha:
            cuenta[fecha.weekday()].add(ticket)
    total = sum(len(v) for v in cuenta.values()) or 1
    dias = {d for d, v in cuenta.items() if len(v) / total >= 0.02}
    return dias or {0, 1, 2, 3, 4, 5}


def repartir_enero_2022(s: Session) -> list[dict]:
    """El importe de enero de 2022 (serie anual) repartido a partes iguales entre sus días laborables.
    El total del mes se conserva al céntimo (el resto va a los primeros días)."""
    fila = s.scalar(select(FacturacionMensual).where(
        FacturacionMensual.anio == 2022, FacturacionMensual.mes == 1, FacturacionMensual.fiscal.is_(False)))
    if fila is None or fila.importe is None:
        return []
    laborables = _dias_laborables(s)
    dias, d = [], date(2022, 1, 1)
    while d.month == 1:
        if d.weekday() in laborables:
            dias.append(d)
        d += timedelta(days=1)
    centimos = int((Decimal(fila.importe) * 100).to_integral_value())
    base, resto = divmod(centimos, len(dias))
    return [{"fecha": dia.isoformat(), "importe": float(Decimal(base + (1 if i < resto else 0)) / 100)}
            for i, dia in enumerate(dias)]


def resumen(s: Session) -> dict:
    """Por año: serie mensual válida (sin «fiscal») frente a los tickets de Flowww, y los tickets únicos."""
    serie: dict[int, Decimal] = defaultdict(Decimal)
    fiscal_anios: set[int] = set()
    fiscal_importe: dict[int, Decimal] = defaultdict(Decimal)
    for f in s.scalars(select(FacturacionMensual)):
        if f.fiscal:
            fiscal_anios.add(f.anio)
            fiscal_importe[f.anio] += Decimal(f.importe or 0)  # solo para contrastar: no entra en la serie
        elif f.importe is not None:
            serie[f.anio] += Decimal(f.importe)
    anio = func.extract("year", FlowwwLinea.fecha)
    tickets = {int(a): (Decimal(t or 0), int(n)) for a, t, n in s.execute(
        select(anio, func.sum(FlowwwLinea.total), func.count(func.distinct(FlowwwLinea.ticket)))
        .where(FlowwwLinea.fecha.is_not(None)).group_by(anio))}
    filas = []
    for a in sorted(set(serie) | set(tickets) | fiscal_anios):
        t_imp, t_n = tickets.get(a, (None, None))
        s_imp = serie.get(a)
        filas.append({
            "anio": a,
            "serie": float(s_imp) if s_imp is not None else None,
            "tickets_importe": float(t_imp) if t_imp is not None else None,
            "tickets": t_n,
            "diferencia": round(float(t_imp - s_imp), 2) if t_imp is not None and s_imp is not None else None,
            "solo_fiscal": a in fiscal_anios and a not in serie,
            "fiscal_no_usada": float(fiscal_importe[a]) if a in fiscal_anios else None})
    estados = dict(s.execute(select(FlowwwClienta.estado, func.count()).group_by(FlowwwClienta.estado)).all())
    return {"anios": filas, "clientas": estados,
            "enero_2022_repartido": sum(d["importe"] for d in repartir_enero_2022(s))}


def historial_de(s: Session, clienta_id: int) -> dict:
    """Lo que Flowww sabe de una ficha de OlivIA (solo las vinculadas con seguridad)."""
    ids = [i for (i,) in s.execute(select(FlowwwClienta.id_flowww).where(
        FlowwwClienta.clienta_id == clienta_id, FlowwwClienta.estado == "vinculada"))]
    if not ids:
        return {"vinculada": False}
    anio = func.extract("year", FlowwwLinea.fecha)
    por_anio = [{"anio": int(a), "total": float(t), "tickets": n} for a, t, n in s.execute(
        select(anio, func.sum(FlowwwLinea.total), func.count(func.distinct(FlowwwLinea.ticket)))
        .where(FlowwwLinea.id_flowww.in_(ids), FlowwwLinea.fecha.is_not(None)).group_by(anio).order_by(anio))]
    top = [{"producto": p, "familia": fam, "veces": n, "total": float(t)} for p, fam, n, t in s.execute(
        select(FlowwwLinea.producto, FlowwwLinea.familia, func.count(), func.sum(FlowwwLinea.total))
        .where(FlowwwLinea.id_flowww.in_(ids)).group_by(FlowwwLinea.producto, FlowwwLinea.familia)
        .order_by(func.count().desc()).limit(15))]
    ultima = s.scalar(select(func.max(FlowwwLinea.fecha)).where(FlowwwLinea.id_flowww.in_(ids)))
    notas = [n for (n,) in s.execute(select(FlowwwClienta.notas).where(FlowwwClienta.id_flowww.in_(ids))) if n]
    return {"vinculada": True, "ids_flowww": ids, "por_anio": por_anio, "servicios": top,
            "ultima_visita": ultima.isoformat() if ultima else None, "notas": notas}


# --- API (solo administración) -----------------------------------------------------------------

def _leer_paquete(datos: bytes) -> dict:
    if datos[:2] == b"\x1f\x8b":
        datos = gzip.decompress(datos)
    paquete = json.loads(datos)
    if not isinstance(paquete, dict) or paquete.get("formato") != "flowww-1":
        raise ValueError("No es un paquete de Flowww (genéralo con scripts/flowww_empaquetar.py)")
    return paquete


def _en_segundo_plano(n: Nucleo, ruta: str, quien_importa: str) -> None:
    import os
    with n.sesiones() as s:
        reg = Sincronizacion(tipo="flowww", resumen={})
        s.add(reg)
        s.commit()
        rid = reg.id
    try:
        with open(ruta, "rb") as f:
            paquete = _leer_paquete(f.read())
        with n.sesiones() as s:
            cifras = cargar(s, paquete)
        with n.sesiones() as s:
            r = s.get(Sincronizacion, rid)
            r.ok, r.resumen, r.fin, r.elementos = True, cifras, ahora(), cifras["lineas"]
            s.commit()
        log.info("%s importó el histórico de Flowww: %s", quien_importa, cifras)
    except Exception as e:  # noqa: BLE001
        log.exception("Falló la importación de Flowww")
        with n.sesiones() as s:
            r = s.get(Sincronizacion, rid)
            r.error, r.fin = f"{type(e).__name__}: {e}"[:500], ahora()
            s.commit()
    finally:
        os.unlink(ruta)
        _en_marcha.release()


@router.post("/importar/flowww", status_code=202)
async def importar_flowww(archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                          n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Sube el paquete de Flowww. Se importa en segundo plano; el avance, en GET /importar/flowww."""
    import tempfile
    if not _en_marcha.acquire(blocking=False):
        raise HTTPException(409, "Ya hay una importación de Flowww en marcha")
    tmp = tempfile.NamedTemporaryFile(prefix="flowww-", suffix=".json", delete=False)
    try:
        with tmp:
            total = 0
            while bloque := await archivo.read(4 * 1024 * 1024):
                total += len(bloque)
                if total > MAX_PAQUETE:
                    raise HTTPException(413, "El paquete pasa de 80 MB")
                tmp.write(bloque)
    except BaseException:
        _en_marcha.release()
        import os
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    threading.Thread(target=_en_segundo_plano, args=(n, tmp.name, q.nombre), daemon=True).start()
    return {"aceptado": True, "mb": round(total / 1024 / 1024, 1)}


@router.get("/importar/flowww")
def estado_flowww(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    filas = s.scalars(select(Sincronizacion).where(Sincronizacion.tipo == "flowww")
                      .order_by(Sincronizacion.id.desc()).limit(5))
    return [{"inicio": r.inicio.isoformat(), "fin": r.fin.isoformat() if r.fin else None, "ok": r.ok,
             "error": r.error or None, "resumen": r.resumen or {}} for r in filas]


@router.get("/flowww/resumen")
def resumen_flowww(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    return resumen(s)


@router.get("/flowww/enero-2022")
def enero_2022(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    return repartir_enero_2022(s)


def _nombre(f: FlowwwClienta | Clienta) -> str:
    return " ".join(p for p in (f.nombre, f.apellido1, f.apellido2) if p)


@router.get("/flowww/revision")
def cola_revision(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> list[dict]:
    """Coincidencias dudosas y posibles familiares, con las dos fichas lado a lado. Sin móvil ni email completos."""
    filas = s.scalars(select(FlowwwClienta).where(
        FlowwwClienta.manual.is_(False), FlowwwClienta.candidata_id.is_not(None))
        .order_by(FlowwwClienta.estado, FlowwwClienta.facturacion_total.desc().nulls_last()).limit(500))
    salida = []
    for f in filas:
        c = s.get(Clienta, f.candidata_id)
        if c is None:
            continue
        salida.append({"id_flowww": f.id_flowww, "estado": f.estado, "motivo": f.motivo,
                       "flowww": {"nombre": _nombre(f), "nacimiento": f.fecha_nacimiento.isoformat() if f.fecha_nacimiento else None,
                                  "facturacion": float(f.facturacion_total) if f.facturacion_total is not None else None},
                       "olivia": {"id": c.id, "nombre": _nombre(c),
                                  "nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else None}})
    return salida


class Decision(BaseModel):
    accion: str  # vincular | no_es_la_misma


@router.post("/flowww/revision/{id_flowww}")
def decidir(id_flowww: int, d: Decision, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    f = s.get(FlowwwClienta, id_flowww)
    if f is None:
        raise HTTPException(404, "No existe esa clienta de Flowww")
    if d.accion == "vincular":
        if f.candidata_id is None and f.clienta_id is None:
            raise HTTPException(400, "No hay ficha candidata")
        f.clienta_id = f.clienta_id or f.candidata_id
        f.estado, f.motivo = "vinculada", "confirmada por el equipo"
    elif d.accion == "no_es_la_misma":
        f.clienta_id, f.estado, f.motivo = None, "sin_vincular", "descartada por el equipo"
    else:
        raise HTTPException(400, "Acción desconocida")
    f.candidata_id, f.manual, f.revisada_por, f.revisada_en = None, True, q.nombre, ahora()
    s.commit()
    return {"ok": True, "estado": f.estado}


@router.get("/flowww/clientas/{clienta_id}/historial")
def historial(clienta_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    return historial_de(s, clienta_id)
