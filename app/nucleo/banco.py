"""Extracto del banco ↔ facturas de proveedores (solo administración).

Se sube el fichero que descarga la banca online (Excel o CSV; el de Santander trae «Fecha Operación», «Concepto»,
«Importe», «Saldo»…). OlivIA guarda los movimientos sin duplicarlos, deja aparte lo que no necesita factura
(ingresos del TPV, nóminas, Seguridad Social, impuestos) y empareja cada cargo con una factura confirmada por importe
exacto, fecha y nombre del proveedor. Lo que queda sin factura se ve en una lista: así no se escapa nada.
Control interno, no contabilidad oficial: no toca Caja ni el stock.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, sesion, solo_admin, permiso
from .beneficio import CATEGORIAS
from .facturas import _norm
from .proveedores import agregar_alias, alias_map, buscar as buscar_proveedor
from .modelos import FacturaProveedor, MovimientoBanco, Profesional, Proveedor, ReglaBanco

router = APIRouter(prefix="/api/v1/banco", tags=["banco"])

MAX_EXTRACTO = 5 * 1024 * 1024
MAX_FILAS = 20000
CENTIMO = Decimal("0.01")
# Una factura se paga desde unos días antes (cobro anticipado) hasta ~3 meses después de su fecha
VENTANA_ANTES, VENTANA_DESPUES = 7, 100
RUIDO = {"sl", "slu", "sa", "sociedad", "limitada", "anonima", "s", "l", "u", "a", "de", "del", "la", "el", "los", "las", "y",
         "e", "europe", "ireland", "spain", "espana", "servicios", "internet", "compra", "recibo", "tarjeta", "comision", "the"}


# --- Lectura del fichero -------------------------------------------------------------

def _importe(v) -> Decimal | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(v)).quantize(CENTIMO, rounding=ROUND_HALF_UP)
    t = str(v).replace("EUR", "").replace("€", "").replace(" ", "").replace("\xa0", "")
    if "," in t:  # 1.133,50 (formato español)
        t = t.replace(".", "").replace(",", ".")
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    return d.quantize(CENTIMO, rounding=ROUND_HALF_UP) if d.is_finite() else None


def _fecha(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v or "").strip()[:10]
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            continue
    return None


def _filas_fichero(nombre: str, datos: bytes) -> list[list]:
    if nombre.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        try:
            hoja = load_workbook(io.BytesIO(datos), data_only=True).worksheets[0]
            return [list(f) for f in hoja.iter_rows(values_only=True, max_row=MAX_FILAS + 50)]
        except Exception as e:  # fichero estropeado o no es un Excel
            raise HTTPException(400, "No puedo abrir ese Excel. ¿Es el extracto tal como lo descarga el banco?") from e
    if nombre.lower().endswith((".xls",)):
        raise HTTPException(400, "El formato .xls antiguo no se puede leer: ábrelo y guárdalo como .xlsx o .csv, o descarga el .xlsx.")
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = datos.decode("latin-1")
    muestra = texto[:4096]
    sep = ";" if muestra.count(";") >= muestra.count(",") else ","
    return [list(f) for f in csv.reader(io.StringIO(texto), delimiter=sep)]


def leer_extracto(nombre: str, datos: bytes) -> list[dict]:
    """Devuelve los movimientos del fichero. Busca la fila de títulos (el banco pone el saldo y la cuenta encima)."""
    filas = _filas_fichero(nombre, datos)
    cab, col = None, {}
    for i, f in enumerate(filas[:60]):
        nombres = [_norm(str(c)) if c is not None else "" for c in f]
        if any(n.startswith("fecha operacion") or n == "fecha" for n in nombres) and "importe" in nombres:
            cab = i
            for j, n in enumerate(nombres):
                if n.startswith("fecha operacion") or (n == "fecha" and "fecha" not in col):
                    col.setdefault("fecha", j)
                elif n.startswith("fecha valor"):
                    col["valor"] = j
                elif n in ("concepto", "descripcion") and "concepto" not in col:
                    col["concepto"] = j
                elif n == "importe" and "importe" not in col:
                    col["importe"] = j
                elif n == "saldo" and "saldo" not in col:
                    col["saldo"] = j
                elif n.startswith("numero de documento") or n == "documento":
                    col["doc"] = j
                elif n.startswith("informacion adicional"):
                    col["extra"] = j
            break
    if cab is None or not {"fecha", "concepto", "importe"} <= set(col):
        raise HTTPException(400, "No reconozco el extracto: necesito las columnas «Fecha Operación», «Concepto» e «Importe». "
                                 "Descárgalo de la banca online en Excel o CSV.")
    def celda(f, k):
        j = col.get(k)
        return f[j] if j is not None and j < len(f) else None

    salida = []
    for f in filas[cab + 1:cab + 1 + MAX_FILAS]:
        fecha, importe = _fecha(celda(f, "fecha")), _importe(celda(f, "importe"))
        if fecha is None or importe is None:
            continue
        concepto = re.sub(r"\s+", " ", str(celda(f, "concepto") or "")).strip()[:500]
        extra = re.sub(r"\s+", " ", str(celda(f, "extra") or "")).strip()
        saldo = _importe(celda(f, "saldo"))
        doc = str(celda(f, "doc") or "").strip()
        huella = hashlib.sha1("|".join([fecha.isoformat(), str(_fecha(celda(f, "valor"))), concepto, str(importe), str(saldo), doc]).encode()).hexdigest()
        salida.append({"fecha": fecha, "fecha_valor": _fecha(celda(f, "valor")), "concepto": concepto, "importe": importe,
                       "saldo": saldo, "huella": huella, "extra": extra})
    return salida


# --- Clasificación ---------------------------------------------------------------------

def contraparte_de(concepto: str) -> str:
    """Quién cobra: el nombre que va dentro del concepto del banco."""
    for patron in (r"^Compra (?:Internet En )?(.+?),\s", r"^Recibo (.+?)(?:,\s*Concepto|\.?\s*N[ºo°] Recibo|\.\s|$)",
                   r"^Transferencia (?:Inmediata )?A Favor De (.+?)(?:,|\s+Concepto|$)", r"^Pago Movil En (.+?),",
                   r"^Transferencia De (.+?)(?:,|\s+Concepto|$)"):
        m = re.match(patron, concepto, re.I)
        if m:
            return m.group(1).strip()[:200]
    return concepto[:60]


def _tokens(texto: str) -> set[str]:
    return {t for t in _norm(texto).split() if len(t) >= 3 and t not in RUIDO and not t.isdigit()}


def _clave(contraparte: str) -> str:
    """Clave de una contraparte para recordar reglas: sin números sueltos (el banco añade códigos de tienda y de tarjeta)."""
    return " ".join(w for w in _norm(contraparte).split() if not any(ch.isdigit() for ch in w))[:200]


def _es_persona_del_equipo(contraparte: str, nombres: list[set[str]]) -> bool:
    t = _tokens(contraparte)
    return any(len(n) >= 2 and len(t & n) >= 2 for n in nombres)  # nombre y algún apellido


def clasificar(concepto: str, importe: Decimal, nombres_equipo: list[set[str]]) -> tuple[str, str, str]:
    """(clase, estado, categoría). Solo marca «sin factura» lo que de verdad no la tiene."""
    c = _norm(concepto)
    if importe > 0:
        return ("tpv" if c.startswith("liquidacion") else "ingreso"), "no_aplica", ""
    if re.search(r"\btgss\b|tesoreria general", c):
        return "seguridad_social", "sin_factura", "personal"
    if re.search(r"autoliquidacion|retenciones e ing|irpf|\baeat\b|\ba e a t\b|hacienda|agencia tributaria", c):
        return "hacienda", "sin_factura", "impuestos"
    if re.search(r"cobro tarifa plana|comision(es)? de mantenimiento|cuota de mantenimiento", c):
        return "comision", "sin_factura", "banco"
    cp = contraparte_de(concepto)
    if c.startswith("transferencia") and _es_persona_del_equipo(cp, nombres_equipo):
        return "nomina", "sin_factura", "personal"
    return "proveedor", "pendiente", ""


# --- Emparejado ------------------------------------------------------------------------

def parecido(proveedor: str, texto: str) -> float:
    """0..1: qué parte del nombre del proveedor aparece en el concepto del banco."""
    pt, tt = _tokens(proveedor), _tokens(texto)
    if not pt or not tt:
        return 0.0
    exactos = len(pt & tt)
    parciales = sum(1 for p in pt - tt if any(len(p) >= 4 and (p in t or t in p) and len(t) >= 4 for t in tt))
    return min(1.0, (exactos + 0.7 * parciales) / len(pt))


def _en_ventana(m: MovimientoBanco, f: FacturaProveedor) -> bool:
    if f.fecha is None:
        return True
    return f.fecha - timedelta(days=VENTANA_ANTES) <= m.fecha <= f.fecha + timedelta(days=VENTANA_DESPUES)


def _libres(s: Session) -> list[FacturaProveedor]:
    """Facturas confirmadas que aún no tienen ningún cargo unido."""
    con_cargo = select(MovimientoBanco.factura_id).where(MovimientoBanco.factura_id.is_not(None))
    return list(s.scalars(select(FacturaProveedor).where(FacturaProveedor.estado == "confirmada",
                                                         FacturaProveedor.pago_caja_id.is_(None), FacturaProveedor.pago_reserva_id.is_(None),  # pagadas en efectivo: no hay cargo
                                                         FacturaProveedor.id.not_in(con_cargo))))


def _parecido_factura(f: FacturaProveedor, texto: str, alias: dict[str, list[str]]) -> float:
    """Parecido del nombre del proveedor con el concepto del banco; si el proveedor tiene alias bancarios, vale el mejor."""
    from .proveedores import clave as clave_proveedor
    mejor = parecido(f.proveedor, texto)
    for a in alias.get(clave_proveedor(f.proveedor), []):
        mejor = max(mejor, parecido(a, texto))
    return mejor


def candidatas(m: MovimientoBanco, facturas: list[FacturaProveedor], solo_importe: bool = True,
               alias: dict[str, list[str]] | None = None) -> list[tuple[float, FacturaProveedor]]:
    gasto = -m.importe
    texto = f"{m.contraparte} {m.concepto}"
    salida = []
    for f in facturas:
        if f.total is None or abs(f.total - gasto) > CENTIMO or not _en_ventana(m, f):
            continue
        salida.append((_parecido_factura(f, texto, alias or {}), f))
    salida.sort(key=lambda x: (-x[0], x[1].fecha or date.min))
    return salida


def conciliar(s: Session, solo_pendientes: bool = True) -> dict:
    """Aplica las reglas y empareja solo los cargos claros (importe exacto + nombre reconocible y único)."""
    reglas = {r.contraparte for r in s.scalars(select(ReglaBanco))}
    pendientes = list(s.scalars(select(MovimientoBanco).where(MovimientoBanco.estado == "pendiente").order_by(MovimientoBanco.fecha)))
    libres = _libres(s)
    alias = alias_map(s)
    n_reglas = n_auto = 0
    for m in pendientes:
        if _clave(m.contraparte) in reglas:
            r = s.scalar(select(ReglaBanco).where(ReglaBanco.contraparte == _clave(m.contraparte)))
            m.estado, m.categoria, m.automatico = "sin_factura", r.categoria, True
            n_reglas += 1
            continue
        cand = candidatas(m, libres, alias=alias)
        if cand and cand[0][0] >= 0.5 and (len(cand) == 1 or cand[0][0] > cand[1][0]):
            f = cand[0][1]
            m.estado, m.factura_id, m.automatico = "emparejado", f.id, True
            libres.remove(f)
            n_auto += 1
    s.commit()
    return {"emparejados": n_auto, "por_regla": n_reglas}


def conciliar_factura(s: Session, f: FacturaProveedor) -> None:
    """Al confirmar una factura nueva: si ya había un cargo esperándola, se unen."""
    if f.total is None or s.scalar(select(MovimientoBanco.id).where(MovimientoBanco.factura_id == f.id)):
        return
    pendientes = s.scalars(select(MovimientoBanco).where(MovimientoBanco.estado == "pendiente"))
    alias = alias_map(s)
    mejores = [(c[0][0], m) for m in pendientes if (c := candidatas(m, [f], alias=alias))]
    mejores.sort(key=lambda x: -x[0])
    if mejores and mejores[0][0] >= 0.5 and (len(mejores) == 1 or mejores[0][0] > mejores[1][0]):
        m = mejores[0][1]
        m.estado, m.factura_id, m.automatico = "emparejado", f.id, True
        s.commit()


# --- API -------------------------------------------------------------------------------

def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


def _mov(m: MovimientoBanco, factura: FacturaProveedor | None = None, sugerencias: list | None = None) -> dict:
    return {"id": m.id, "fecha": m.fecha.isoformat(), "concepto": m.concepto, "contraparte": m.contraparte, "importe": _f(m.importe),
            "clase": m.clase, "estado": m.estado, "automatico": m.automatico, "categoria": m.categoria,
            "categoria_nombre": CATEGORIAS.get(m.categoria, ("", ""))[0], "nota": m.nota,
            "factura": None if factura is None else {"id": factura.id, "proveedor": factura.proveedor, "numero": factura.numero,
                                                      "fecha": factura.fecha.isoformat() if factura.fecha else None, "total": _f(factura.total)},
            "sugerencias": sugerencias or []}


def _sug(f: FacturaProveedor, puntos: float) -> dict:
    return {"id": f.id, "proveedor": f.proveedor, "numero": f.numero, "fecha": f.fecha.isoformat() if f.fecha else None,
            "total": _f(f.total), "parecido": round(puntos, 2)}


def _mes(valor: str) -> tuple[date, date]:
    try:
        d = datetime.strptime(valor, "%Y-%m").date()
    except ValueError:
        raise HTTPException(400, "El mes va como 2026-12")
    return d, (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


@router.post("/importar", status_code=201)
async def importar(archivo: UploadFile = File(...), _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    datos = await archivo.read(MAX_EXTRACTO + 1)
    if len(datos) > MAX_EXTRACTO:
        raise HTTPException(413, "El fichero pesa demasiado para ser un extracto (máx. 5 MB)")
    filas = leer_extracto(archivo.filename or "", datos)
    if not filas:
        raise HTTPException(400, "El extracto no trae movimientos")
    existentes = set(s.scalars(select(MovimientoBanco.huella).where(MovimientoBanco.huella.in_([f["huella"] for f in filas]))))
    nombres = [_tokens(p.nombre) for p in s.scalars(select(Profesional))]
    reglas = {r.contraparte: r for r in s.scalars(select(ReglaBanco))}
    nuevos = 0
    cuenta = {"no_aplica": 0, "sin_factura": 0, "pendiente": 0}
    for f in filas:
        if f["huella"] in existentes:
            continue
        existentes.add(f["huella"])
        cp = contraparte_de(f["concepto"])
        clase, estado, categoria = clasificar(f["concepto"], f["importe"], nombres)
        regla = reglas.get(_clave(cp))
        if estado == "pendiente" and regla:
            estado, categoria = "sin_factura", regla.categoria
        s.add(MovimientoBanco(fecha=f["fecha"], fecha_valor=f["fecha_valor"], concepto=f["concepto"], contraparte=cp, importe=f["importe"],
                              saldo=f["saldo"], huella=f["huella"], clase=clase, estado=estado, categoria=categoria,
                              automatico=estado == "sin_factura"))
        nuevos += 1
        cuenta[estado] += 1
    s.commit()
    auto = conciliar(s)
    fechas = [f["fecha"] for f in filas]
    return {"leidos": len(filas), "nuevos": nuevos, "repetidos": len(filas) - nuevos, "emparejados": auto["emparejados"],
            "sin_factura": cuenta["sin_factura"], "ingresos": cuenta["no_aplica"], "desde": min(fechas).isoformat(),
            "hasta": max(fechas).isoformat(), "resumen": _resumen(s)}


def _resumen(s: Session) -> dict:
    filas = s.execute(select(MovimientoBanco.estado, func.count(), func.coalesce(func.sum(MovimientoBanco.importe), 0))
                      .group_by(MovimientoBanco.estado)).all()
    por = {e: {"n": n, "importe": float(i)} for e, n, i in filas}
    ini, fin = s.execute(select(func.min(MovimientoBanco.fecha), func.max(MovimientoBanco.fecha))).one()
    return {"estados": por, "desde": ini.isoformat() if ini else None, "hasta": fin.isoformat() if fin else None,
            "sin_cargo": len(_sin_cargo(s))}


def _sin_cargo(s: Session) -> list[FacturaProveedor]:
    """Facturas confirmadas dentro del periodo del extracto que no tienen cargo: ¿se pagaron? ¿por otra cuenta?"""
    ini = s.scalar(select(func.min(MovimientoBanco.fecha)))
    if ini is None:
        return []
    return sorted((f for f in _libres(s) if f.fecha is None or f.fecha >= ini - timedelta(days=VENTANA_ANTES)),
                  key=lambda f: f.fecha or date.min)


@router.get("/resumen")
def resumen(_: Quien = Depends(permiso("banco_ver")), s: Session = Depends(sesion)) -> dict:
    return _resumen(s)


@router.get("/movimientos")
def movimientos(estado: str = Query("pendiente", pattern="^(pendiente|emparejado|sin_factura|no_aplica|todos)$"),
                mes: str = "", _: Quien = Depends(permiso("banco_ver")), s: Session = Depends(sesion)) -> list[dict]:
    q = select(MovimientoBanco).order_by(MovimientoBanco.fecha.desc(), MovimientoBanco.id.desc()).limit(1000)
    if estado != "todos":
        q = q.where(MovimientoBanco.estado == estado)
    if mes:
        d, h = _mes(mes)
        q = q.where(MovimientoBanco.fecha >= d, MovimientoBanco.fecha <= h)
    lista = list(s.scalars(q))
    facturas = {f.id: f for f in s.scalars(select(FacturaProveedor).where(FacturaProveedor.id.in_([m.factura_id for m in lista if m.factura_id])))}
    libres = _libres(s) if estado in ("pendiente", "todos") else []
    alias = alias_map(s)
    return [_mov(m, facturas.get(m.factura_id),
                 [_sug(f, p) for p, f in candidatas(m, libres, alias=alias)[:5]] if m.estado == "pendiente" else None) for m in lista]


@router.get("/facturas-sin-cargo")
def facturas_sin_cargo(_: Quien = Depends(permiso("banco_ver")), s: Session = Depends(sesion)) -> list[dict]:
    return [{"id": f.id, "proveedor": f.proveedor, "numero": f.numero, "fecha": f.fecha.isoformat() if f.fecha else None,
             "total": _f(f.total)} for f in _sin_cargo(s)]


@router.get("/facturas-candidatas")
def facturas_para_elegir(q: str = "", _: Quien = Depends(permiso("banco_ver")), s: Session = Depends(sesion)) -> list[dict]:
    """Para unir a mano un cargo cuyo importe no cuadra (pagos en dos plazos, PayPal en otra moneda…)."""
    t = _norm(q)
    return [_sug(f, 0) for f in sorted(_libres(s), key=lambda f: f.fecha or date.min, reverse=True)
            if not t or t in _norm(f"{f.proveedor} {f.numero}")][:40]


def _movimiento(s: Session, mid: int) -> MovimientoBanco:
    m = s.get(MovimientoBanco, mid)
    if m is None:
        raise HTTPException(404, "Movimiento no encontrado")
    return m


class Emparejar(BaseModel):
    factura_id: int


@router.post("/movimientos/{mid}/emparejar")
def emparejar(mid: int, d: Emparejar, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    m = _movimiento(s, mid)
    f = s.get(FacturaProveedor, d.factura_id)
    if f is None or f.estado != "confirmada":
        raise HTTPException(400, "Solo se unen facturas ya confirmadas")
    if m.importe > 0:
        raise HTTPException(400, "Eso es un ingreso, no un cargo")
    m.estado, m.factura_id, m.automatico, m.categoria = "emparejado", f.id, False, ""
    # Lo que la propietaria une a mano, se aprende: si el banco lo llama distinto, queda como alias del proveedor
    aprendido = None
    prov = buscar_proveedor(s, f.proveedor)
    if prov is not None and parecido(f.proveedor, f"{m.contraparte} {m.concepto}") < 0.5:
        aprendido = agregar_alias(s, prov, m.contraparte)
    s.commit()
    return {"resumen": _resumen(s), "alias_aprendido": aprendido}


class SinFactura(BaseModel):
    categoria: str = Field("otros", pattern="^(" + "|".join(CATEGORIAS) + ")$")
    recordar: bool = False
    nota: str = Field("", max_length=300)


@router.post("/movimientos/{mid}/sin-factura")
def sin_factura(mid: int, d: SinFactura, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    m = _movimiento(s, mid)
    m.estado, m.factura_id, m.automatico, m.categoria, m.nota = "sin_factura", None, False, d.categoria, d.nota
    if d.recordar and _clave(m.contraparte):
        clave = _clave(m.contraparte)
        r = s.scalar(select(ReglaBanco).where(ReglaBanco.contraparte == clave))
        if r is None:
            s.add(ReglaBanco(contraparte=clave, categoria=d.categoria, nota=d.nota))
        else:
            r.categoria = d.categoria
        s.flush()
        for otro in s.scalars(select(MovimientoBanco).where(MovimientoBanco.estado == "pendiente", MovimientoBanco.importe < 0)):
            if _clave(otro.contraparte) == clave:
                otro.estado, otro.categoria, otro.automatico = "sin_factura", d.categoria, True
    s.commit()
    return {"resumen": _resumen(s)}


@router.post("/movimientos/{mid}/deshacer")
def deshacer(mid: int, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    m = _movimiento(s, mid)
    if m.importe > 0:
        raise HTTPException(400, "Los ingresos no se tocan")
    m.estado, m.factura_id, m.automatico, m.categoria = "pendiente", None, False, ""
    s.commit()
    return {"resumen": _resumen(s)}


@router.post("/conciliar")
def volver_a_conciliar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    return {**conciliar(s), "resumen": _resumen(s)}
