"""Escandallo: cuánto cuesta en producto cada servicio y cada producto, y quién lo dice.

Coste de un producto, por orden de fiabilidad:
  1. el de la ficha (Koibox o puesto a mano en OlivIA)  → origen «koibox» / «propio»
  2. la media ponderada de las facturas de proveedor confirmadas → «factura»
  3. una estimación de OlivIA (columna `coste_estimado`)  → «estimado» (siempre se enseña como tal)
Las estimaciones viven en columnas aparte (`Producto.coste_estimado`, `EscandalloServicio.estimado`) para que nunca
se confundan con un dato real ni las pise la copia de Koibox.

Rellenar: `escandallos.json` trae los consumibles típicos y reglas «servicio → consumo». Se casa cada servicio sin
escandallo con su regla; cada consumible se enlaza con un producto real del inventario si existe y, si no, con un
producto interno «Consumible · …» con coste estimado. Todo lo que rellena queda marcado como estimado.
"""

from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, permiso, quien, sesion
from .modelos import EscandalloServicio, FacturaProveedor, LineaFactura, Producto, Servicio

router = APIRouter(prefix="/api/v1", tags=["escandallos"])
DATOS = Path(__file__).with_name("escandallos.json")
PREFIJO = "Consumible · "
CATEGORIA_CONSUMIBLES = "Consumibles de cabina"
# Producto de venta sin ningún coste: se estima que el salón lo compra a la mitad de su precio sin IVA
FACTOR_COSTE_VENTA = Decimal("0.5")
ORIGEN_TEXTO = {"koibox": "de Koibox", "propio": "puesto en OlivIA", "factura": "media de facturas",
                "estimado": "estimado por OlivIA"}


def _num(v) -> float | None:
    return float(v) if v is not None else None


# --- Coste efectivo de un producto ---------------------------------------------------

def medias_factura(s: Session) -> dict[int, float]:
    """Coste medio ponderado (sin IVA) de lo comprado según las facturas confirmadas, por producto."""
    filas = s.execute(
        select(LineaFactura.producto_id, func.sum(LineaFactura.unidades * LineaFactura.coste_unitario),
               func.sum(LineaFactura.unidades))
        .join(FacturaProveedor, FacturaProveedor.id == LineaFactura.factura_id)
        .where(FacturaProveedor.estado == "confirmada", LineaFactura.producto_id.is_not(None),
               LineaFactura.accion != "ignorar", LineaFactura.coste_unitario.is_not(None), LineaFactura.unidades > 0)
        .group_by(LineaFactura.producto_id)).all()
    return {pid: float(total) / float(unidades) for pid, total, unidades in filas if unidades and total is not None}


def coste_de(p: Producto, medias: dict[int, float]) -> tuple[float | None, str]:
    """(coste por envase, origen). Origen vacío si no hay ningún coste."""
    if p.precio_coste is not None and p.precio_coste > 0:
        return float(p.precio_coste), "koibox" if p.koibox_id is not None else "propio"
    if medias.get(p.id):
        return round(medias[p.id], 4), "factura"
    if p.coste_estimado is not None and p.coste_estimado > 0:
        return float(p.coste_estimado), "estimado"
    return None, ""


def mapa_costes(s: Session) -> dict[int, tuple[float | None, str]]:
    medias = medias_factura(s)
    return {p.id: coste_de(p, medias) for p in s.scalars(select(Producto))}


def coste_linea(e: EscandalloServicio, costes: dict[int, tuple[float | None, str]]) -> tuple[float, str]:
    valor, origen = costes.get(e.producto_id) or coste_de(e.producto, {})
    return round(float(e.cantidad or 0) * (valor or 0), 4), origen


# --- Reglas ----------------------------------------------------------------------------

def _palabras(nombre: str) -> list[str]:
    sin = unicodedata.normalize("NFD", (nombre or "").lower())
    sin = "".join(c for c in sin if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", sin)


def casa(palabras: list[str], claves: list[str]) -> bool:
    """Todas las claves deben aparecer: «x» como inicio de palabra, «x$» como palabra entera, «a b» como palabras seguidas."""
    for c in claves:
        if " " in c:
            t = c.split()
            ok = any(palabras[i:i + len(t)] == t for i in range(len(palabras) - len(t) + 1))
        elif c.endswith("$"):
            ok = c[:-1] in palabras
        else:
            ok = any(p.startswith(c) for p in palabras)
        if not ok:
            return False
    return True


def cargar_datos() -> dict:
    return json.loads(DATOS.read_text(encoding="utf-8"))


def regla_para(nombre: str, reglas: list[dict]) -> dict | None:
    palabras = _palabras(nombre)
    return next((r for r in reglas if casa(palabras, r["claves"])), None)


def _producto_real(consumible: dict, productos: list[tuple[Producto, list[str]]]) -> Producto | None:
    """Producto del inventario que corresponde a un consumible (solo los que traen palabras clave)."""
    ref = consumible.get("producto")
    if not ref:
        return None
    for p, palabras in productos:
        if not p.nombre.startswith(PREFIJO) and any(casa(palabras, k) for k in ref["claves"]):
            return p
    return None


def _nombre_consumible(c: dict) -> str:
    return f"{PREFIJO}{c['nombre']} ({c['unidad']})"[:200]


def _fraccion(c: dict, p: Producto) -> float:
    """Parte de un envase que es una unidad del consumible."""
    ref = c["producto"]
    if ref.get("por_unidad") and p.unidades_por_envase:
        return 1 / p.unidades_por_envase
    return float(ref.get("fraccion") or 1)


def _propuesta_servicio(x: Servicio, regla: dict, datos: dict, productos, internos: dict[str, Producto],
                        costes) -> list[dict]:
    """Líneas que se pondrían a un servicio (sin tocar la base de datos)."""
    por_id: dict[str, float] = {}
    for cid, cantidad in regla["lineas"]:
        if cantidad > 0:
            por_id[cid] = por_id.get(cid, 0) + cantidad
    lineas = []
    for cid, cantidad in por_id.items():
        c = datos["consumibles"][cid]
        real = _producto_real(c, productos)
        if real is not None:
            fr = _fraccion(c, real)
            valor, origen = costes.get(real.id, (None, ""))
            # Sin ningún coste en el producto real, el de la estimación del consumible va a su envase
            coste_envase = valor if valor is not None else c["coste"] / fr
            origen = origen or "estimado"
            lineas.append({"consumible": cid, "producto": real, "producto_nuevo": False, "nombre": real.nombre,
                           "cantidad": round(cantidad * fr, 3), "coste": round(cantidad * fr * coste_envase, 2),
                           "origen": origen, "coste_envase_estimado": None if valor is not None else c["coste"] / fr})
        else:
            existente = internos.get(_nombre_consumible(c))
            valor, origen = costes.get(existente.id, (None, "")) if existente else (None, "")
            coste_u = valor if valor is not None else c["coste"]
            lineas.append({"consumible": cid, "producto": existente, "producto_nuevo": existente is None,
                           "nombre": _nombre_consumible(c), "cantidad": round(cantidad, 3),
                           "coste": round(cantidad * coste_u, 2), "origen": origen or "estimado",
                           "coste_envase_estimado": c["coste"] if existente is None else None})
    return lineas


def rellenar(s: Session, aplicar: bool) -> dict:
    datos = cargar_datos()
    reglas = datos["reglas"]
    costes = mapa_costes(s)
    todos = list(s.scalars(select(Producto).where(Producto.activo.is_(True))))
    productos = [(p, _palabras(p.nombre)) for p in todos]
    internos = {p.nombre: p for p in s.scalars(select(Producto).where(Producto.nombre.like(f"{PREFIJO}%")))}
    servicios = list(s.scalars(select(Servicio).options(selectinload(Servicio.escandallo))
                               .where(Servicio.activo.is_(True)).order_by(Servicio.nombre)))
    hechos, sin_regla, sin_consumo, ya_tenian = [], [], [], 0
    for x in servicios:
        if x.escandallo:
            ya_tenian += 1
            continue
        regla = regla_para(x.nombre, reglas)
        if regla is None:
            sin_regla.append({"id": x.id, "nombre": x.nombre, "precio": float(x.precio or 0)})
            continue
        if not regla["lineas"]:
            sin_consumo.append({"id": x.id, "nombre": x.nombre, "motivo": regla["nota"]})
            continue
        lineas = _propuesta_servicio(x, regla, datos, productos, internos, costes)
        coste = round(sum(l["coste"] for l in lineas), 2)
        precio = float(x.precio or 0)
        hechos.append({"id": x.id, "nombre": x.nombre, "precio": precio, "grupo": regla["grupo"], "nota": regla["nota"],
                       "coste": coste, "margen_pct": round((precio - coste) / precio * 100, 1) if precio else None,
                       "lineas": [{"producto": l["nombre"], "cantidad": l["cantidad"], "coste": l["coste"],
                                   "producto_nuevo": l["producto_nuevo"], "origen": l["origen"]} for l in lineas]})
        if not aplicar:
            continue
        for l in lineas:
            p = l["producto"]
            if p is None:  # consumible interno: se crea una vez y lo comparten todos los servicios
                c = datos["consumibles"][l["consumible"]]
                p = Producto(nombre=_nombre_consumible(c), categoria=CATEGORIA_CONSUMIBLES, uso_interno=True, activo=True,
                             precio=Decimal("0"), coste_estimado=Decimal(str(c["coste"])),
                             detalle="Consumo estimado por OlivIA para el escandallo. Cuando tengas el precio real, "
                                     "pon el coste de verdad o sube la factura del proveedor.")
                s.add(p)
                s.flush()
                internos[p.nombre] = p
                costes[p.id] = (c["coste"], "estimado")
            elif l["coste_envase_estimado"] is not None and p.id in costes and costes[p.id][0] is None:
                p.coste_estimado = Decimal(str(round(l["coste_envase_estimado"], 4)))
                costes[p.id] = (float(p.coste_estimado), "estimado")
            x.escandallo.append(EscandalloServicio(producto_id=p.id, cantidad=Decimal(str(l["cantidad"])), estimado=True))
    ventas = _costes_de_venta(s, todos, costes, aplicar)
    if aplicar:
        s.commit()
    nuevos = {l["producto"] for h in hechos for l in h["lineas"] if l["producto_nuevo"]}
    return {"aplicado": aplicar, "servicios": len(hechos), "ya_tenian": ya_tenian, "productos_nuevos": len(nuevos),
            "cambios": hechos, "sin_regla": sin_regla, "sin_consumo_propio": sin_consumo,
            "productos_con_coste_estimado": ventas,
            "nota": "Todo lo que rellena OlivIA queda marcado como estimado: revisa las cantidades y los costes."}


def _costes_de_venta(s: Session, todos: list[Producto], costes, aplicar: bool) -> list[dict]:
    """Productos de venta sin ningún coste: se les pone una estimación (50 % del precio sin IVA) marcada como tal."""
    salida = []
    for p in todos:
        if p.uso_interno or p.nombre.startswith(PREFIJO) or "varios" in p.nombre.lower():
            continue
        if costes.get(p.id, (None, ""))[0] is not None or not p.precio or p.precio <= 0:
            continue
        neto = p.precio / (1 + (p.iva if p.iva is not None else Decimal("21")) / 100)
        est = (neto * FACTOR_COSTE_VENTA).quantize(Decimal("0.01"))
        salida.append({"id": p.id, "nombre": p.nombre, "precio": float(p.precio), "coste_estimado": float(est)})
        if aplicar:
            p.coste_estimado = est
            costes[p.id] = (float(est), "estimado")
    return salida


@router.post("/catalogo/escandallos/rellenar")
def rellenar_escandallos(aplicar: bool = False, _: Quien = Depends(permiso("catalogo_editar")),
                         s: Session = Depends(sesion)) -> dict:
    """Rellena el escandallo de los servicios que no lo tienen y pone un coste estimado a los productos de venta sin
    coste. Nunca toca un escandallo ya hecho ni un coste real. Sin aplicar=true solo enseña qué haría."""
    return rellenar(s, aplicar)


# --- Escandallo de un producto -----------------------------------------------------------

@router.get("/productos/{producto_id}/escandallo")
def escandallo_producto(producto_id: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    p = s.get(Producto, producto_id)
    if p is None:
        raise HTTPException(404, "No existe")
    medias = medias_factura(s)
    valor, origen = coste_de(p, medias)
    iva = float(p.iva) if p.iva is not None else 21.0
    precio = float(p.precio or 0)
    neto = precio / (1 + iva / 100) if precio else 0.0
    beneficio = round(neto - valor, 2) if valor is not None and neto else None
    ultima = s.execute(
        select(FacturaProveedor.fecha, FacturaProveedor.proveedor, LineaFactura.coste_unitario, LineaFactura.unidades)
        .join(FacturaProveedor, FacturaProveedor.id == LineaFactura.factura_id)
        .where(FacturaProveedor.estado == "confirmada", LineaFactura.producto_id == p.id,
               LineaFactura.accion != "ignorar", LineaFactura.coste_unitario.is_not(None))
        .order_by(FacturaProveedor.fecha.desc().nulls_last(), FacturaProveedor.id.desc()).limit(1)).first()
    real = float(p.precio_coste) if p.precio_coste is not None and p.precio_coste > 0 else None
    aviso = None
    if real and medias.get(p.id) and abs(medias[p.id] - real) / real > 0.1:
        aviso = (f"El coste de la ficha ({real:.2f} €) y el medio de las facturas ({medias[p.id]:.2f} €) "
                 f"se separan más de un 10 %: revisa cuál es el bueno.")
    servicios = []
    filas = s.execute(select(Servicio.id, Servicio.nombre, Servicio.precio, EscandalloServicio.cantidad, EscandalloServicio.estimado)
                      .join(EscandalloServicio, EscandalloServicio.servicio_id == Servicio.id)
                      .where(EscandalloServicio.producto_id == p.id).order_by(Servicio.nombre)).all()
    for sid, nombre, precio_s, cantidad, estimado in filas:
        c = round(float(cantidad) * (valor or 0), 2)
        servicios.append({"id": sid, "nombre": nombre, "cantidad": float(cantidad), "coste": c, "estimado": estimado,
                          "pct_precio": round(c / float(precio_s) * 100, 1) if precio_s else None})
    n = p.unidades_por_envase
    return {"id": p.id, "nombre": p.nombre, "uso_interno": p.uso_interno, "precio": precio, "iva": iva,
            "precio_sin_iva": round(neto, 2), "coste": valor, "origen": origen, "origen_texto": ORIGEN_TEXTO.get(origen, ""),
            "estimado": origen == "estimado", "coste_ficha": real, "coste_estimado": _num(p.coste_estimado),
            "coste_facturas": round(medias[p.id], 4) if medias.get(p.id) else None,
            "ultima_factura": {"fecha": ultima[0].isoformat() if ultima[0] else None, "proveedor": ultima[1],
                               "coste": float(ultima[2]), "unidades": float(ultima[3])} if ultima else None,
            "beneficio": beneficio, "margen_pct": round(beneficio / neto * 100, 1) if beneficio is not None and neto else None,
            "unidades_por_envase": n, "coste_unidad": round(valor / n, 4) if valor is not None and n else None,
            "existencias": p.existencias, "valor_stock": round(valor * p.existencias, 2)
            if valor is not None and (p.existencias or 0) > 0 else None,
            "aviso": aviso, "servicios": servicios,
            "coste_servicios": round(sum(x["coste"] for x in servicios), 2)}
