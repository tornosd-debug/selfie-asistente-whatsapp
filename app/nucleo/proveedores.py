"""Proveedores con tipo (david 2026-12-20): «inventario» (compras de producto: sus facturas suman al stock) y «gastos»
(servicios y suministros: solo gasto). Los dos cuentan como gasto en Caja.

El tipo decide cómo se clasifica cada factura nueva, tanto en el Buzón como en el escáner de facturas, y se aprende solo:
al confirmar una factura de un proveedor nuevo, o con otra categoría que la registrada, el proveedor queda así."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, sesion, solo_admin
from .beneficio import CATEGORIAS
from .modelos import FacturaProveedor, MovimientoBanco, Proveedor

router = APIRouter(prefix="/api/v1/proveedores", tags=["proveedores"])
TIPOS = ("inventario", "gastos")


def clave(nombre: str) -> str:
    return " ".join((nombre or "").lower().split())[:160]


def buscar(s: Session, nombre: str) -> Proveedor | None:
    c = clave(nombre)
    return s.scalar(select(Proveedor).where(Proveedor.clave == c)) if c else None


def categoria_para(p: Proveedor, sugerida: str) -> str:
    """Categoría de gasto de una factura de este proveedor, según su tipo."""
    if p.tipo == "inventario":
        return "producto"
    if p.categoria in CATEGORIAS and p.categoria != "producto":
        return p.categoria
    return sugerida if sugerida in CATEGORIAS and sugerida != "producto" else "otros"


def aprender(s: Session, nombre: str, categoria: str, cif: str = "") -> None:
    """Deja registrado (o corrige) el proveedor según la categoría con que se acaba de confirmar su factura."""
    c = clave(nombre)
    if not c or categoria not in CATEGORIAS:
        return
    tipo = "inventario" if categoria == "producto" else "gastos"
    p = buscar(s, nombre)
    if p is None:
        s.add(Proveedor(nombre=nombre.strip()[:160], clave=c, tipo=tipo, categoria=categoria, cif=cif))
        return
    if cif:
        p.cif = cif
    if p.tipo != tipo or (tipo == "gastos" and p.categoria != categoria):
        p.tipo, p.categoria = tipo, categoria


def alias_map(s: Session) -> dict[str, list[str]]:
    """clave del proveedor → nombres con que aparece en el banco (para emparejar cargos con sus facturas)."""
    return {p.clave: list(p.alias or []) for p in s.scalars(select(Proveedor)) if p.alias}


def _clave_banco(contraparte: str) -> str:
    from .banco import _clave  # aquí para no cargar el banco al importar proveedores
    return _clave(contraparte)


def agregar_alias(s: Session, p: Proveedor, contraparte: str) -> str | None:
    """Apunta el nombre del banco como alias del proveedor. Devuelve el alias nuevo, o None si ya estaba o no sirve."""
    a = _clave_banco(contraparte)
    if not a or a in (p.alias or []):
        return None
    p.alias = [*(p.alias or []), a]
    return a


def _fila(p: Proveedor, n_facturas: int, cargos: int = 0) -> dict:
    return {"id": p.id, "nombre": p.nombre, "tipo": p.tipo, "frecuencia": p.frecuencia or "estable", "cif": p.cif or "", "categoria": p.categoria, "alias": list(p.alias or []),
            "categoria_nombre": CATEGORIAS.get(p.categoria, (p.categoria, ""))[0], "facturas": n_facturas, "cargos": cargos}


@router.get("")
def listar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    cuentas = {clave(n): c for n, c in s.execute(select(FacturaProveedor.proveedor, func.count())
                                                 .where(FacturaProveedor.estado == "confirmada").group_by(FacturaProveedor.proveedor))}
    cargos = {clave(n): c for n, c in s.execute(select(FacturaProveedor.proveedor, func.count(MovimientoBanco.id))
              .join(MovimientoBanco, MovimientoBanco.factura_id == FacturaProveedor.id).group_by(FacturaProveedor.proveedor))}
    filas = [_fila(p, cuentas.get(p.clave, 0), cargos.get(p.clave, 0)) for p in s.scalars(select(Proveedor).order_by(Proveedor.nombre))]
    return {"proveedores": filas, "categorias": {k: v[0] for k, v in CATEGORIAS.items() if k != "producto"}}


class ProveedorIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=160)
    tipo: str = "inventario"
    categoria: str = "otros"
    frecuencia: str | None = None  # «estable» o «paso»; sin enviar, se queda como está
    cif: str | None = Field(default=None, max_length=20)


def _frecuencia(v: str | None) -> str | None:
    if v is None:
        return None
    if v not in ("estable", "paso"):
        raise HTTPException(400, "Frecuencia: «estable» o «paso»")
    return v


def _validar(tipo: str, categoria: str) -> str:
    if tipo not in TIPOS:
        raise HTTPException(400, "Tipo de proveedor: «inventario» o «gastos»")
    if tipo == "inventario":
        return "producto"
    if categoria not in CATEGORIAS or categoria == "producto":
        raise HTTPException(400, "Elige la categoría de gasto de este proveedor")
    return categoria


@router.post("", status_code=201)
def crear(d: ProveedorIn, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    categoria = _validar(d.tipo, d.categoria)
    if buscar(s, d.nombre) is not None:
        raise HTTPException(409, "Ya existe un proveedor con ese nombre")
    p = Proveedor(nombre=d.nombre.strip(), clave=clave(d.nombre), tipo=d.tipo, categoria=categoria, frecuencia=_frecuencia(d.frecuencia) or "estable")
    s.add(p)
    s.commit()
    return _fila(p, 0)


@router.put("/{proveedor_id}")
def cambiar(proveedor_id: int, d: ProveedorIn, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    p = s.get(Proveedor, proveedor_id)
    if p is None:
        raise HTTPException(404, "No existe ese proveedor")
    p.categoria = _validar(d.tipo, d.categoria)
    p.tipo = d.tipo
    if d.frecuencia is not None:
        p.frecuencia = _frecuencia(d.frecuencia)
    if d.cif is not None:
        p.cif = "".join(c for c in d.cif.upper() if c.isalnum())[:20]
    nuevo = clave(d.nombre)
    if nuevo != p.clave:
        if s.scalar(select(Proveedor.id).where(Proveedor.clave == nuevo, Proveedor.id != p.id)):
            raise HTTPException(409, "Ya existe un proveedor con ese nombre")
        p.nombre, p.clave = d.nombre.strip(), nuevo
    s.commit()
    return _fila(p, 0)


@router.delete("/{proveedor_id}", status_code=204)
def borrar(proveedor_id: int, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> None:
    p = s.get(Proveedor, proveedor_id)
    if p is not None:
        s.delete(p)
        s.commit()


# --- Alias bancarios: unir cada proveedor con el nombre con que sale en el banco --------------------------

@router.get("/banco-sin-asignar")
def banco_sin_asignar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    """Cargos del banco que esperan factura, agrupados por quién cobra, para asignarlos a un proveedor. Propone el
    proveedor cuyo nombre más se parece (sin cambiar nada hasta que se confirme)."""
    from .banco import _clave, parecido
    grupos: dict[str, dict] = {}
    for m in s.scalars(select(MovimientoBanco).where(MovimientoBanco.estado == "pendiente", MovimientoBanco.importe < 0)
                       .order_by(MovimientoBanco.fecha.desc())):
        k = _clave(m.contraparte)
        if not k:
            continue
        g = grupos.setdefault(k, {"clave": k, "contraparte": m.contraparte, "cargos": 0, "total": 0.0, "ultimo": m.fecha.isoformat()})
        g["cargos"] += 1
        g["total"] += float(-m.importe)
    proveedores = list(s.scalars(select(Proveedor)))
    salida = []
    for g in grupos.values():
        mejor = max(((parecido(p.nombre, g["contraparte"]), p) for p in proveedores), key=lambda x: x[0], default=(0, None))
        g["total"] = round(g["total"], 2)
        g["sugerido"] = {"id": mejor[1].id, "nombre": mejor[1].nombre} if mejor[1] is not None and mejor[0] >= 0.3 else None
        salida.append(g)
    return sorted(salida, key=lambda g: -g["total"])


class AliasIn(BaseModel):
    contraparte: str = Field(min_length=1, max_length=200)


@router.post("/{proveedor_id}/alias")
def anadir_alias(proveedor_id: int, d: AliasIn, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Une el nombre del banco con este proveedor y vuelve a emparejar los cargos que esperaban su factura."""
    from .banco import conciliar
    p = s.get(Proveedor, proveedor_id)
    if p is None:
        raise HTTPException(404, "No existe ese proveedor")
    a = _clave_banco(d.contraparte)
    if not a:
        raise HTTPException(400, "Ese nombre del banco no sirve de alias (solo trae números)")
    otro = next((x for x in s.scalars(select(Proveedor)) if x.id != p.id and a in (x.alias or [])), None)
    if otro is not None:
        raise HTTPException(409, f"Ese nombre del banco ya es de «{otro.nombre}»")
    agregar_alias(s, p, d.contraparte)
    s.commit()
    r = conciliar(s)
    return {"proveedor": _fila(p, 0), "emparejados": r["emparejados"]}


@router.delete("/{proveedor_id}/alias")
def quitar_alias(proveedor_id: int, valor: str, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    p = s.get(Proveedor, proveedor_id)
    if p is None:
        raise HTTPException(404, "No existe ese proveedor")
    p.alias = [a for a in (p.alias or []) if a != valor]
    s.commit()
    return _fila(p, 0)
