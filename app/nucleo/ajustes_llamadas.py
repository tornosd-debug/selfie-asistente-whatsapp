"""Configuración › Llamadas: cómo se atienden y cifras del mes.

- Ajustes: si la voz de OlivIA contesta cuando el centro no coge y tras cuántas señales.
- Teléfonos VIP: suenan siempre en el centro y la voz de OlivIA no los atiende (proveedores, familia...).
- Resumen: cifras de los últimos días y cada llamada con su estado (Completada / Acción pendiente / Sin información).
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import Quien, permiso, sesion, solo_admin
from .modelos import AjustesLlamadas, Llamada, LlamadaVip, Tarea, ahora
from .sync import normalizar_movil

router = APIRouter(prefix="/api/v1", tags=["llamadas"])


def ajustes(s: Session) -> AjustesLlamadas:
    return s.get(AjustesLlamadas, 1) or AjustesLlamadas(id=1, ia_activa=True, tonos_antes_ia=4)


def es_vip(s: Session, telefono: str) -> bool:
    """Para la voz de OlivIA: ¿este número debe ir siempre al centro?"""
    tel = normalizar_movil(telefono)
    return bool(tel) and s.scalar(select(LlamadaVip.id).where(LlamadaVip.telefono == tel)) is not None


def _vip(v: LlamadaVip) -> dict:
    return {"id": v.id, "telefono": v.telefono, "nombre": v.nombre}


class DatosAjustes(BaseModel):
    ia_activa: bool
    tonos_antes_ia: int = Field(ge=1, le=10)


class DatosVip(BaseModel):
    telefono: str = Field(min_length=5, max_length=30)
    nombre: str = Field(default="", max_length=120)


@router.get("/llamadas/ajustes", dependencies=[Depends(solo_admin)])
def leer_ajustes(s: Session = Depends(sesion)) -> dict:
    a = ajustes(s)
    return {"ia_activa": a.ia_activa, "tonos_antes_ia": a.tonos_antes_ia,
            "vip": [_vip(v) for v in s.scalars(select(LlamadaVip).order_by(LlamadaVip.nombre, LlamadaVip.telefono))]}


@router.put("/llamadas/ajustes", dependencies=[Depends(solo_admin)])
def guardar_ajustes(d: DatosAjustes, s: Session = Depends(sesion)) -> dict:
    a = s.get(AjustesLlamadas, 1) or AjustesLlamadas(id=1)
    a.ia_activa, a.tonos_antes_ia = d.ia_activa, d.tonos_antes_ia
    s.add(a)
    s.commit()
    return leer_ajustes(s)


@router.post("/llamadas/vip", status_code=201, dependencies=[Depends(solo_admin)])
def anadir_vip(d: DatosVip, s: Session = Depends(sesion)) -> dict:
    tel = normalizar_movil(d.telefono)
    if len(tel) < 9:
        raise HTTPException(400, "Teléfono no válido")
    v = s.scalar(select(LlamadaVip).where(LlamadaVip.telefono == tel))
    if v is None:
        v = LlamadaVip(telefono=tel)
        s.add(v)
    v.nombre = d.nombre.strip()
    s.commit()
    return _vip(v)


@router.delete("/llamadas/vip/{vip_id}", dependencies=[Depends(solo_admin)])
def quitar_vip(vip_id: int, s: Session = Depends(sesion)) -> dict:
    v = s.get(LlamadaVip, vip_id)
    if v is None:
        raise HTTPException(404, "No existe")
    s.delete(v)
    s.commit()
    return {"ok": True}


@router.get("/llamadas/resumen", dependencies=[Depends(permiso("bandeja"))])
def resumen(dias: int = 30, s: Session = Depends(sesion)) -> dict:
    dias = max(1, min(dias, 365))
    desde = ahora() - timedelta(days=dias)
    filas = list(s.scalars(select(Llamada).where(Llamada.inicio >= desde).order_by(Llamada.inicio.desc())))
    abiertas = {t.llamada_id: t for t in s.scalars(select(Tarea).where(Tarea.tipo == "devolver_llamada",
                                                                      Tarea.hecha_en.is_(None)))}
    pendientes_tel = {f.telefono for f in filas if f.id in abiertas}

    def estado(f: Llamada) -> str:
        if f.estado == "atendida":
            return "completada"
        return "pendiente" if f.telefono in pendientes_tel and f.sentido == "entrante" else "sin_informacion"

    entrantes = [f for f in filas if f.sentido == "entrante"]
    atendidas = [f for f in entrantes if f.estado == "atendida"]
    return {
        "dias": dias,
        "entrantes": len(entrantes), "atendidas": len(atendidas),
        "perdidas": len(entrantes) - len(atendidas), "salientes": len(filas) - len(entrantes),
        "duracion_media_seg": round(sum(f.duracion_seg for f in atendidas) / len(atendidas)) if atendidas else 0,
        "pendientes": len({t.id for t in abiertas.values()}),
        "llamadas": [{"id": f.id, "telefono": f.telefono, "sentido": f.sentido, "inicio": f.inicio.isoformat(),
                      "duracion_seg": f.duracion_seg, "estado": estado(f), "resumen": f.resumen,
                      "nombre": f.clienta.etiqueta if f.clienta_id and f.clienta else ""} for f in filas[:60]],
    }
