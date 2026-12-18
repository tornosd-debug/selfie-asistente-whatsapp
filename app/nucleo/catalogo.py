"""Catálogo como en Koibox: servicios (con categoría, precio, duración, profesionales y cabinas) y productos
con su stock.

Mientras Koibox siga activo, lo que viene de allí (koibox_id) se cambia en Koibox y aquí se copia cada noche;
los productos propios de OlivIA se crean aquí y llevan su stock con movimientos (entrada, salida, recuento).
"""

from __future__ import annotations

from decimal import Decimal

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, quien, sesion, solo_admin
from .modelos import Categoria, MovimientoStock, Producto, Servicio, ServicioCombinado

router = APIRouter(prefix="/api/v1", tags=["catalogo"])
TIPOS_MOVIMIENTO = ("entrada", "salida", "recuento")


def _num(v) -> float | None:
    return float(v) if v is not None else None


# --- Servicios ---------------------------------------------------------------

def _servicio(s: Servicio) -> dict:
    return {"id": s.id, "koibox_id": s.koibox_id, "nombre": s.nombre, "detalle": s.detalle,
            "categoria": s.categoria.nombre if s.categoria else "Sin categoría",
            "categoria_id": s.categoria_id,
            "color": s.categoria.color if s.categoria else "",
            "precio": float(s.precio or 0), "duracion_min": s.duracion_min, "activo": s.activo,
            "online": s.online, "descuento_online": s.descuento_online,
            "profesionales": sorted(p.nombre for p in s.profesionales if p.activa),
            "recursos": sorted(r.nombre for r in s.recursos)}


@router.get("/catalogo/servicios")
def servicios(activos: bool = True, s: Session = Depends(sesion)) -> dict:
    """Servicios por categoría (como la pantalla de servicios de Koibox) y los combinados con sus pasos."""
    q = select(Servicio).options(selectinload(Servicio.categoria), selectinload(Servicio.profesionales),
                                 selectinload(Servicio.recursos)).order_by(Servicio.nombre)
    if activos:
        q = q.where(Servicio.activo.is_(True))
    por_categoria: dict[str, list[dict]] = {}
    for x in s.scalars(q):
        d = _servicio(x)
        por_categoria.setdefault(d["categoria"], []).append(d)
    nombres = {x.id: x.nombre for x in s.scalars(select(Servicio))}
    combinados = []
    for c in s.scalars(select(ServicioCombinado).options(selectinload(ServicioCombinado.pasos))
                       .order_by(ServicioCombinado.nombre)):
        if activos and not c.activo:
            continue
        combinados.append({"id": c.id, "nombre": c.nombre, "activo": c.activo, "online": c.online, "pasos": [
            {"tipo": p.tipo, "servicio": nombres.get(p.servicio_id) if p.servicio_id else None,
             "duracion_min": p.duracion_min} for p in c.pasos]})
    return {"categorias": [{"nombre": k, "id": v[0]["categoria_id"], "color": v[0]["color"], "servicios": v}
                           for k, v in sorted(por_categoria.items())],
            "combinados": combinados}


# --- Familias (categorías) y su color en la agenda -----------------------------------

COLOR = re.compile(r"^(#[0-9a-fA-F]{6})?$")


def _categoria(c: Categoria, n: int = 0) -> dict:
    return {"id": c.id, "koibox_id": c.koibox_id, "nombre": c.nombre, "activa": c.activa, "color": c.color,
            "servicios": n}


@router.get("/categorias")
def categorias(s: Session = Depends(sesion)) -> list[dict]:
    cuentas: dict[int, int] = {}
    for sid in s.scalars(select(Servicio.categoria_id).where(Servicio.activo.is_(True))):
        if sid:
            cuentas[sid] = cuentas.get(sid, 0) + 1
    return [_categoria(c, cuentas.get(c.id, 0)) for c in s.scalars(select(Categoria).order_by(Categoria.nombre))]


class DatosCategoria(BaseModel):
    color: str = Field(max_length=20)


@router.patch("/categorias/{categoria_id}")
def cambiar_categoria(categoria_id: int, d: DatosCategoria, _: Quien = Depends(solo_admin),
                      s: Session = Depends(sesion)) -> dict:
    """El color de la familia, con el que se pintan sus citas en la agenda. La copia de Koibox no lo toca."""
    c = s.get(Categoria, categoria_id)
    if c is None:
        raise HTTPException(404, "No existe")
    if not COLOR.match(d.color.strip()):
        raise HTTPException(400, "Color no válido (usa #rrggbb)")
    c.color = d.color.strip().lower()
    s.commit()
    return _categoria(c)


# --- Productos ---------------------------------------------------------------

def _producto(p: Producto) -> dict:
    bajo = p.existencias is not None and p.stock_minimo is not None and p.existencias <= p.stock_minimo
    margen = None
    if p.precio_coste is not None and p.precio:
        margen = round(float((p.precio - p.precio_coste) / p.precio * 100), 1)
    return {"id": p.id, "koibox_id": p.koibox_id, "de_koibox": p.koibox_id is not None, "nombre": p.nombre,
            "referencia": p.referencia, "codigo_barras": p.codigo_barras, "categoria": p.categoria,
            "proveedor": p.proveedor, "detalle": p.detalle, "precio": float(p.precio or 0),
            "precio_coste": _num(p.precio_coste), "iva": _num(p.iva), "margen_pct": margen, "activo": p.activo,
            "uso_interno": p.uso_interno, "existencias": p.existencias, "stock_minimo": p.stock_minimo,
            "bajo_minimo": bajo}


@router.get("/productos")
def productos(buscar: str = "", bajo_minimo: bool = False, activos: bool = True,
              s: Session = Depends(sesion)) -> list[dict]:
    q = select(Producto).order_by(Producto.categoria, Producto.nombre)
    if activos:
        q = q.where(Producto.activo.is_(True))
    if buscar.strip():
        t = f"%{buscar.strip()}%"
        q = q.where(or_(Producto.nombre.ilike(t), Producto.referencia.ilike(t), Producto.codigo_barras == buscar.strip(),
                        Producto.proveedor.ilike(t), Producto.categoria.ilike(t)))
    lista = [_producto(p) for p in s.scalars(q)]
    return [p for p in lista if p["bajo_minimo"]] if bajo_minimo else lista


class DatosProducto(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=200)
    referencia: str | None = Field(default=None, max_length=80)
    codigo_barras: str | None = Field(default=None, max_length=80)
    categoria: str | None = Field(default=None, max_length=160)
    proveedor: str | None = Field(default=None, max_length=160)
    detalle: str | None = Field(default=None, max_length=5000)
    precio: Decimal | None = Field(default=None, ge=0, le=100000)
    precio_coste: Decimal | None = Field(default=None, ge=0, le=100000)
    iva: Decimal | None = Field(default=None, ge=0, le=100)
    activo: bool | None = None
    uso_interno: bool | None = None
    stock_minimo: int | None = Field(default=None, ge=0, le=100000)


def _aplicar(p: Producto, d: DatosProducto) -> None:
    for campo, valor in d.model_dump(exclude_unset=True).items():
        if isinstance(valor, str):
            valor = valor.strip()
        setattr(p, campo, valor)


@router.post("/productos", status_code=201)
def crear_producto(d: DatosProducto, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    if not d.nombre:
        raise HTTPException(400, "Falta el nombre")
    p = Producto(nombre="", precio=Decimal("0"), existencias=0)
    _aplicar(p, d)
    s.add(p)
    s.commit()
    return _producto(p)


@router.patch("/productos/{producto_id}")
def cambiar_producto(producto_id: int, d: DatosProducto, _: Quien = Depends(solo_admin),
                     s: Session = Depends(sesion)) -> dict:
    p = s.get(Producto, producto_id)
    if p is None:
        raise HTTPException(404, "No existe")
    if p.koibox_id is not None:
        raise HTTPException(409, "Este producto viene de Koibox: mientras sigamos con Koibox se cambia allí "
                                 "y aquí se copia solo.")
    _aplicar(p, d)
    s.commit()
    return _producto(p)


class DatosMovimiento(BaseModel):
    tipo: str
    cantidad: int = Field(ge=0, le=100000)
    nota: str = Field(default="", max_length=300)


@router.get("/productos/{producto_id}/movimientos")
def movimientos(producto_id: int, s: Session = Depends(sesion)) -> list[dict]:
    q = (select(MovimientoStock).where(MovimientoStock.producto_id == producto_id)
         .order_by(MovimientoStock.id.desc()).limit(100))
    return [{"id": m.id, "fecha": m.fecha.isoformat(), "tipo": m.tipo, "cantidad": m.cantidad,
             "existencias_despues": m.existencias_despues, "nota": m.nota, "usuaria": m.usuaria}
            for m in s.scalars(q)]


@router.post("/productos/{producto_id}/movimientos", status_code=201)
def mover_stock(producto_id: int, d: DatosMovimiento, q: Quien = Depends(quien),
                s: Session = Depends(sesion)) -> dict:
    """Entrada (pedido recibido), salida (venta, gasto en cabina, rotura) o recuento (inventario).
    Lo puede apuntar cualquiera del equipo; queda quién lo hizo."""
    p = s.get(Producto, producto_id)
    if p is None:
        raise HTTPException(404, "No existe")
    if p.koibox_id is not None:
        raise HTTPException(409, "El stock de este producto lo lleva Koibox mientras se venda allí.")
    if d.tipo not in TIPOS_MOVIMIENTO:
        raise HTTPException(400, f"Tipo no válido: usa {', '.join(TIPOS_MOVIMIENTO)}")
    actual = p.existencias or 0
    if d.tipo == "entrada":
        nuevas = actual + d.cantidad
    elif d.tipo == "salida":
        if d.cantidad > actual:
            raise HTTPException(400, f"Solo quedan {actual}")
        nuevas = actual - d.cantidad
    else:
        nuevas = d.cantidad
    p.existencias = nuevas
    s.add(MovimientoStock(producto_id=p.id, tipo=d.tipo, cantidad=d.cantidad, existencias_despues=nuevas,
                          nota=d.nota.strip(), usuaria=q.nombre))
    s.commit()
    return _producto(p)


@router.get("/catalogo/resumen")
def resumen(_: Quien = Depends(quien), s: Session = Depends(sesion),
            limite: int = Query(default=10, ge=1, le=100)) -> dict:
    """Cifras para la cabecera del catálogo: cuántos servicios y productos, y los productos bajo mínimo."""
    todos = [_producto(p) for p in s.scalars(select(Producto).where(Producto.activo.is_(True)))]
    bajos = sorted((p for p in todos if p["bajo_minimo"]), key=lambda p: p["nombre"])
    valor = sum((p["precio_coste"] or 0) * (p["existencias"] or 0) for p in todos if (p["existencias"] or 0) > 0)
    return {"servicios": len(s.scalars(select(Servicio.id).where(Servicio.activo.is_(True))).all()),
            "productos": len(todos), "bajo_minimo": bajos[:limite], "total_bajo_minimo": len(bajos),
            "valor_stock_coste": round(valor, 2)}


# --- Bonos y packs que se venden ------------------------------------------------
# La API de Koibox no da su lista de bonos ni de packs (Configuración › Bonos / Packs): salen de lo vendido
# (líneas de venta de tipo bono o pack) y, para los bonos, las sesiones y la caducidad de los bonos vendidos.

def _vendibles(s: Session, tipo: str) -> list[dict]:
    from .modelos import BonoVendido, LineaVenta, Venta  # aquí para no cargar caja en el arranque del catálogo

    filas = s.execute(select(LineaVenta.item_koibox_id, LineaVenta.concepto, LineaVenta.categoria,
                             LineaVenta.precio_catalogo, Venta.fecha)
                      .join(Venta, LineaVenta.venta_id == Venta.id)
                      .where(or_(LineaVenta.tipo == tipo,
                                 (LineaVenta.tipo == "") & LineaVenta.concepto.ilike(f"%{tipo}%")))
                      .order_by(Venta.fecha)).all()
    grupos: dict = {}
    for item, concepto, categoria, precio, fecha in filas:
        g = grupos.setdefault(item or concepto.strip().lower(), {
            "koibox_id": item, "nombre": concepto, "categoria": categoria, "precio": None, "vendidos": 0,
            "ultima_venta": None, "sesiones": None, "caducidad_dias": None})
        g["nombre"], g["vendidos"] = concepto, g["vendidos"] + 1
        g["categoria"] = categoria or g["categoria"]
        if precio is not None:
            g["precio"] = float(precio)
        g["ultima_venta"] = fecha.date().isoformat() if fecha else g["ultima_venta"]
    if tipo == "bono":
        por_nombre = {g["nombre"].strip().lower(): g for g in grupos.values()}
        for b in s.scalars(select(BonoVendido).order_by(BonoVendido.fecha)):
            g = por_nombre.get((b.nombre or "").strip().lower())
            if g is None:
                continue
            if b.limite_sesiones:
                g["sesiones"] = b.limite_sesiones
            if b.fecha and b.caducidad:
                g["caducidad_dias"] = (b.caducidad - b.fecha).days
    return sorted(grupos.values(), key=lambda g: (g["categoria"] or "zzz", g["nombre"].lower()))


@router.get("/catalogo/bonos")
def bonos_que_se_venden(_: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    return {"bonos": _vendibles(s, "bono"),
            "nota": "Koibox no da su lista de bonos a otros programas: salen los que se han vendido alguna vez."}


@router.get("/catalogo/packs")
def packs_que_se_venden(_: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    return {"packs": _vendibles(s, "pack"),
            "nota": "Koibox no da su lista de packs a otros programas: salen los que se han vendido alguna vez."}
