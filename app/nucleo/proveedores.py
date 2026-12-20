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
from .modelos import FacturaProveedor, Proveedor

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


def _fila(p: Proveedor, n_facturas: int) -> dict:
    return {"id": p.id, "nombre": p.nombre, "tipo": p.tipo, "categoria": p.categoria,
            "categoria_nombre": CATEGORIAS.get(p.categoria, (p.categoria, ""))[0], "facturas": n_facturas}


@router.get("")
def listar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    cuentas = {clave(n): c for n, c in s.execute(select(FacturaProveedor.proveedor, func.count())
                                                 .where(FacturaProveedor.estado == "confirmada").group_by(FacturaProveedor.proveedor))}
    filas = [_fila(p, cuentas.get(p.clave, 0)) for p in s.scalars(select(Proveedor).order_by(Proveedor.nombre))]
    return {"proveedores": filas, "categorias": {k: v[0] for k, v in CATEGORIAS.items() if k != "producto"}}


class ProveedorIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=160)
    tipo: str = "inventario"
    categoria: str = "otros"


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
    p = Proveedor(nombre=d.nombre.strip(), clave=clave(d.nombre), tipo=d.tipo, categoria=categoria)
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
