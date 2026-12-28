"""Catálogo como en Koibox: servicios (con categoría, precio, duración, profesionales y cabinas) y productos
con su stock.

Mientras Koibox siga activo, lo que viene de allí (koibox_id) se cambia en Koibox y aquí se copia cada noche;
los productos propios de OlivIA se crean aquí y llevan su stock con movimientos (entrada, salida, recuento).
"""

from __future__ import annotations

import json
import unicodedata
from decimal import Decimal
from pathlib import Path

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, object_session, selectinload

from .fichas_producto import poner_ficha
from .api import Quien, quien, sesion, solo_admin, permiso
from .escandallos import coste_de, coste_linea, mapa_costes
from .modelos import (Categoria, EscandalloServicio, FaseServicio, MovimientoStock, Producto, Profesional, Recurso,
                      Servicio)

router = APIRouter(prefix="/api/v1", tags=["catalogo"])
TIPOS_MOVIMIENTO = ("entrada", "salida", "recuento")


def _num(v) -> float | None:
    return float(v) if v is not None else None


# --- Servicios ---------------------------------------------------------------

def _coste(s: Servicio, costes: dict) -> tuple[float | None, bool]:
    """Coste del escandallo (cantidad × coste efectivo de cada producto: ficha, facturas o estimación) y si alguna
    parte es estimada. None si no hay escandallo."""
    if not s.escandallo:
        return None, False
    lineas = [(e, *coste_linea(e, costes)) for e in s.escandallo]
    return round(sum(c for _, c, _ in lineas), 2), any(e.estimado or o in ("estimado", "") for e, _, o in lineas)


def _servicio(s: Servicio, costes: dict | None = None) -> dict:
    if costes is None:
        costes = mapa_costes(object_session(s))
    coste, estimado = _coste(s, costes)
    precio = float(s.precio or 0)
    return {"id": s.id, "koibox_id": s.koibox_id, "nombre": s.nombre, "detalle": s.detalle,
            "categoria": s.categoria.nombre if s.categoria else "Sin categoría",
            "categoria_id": s.categoria_id,
            "color": s.categoria.color if s.categoria else "",
            "precio": precio, "duracion_min": sum(f.duracion_min or 0 for f in s.fases) or s.duracion_min, "activo": s.activo,
            "online": s.online, "descuento_online": s.descuento_online,
            "profesionales": sorted(p.nombre for p in s.profesionales if p.activa),
            "profesional_ids": sorted(p.id for p in s.profesionales if p.activa),
            "recursos": sorted(r.nombre for r in s.recursos),
            "con_fases": any(f.tipo == "espera" for f in s.fases),
            "coste": coste, "coste_estimado": estimado, "margen_pct": round((precio - coste) / precio * 100, 1) if coste is not None and precio else None}


def _ficha(s: Servicio, costes: dict | None = None) -> dict:
    """Todo lo editable de un servicio: fases (trabajo y espera), texto de la web y escandallo."""
    if costes is None:
        costes = mapa_costes(object_session(s))
    d = _servicio(s, costes)
    d.update({
        "texto_web": s.texto_web, "de_koibox": s.koibox_id is not None or s.combinado_koibox_id is not None,
        "gestion_local": s.gestion_local,
        "profesional_ids": sorted(p.id for p in s.profesionales), "recurso_ids": sorted(r.id for r in s.recursos),
        # Sin fases propias, un único tramo de trabajo con toda la duración
        "fases": [{"tipo": f.tipo, "nombre": f.nombre, "duracion_min": f.duracion_min} for f in s.fases]
                 or [{"tipo": "trabajo", "nombre": s.nombre, "duracion_min": s.duracion_min or 30}],
        "minutos_trabajo": sum(f.duracion_min for f in s.fases if f.tipo == "trabajo") if s.fases else s.duracion_min,
        "escandallo": [{"producto_id": e.producto_id, "producto": e.producto.nombre, "cantidad": float(e.cantidad),
                        "precio_coste": costes.get(e.producto_id, (None, ""))[0], "estimado": e.estimado,
                        "origen_coste": costes.get(e.producto_id, (None, ""))[1],
                        "coste": coste_linea(e, costes)[0]}
                       for e in s.escandallo]})
    return d


_CARGAS = (selectinload(Servicio.categoria), selectinload(Servicio.profesionales), selectinload(Servicio.recursos),
           selectinload(Servicio.fases), selectinload(Servicio.escandallo).selectinload(EscandalloServicio.producto))


@router.get("/catalogo/servicios")
def servicios(activos: bool = True, s: Session = Depends(sesion)) -> dict:
    """Servicios por categoría. Los antiguos «combinados» son servicios con fases (con_fases)."""
    q = select(Servicio).options(*_CARGAS).order_by(Servicio.nombre)
    if activos:
        q = q.where(Servicio.activo.is_(True))
    por_categoria: dict[str, list[dict]] = {}
    costes = mapa_costes(s)
    for x in s.scalars(q):
        d = _servicio(x, costes)
        por_categoria.setdefault(d["categoria"], []).append(d)
    return {"categorias": [{"nombre": k, "id": v[0]["categoria_id"], "color": v[0]["color"], "servicios": v}
                           for k, v in sorted(por_categoria.items())]}


@router.get("/catalogo/servicios/{servicio_id}")
def ficha_servicio(servicio_id: int, s: Session = Depends(sesion)) -> dict:
    x = s.scalar(select(Servicio).options(*_CARGAS).where(Servicio.id == servicio_id))
    if x is None:
        raise HTTPException(404, "No existe")
    return _ficha(x)


class DatosFase(BaseModel):
    tipo: str = Field(pattern="^(trabajo|espera)$")
    nombre: str = Field(default="", max_length=200)
    duracion_min: int = Field(ge=1, le=600)


class DatosEscandallo(BaseModel):
    producto_id: int
    cantidad: float = Field(gt=0, le=100000)
    # La línea sigue siendo una estimación de OlivIA; al revisarla o cambiarla se manda false
    estimado: bool = False


class DatosServicio(BaseModel):
    # OlivIA manda: todo se edita aquí, también lo importado de Koibox (la copia ya no lo pisa)
    nombre: str | None = Field(default=None, min_length=1, max_length=200)
    detalle: str | None = Field(default=None, max_length=5000)
    categoria_id: int | None = None
    precio: float | None = Field(default=None, ge=0)
    activo: bool | None = None
    online: bool | None = None
    descuento_online: int | None = Field(default=None, ge=0, le=100)
    fases: list[DatosFase] | None = Field(default=None, max_length=30)
    profesional_ids: list[int] | None = None
    recurso_ids: list[int] | None = None
    texto_web: str | None = Field(default=None, max_length=10000)
    escandallo: list[DatosEscandallo] | None = Field(default=None, max_length=50)


def _aplicar_servicio(s: Session, x: Servicio, d: DatosServicio) -> None:
    cambios = d.model_dump(exclude_unset=True)
    if cambios.keys() - {"texto_web", "escandallo"}:
        x.gestion_local = True  # desde ahora la copia de Koibox no pisa sus datos
    if "texto_web" in cambios:
        x.texto_web = (d.texto_web or "").strip()
    for campo in ("nombre", "detalle", "activo", "online", "descuento_online"):
        if campo in cambios and cambios[campo] is not None:
            setattr(x, campo, cambios[campo].strip() if isinstance(cambios[campo], str) else cambios[campo])
    if "precio" in cambios and d.precio is not None:
        x.precio = Decimal(str(d.precio))
    if "categoria_id" in cambios:
        if d.categoria_id is not None and s.get(Categoria, d.categoria_id) is None:
            raise HTTPException(400, "La familia no existe")
        x.categoria_id = d.categoria_id
    if d.fases is not None:
        if not any(f.tipo == "trabajo" for f in d.fases):
            raise HTTPException(400, "El servicio necesita al menos una fase de trabajo")
        if d.fases[0].tipo == "espera" or d.fases[-1].tipo == "espera":
            raise HTTPException(400, "La espera va entre dos fases de trabajo, no al principio ni al final")
        x.fases = [FaseServicio(orden=i, tipo=f.tipo, nombre=(f.nombre.strip() or ("Espera" if f.tipo == "espera" else x.nombre)),
                                duracion_min=f.duracion_min) for i, f in enumerate(d.fases)]
        x.duracion_min = sum(f.duracion_min for f in d.fases)
    if d.profesional_ids is not None:
        x.profesionales = list(s.scalars(select(Profesional).where(Profesional.id.in_(d.profesional_ids))))
    if d.recurso_ids is not None:
        x.recursos = list(s.scalars(select(Recurso).where(Recurso.id.in_(d.recurso_ids))))
    if d.escandallo is not None:
        ids = [e.producto_id for e in d.escandallo]
        if len(set(ids)) != len(ids):
            raise HTTPException(400, "Un producto solo puede salir una vez en el escandallo")
        existen = set(s.scalars(select(Producto.id).where(Producto.id.in_(ids))))
        if existen != set(ids):
            raise HTTPException(400, "Hay un producto que no existe")
        x.escandallo = [EscandalloServicio(producto_id=e.producto_id, cantidad=Decimal(str(e.cantidad)), estimado=e.estimado)
                        for e in d.escandallo]


@router.post("/catalogo/servicios", status_code=201)
def crear_servicio(d: DatosServicio, _: Quien = Depends(permiso("catalogo_editar")), s: Session = Depends(sesion)) -> dict:
    """Servicio nuevo, propio de OlivIA, con al menos una fase."""
    if not d.nombre or not d.fases:
        raise HTTPException(400, "Falta el nombre y al menos una fase")
    x = Servicio(nombre=d.nombre.strip(), gestion_local=True, activo=True, online=False, precio=0, duracion_min=0)
    s.add(x)
    _aplicar_servicio(s, x, d)
    s.commit()
    return ficha_servicio(x.id, s)


@router.patch("/catalogo/servicios/{servicio_id}")
def cambiar_servicio(servicio_id: int, d: DatosServicio, _: Quien = Depends(permiso("catalogo_editar")),
                     s: Session = Depends(sesion)) -> dict:
    x = s.get(Servicio, servicio_id)
    if x is None:
        raise HTTPException(404, "No existe")
    _aplicar_servicio(s, x, d)
    s.commit()
    return ficha_servicio(servicio_id, s)


# --- Familias (categorías) y su color en la agenda -----------------------------------

COLOR = re.compile(r"^(#[0-9a-fA-F]{6})?$")


def _categoria(c: Categoria, n: int = 0) -> dict:
    return {"id": c.id, "koibox_id": c.koibox_id, "nombre": c.nombre, "activa": c.activa, "color": c.color,
            "servicios": n}


TEXTOS_WEB = Path(__file__).with_name("textos_web.json")


def _palabras(nombre: str) -> list[str]:
    sin = unicodedata.normalize("NFD", nombre.lower())
    sin = "".join(c for c in sin if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", sin)


def texto_web_para(nombre: str, reglas: list[dict]) -> str | None:
    """Primer texto cuyas palabras clave aparecen todas (como inicio de palabra) en el nombre."""
    palabras = _palabras(nombre)
    for r in reglas:
        if all(any(p.startswith(c) for p in palabras) for c in r["claves"]):
            return r["texto"]
    return None


@router.post("/catalogo/textos-web/rellenar")
def rellenar_textos_web(aplicar: bool = False, _: Quien = Depends(permiso("catalogo_editar")), s: Session = Depends(sesion)) -> dict:
    """Rellena el texto web de los servicios que lo tienen vacío con los textos de la web nueva. Nunca pisa uno ya escrito.
    Sin aplicar=true solo enseña qué haría."""
    reglas = json.loads(TEXTOS_WEB.read_text(encoding="utf-8"))
    cambios = []
    for x in s.scalars(select(Servicio).where(Servicio.activo.is_(True))):
        if (x.texto_web or "").strip():
            continue
        t = texto_web_para(x.nombre, reglas)
        if t:
            cambios.append({"id": x.id, "nombre": x.nombre, "texto": t})
            if aplicar:
                x.texto_web = t
    if aplicar:
        s.commit()
    return {"aplicado": aplicar, "servicios": len(cambios), "cambios": cambios}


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
def cambiar_categoria(categoria_id: int, d: DatosCategoria, _: Quien = Depends(permiso("catalogo_editar")),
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

_UNIDADES = re.compile(
    r"(?:\bx\s?(\d{1,3})\b|\b(\d{1,3})\s*(?:uds?\.?|unidades|ampollas?|viales?|sobres?|monodosis|dosis|capsulas|cápsulas|parches)\b)",
    re.IGNORECASE)


def sugerir_unidades(nombre: str) -> int | None:
    """«Ampollas x10», «Caja 12 unidades»…: las unidades que el nombre dice que trae el envase (2 a 500)."""
    m = _UNIDADES.search(nombre or "")
    n = int(m.group(1) or m.group(2)) if m else 0
    return n if 2 <= n <= 500 else None


def _producto(p: Producto, costes: dict | None = None) -> dict:
    bajo = p.existencias is not None and p.stock_minimo is not None and p.existencias <= p.stock_minimo
    coste, origen = (costes or {}).get(p.id) or coste_de(p, {})
    margen = None
    if coste is not None and p.precio:
        margen = round((float(p.precio) - coste) / float(p.precio) * 100, 1)
    return {"id": p.id, "koibox_id": p.koibox_id, "de_koibox": p.koibox_id is not None, "gestion_local": p.gestion_local, "nombre": p.nombre,
            "referencia": p.referencia, "codigo_barras": p.codigo_barras, "categoria": p.categoria,
            "proveedor": p.proveedor, "detalle": p.detalle, "precio": float(p.precio or 0),
            "precio_coste": _num(p.precio_coste), "coste": coste, "coste_origen": origen, "coste_estimado": _num(p.coste_estimado),
            "iva": _num(p.iva), "margen_pct": margen, "activo": p.activo,
            "uso_interno": p.uso_interno, "existencias": p.existencias, "stock_minimo": p.stock_minimo,
            "bajo_minimo": bajo, "unidades_por_envase": p.unidades_por_envase,
            "unidades_sueltas": p.unidades_sueltas or 0, "unidades_sugeridas": sugerir_unidades(p.nombre),
            "ficha_marca": p.ficha_marca or "", "para_que": p.para_que or "", "argumentos": p.argumentos or "",
            "ficha_revisar": bool(p.ficha_revisar),
            "unidades_totales": (p.existencias or 0) * p.unidades_por_envase + (p.unidades_sueltas or 0)
            if p.unidades_por_envase else None}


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
    costes = mapa_costes(s)
    lista = [_producto(p, costes) for p in s.scalars(q)]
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
    # Unidades que trae cada envase; vacío = se cuenta por envases enteros
    unidades_por_envase: int | None = Field(default=None, ge=2, le=1000)
    # Ficha de venta (para qué sirve y argumentos, uno por línea)
    ficha_marca: str | None = Field(default=None, max_length=80)
    para_que: str | None = Field(default=None, max_length=1500)
    argumentos: str | None = Field(default=None, max_length=3000)
    ficha_revisar: bool | None = None
    # Corregir la estimación de coste de OlivIA (vacío la quita); no sustituye a un coste real
    coste_estimado: Decimal | None = Field(default=None, ge=0, le=100000)


CAMPOS_FICHA = {"ficha_marca", "para_que", "argumentos", "ficha_revisar"}


def _aplicar(p: Producto, d: DatosProducto) -> None:
    for campo, valor in d.model_dump(exclude_unset=True).items():
        if isinstance(valor, str):
            valor = valor.strip()
        setattr(p, campo, valor)


@router.post("/productos", status_code=201)
def crear_producto(d: DatosProducto, _: Quien = Depends(permiso("catalogo_editar")), s: Session = Depends(sesion)) -> dict:
    if not d.nombre:
        raise HTTPException(400, "Falta el nombre")
    p = Producto(nombre="", precio=Decimal("0"), existencias=0)
    _aplicar(p, d)
    s.add(p)
    s.commit()
    return _producto(p)


@router.patch("/productos/{producto_id}")
def cambiar_producto(producto_id: int, d: DatosProducto, _: Quien = Depends(permiso("catalogo_editar")),
                     s: Session = Depends(sesion)) -> dict:
    p = s.get(Producto, producto_id)
    if p is None:
        raise HTTPException(404, "No existe")
    _aplicar(p, d)
    if set(d.model_dump(exclude_unset=True)) - CAMPOS_FICHA - {"coste_estimado"}:
        p.gestion_local = True  # desde ahora la copia de Koibox no pisa sus datos (la ficha de venta no cuenta)
    s.commit()
    return _producto(p)


@router.post("/productos/fichas/rellenar")
def rellenar_fichas(_: Quien = Depends(permiso("catalogo_editar")), s: Session = Depends(sesion)) -> dict:
    """Escribe la ficha de venta de los productos que aún no la tienen (por marca y línea). Nunca pisa una ya escrita."""
    n = sum(poner_ficha(p) for p in s.scalars(select(Producto)))
    s.commit()
    return {"rellenadas": n}


class DatosMovimiento(BaseModel):
    tipo: str
    cantidad: int = Field(ge=0, le=100000)
    nota: str = Field(default="", max_length=300)


@router.get("/productos/{producto_id}/movimientos")
def movimientos(producto_id: int, s: Session = Depends(sesion)) -> list[dict]:
    q = (select(MovimientoStock).where(MovimientoStock.producto_id == producto_id)
         .order_by(MovimientoStock.id.desc()).limit(100))
    return [{"id": m.id, "fecha": m.fecha.isoformat(), "tipo": m.tipo, "cantidad": m.cantidad,
             "existencias_despues": m.existencias_despues, "sueltas_despues": m.sueltas_despues, "nota": m.nota, "usuaria": m.usuaria}
            for m in s.scalars(q)]


@router.post("/productos/{producto_id}/movimientos", status_code=201)
def mover_stock(producto_id: int, d: DatosMovimiento, q: Quien = Depends(quien),
                s: Session = Depends(sesion)) -> dict:
    """Entrada (pedido recibido), salida (venta, gasto en cabina, rotura) o recuento (inventario).
    Lo puede apuntar cualquiera del equipo; queda quién lo hizo."""
    p = s.get(Producto, producto_id)
    if p is None:
        raise HTTPException(404, "No existe")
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
    p.gestion_local = True
    s.add(MovimientoStock(producto_id=p.id, tipo=d.tipo, cantidad=d.cantidad, existencias_despues=nuevas,
                          nota=d.nota.strip(), usuaria=q.nombre))
    s.commit()
    return _producto(p)


class DatosGasto(BaseModel):
    cantidad: int = Field(ge=1, le=100000)
    nota: str = Field(default="", max_length=300)


def _con_unidades(s: Session, producto_id: int) -> Producto:
    p = s.get(Producto, producto_id)
    if p is None:
        raise HTTPException(404, "No existe")
    if not p.unidades_por_envase:
        raise HTTPException(400, "Este producto no está dividido en unidades: indica cuántas trae cada envase")
    return p


def _apuntar(s: Session, p: Producto, tipo: str, cantidad: int, q: Quien, nota: str) -> None:
    p.gestion_local = True
    s.add(MovimientoStock(producto_id=p.id, tipo=tipo, cantidad=cantidad, existencias_despues=p.existencias or 0,
                          sueltas_despues=p.unidades_sueltas, nota=nota.strip()[:300], usuaria=q.nombre))


@router.post("/productos/{producto_id}/abrir-envase", status_code=201)
def abrir_envase(producto_id: int, d: DatosGasto, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Abre envases cerrados: cada uno resta 1 de las existencias y suma sus unidades a las sueltas."""
    p = _con_unidades(s, producto_id)
    if d.cantidad > (p.existencias or 0):
        raise HTTPException(400, f"Solo quedan {p.existencias or 0} envases cerrados")
    p.existencias = (p.existencias or 0) - d.cantidad
    p.unidades_sueltas = (p.unidades_sueltas or 0) + d.cantidad * p.unidades_por_envase
    _apuntar(s, p, "apertura", d.cantidad, q, d.nota)
    s.commit()
    return _producto(p)


@router.post("/productos/{producto_id}/gastar-unidades", status_code=201)
def gastar_unidades(producto_id: int, d: DatosGasto, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Gasta unidades sueltas (cabina, venta suelta, rotura). Si no bastan, abre los envases cerrados que hagan falta."""
    p = _con_unidades(s, producto_id)
    sueltas, cerrados, n = p.unidades_sueltas or 0, p.existencias or 0, p.unidades_por_envase
    if d.cantidad > sueltas + cerrados * n:
        raise HTTPException(400, f"Solo quedan {sueltas + cerrados * n} unidades")
    faltan = max(0, d.cantidad - sueltas)
    abrir = -(-faltan // n)  # envases a abrir, redondeando hacia arriba
    if abrir:
        p.existencias = cerrados - abrir
        p.unidades_sueltas = sueltas + abrir * n
        _apuntar(s, p, "apertura", abrir, q, "Abierto automáticamente al gastar unidades")
    p.unidades_sueltas -= d.cantidad
    _apuntar(s, p, "unidades", d.cantidad, q, d.nota)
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
