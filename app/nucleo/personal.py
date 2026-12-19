"""Perfil de cada trabajadora: vacaciones, asuntos propios, bajas, datos personales y documentos escaneados.

- Las ausencias son las mismas de Horarios (tabla `ausencias`): aquí se ven por trabajadora y se cuentan los días.
- Los datos personales (NIF, teléfono, contrato…) y los archivos van cifrados con NUCLEO_CLAVE_CIFRADO: una copia
  de la base de datos sin esa clave no deja leerlos. Sin clave en el servidor no se guardan ni se suben.
- Un parte de baja es un dato de salud: solo lo abren administración y la propia trabajadora (su cuenta lleva su
  agenda). Cada consulta, subida o borrado queda en el registro de accesos, que ve administración.
- No rellena el registro de jornada (art. 34.9 ET).
"""

from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, quien, sesion, solo_admin
from .modelos import (AccesoPersonal, Ausencia, DocumentoPersonal, PerfilPersonal, Profesional, Usuaria, ahora)
from .nucleo import Nucleo

router = APIRouter(prefix="/api/v1/personal", tags=["personal"])

TIPOS_DOC = ("baja", "alta", "justificante", "nomina", "contrato", "otro")
MIMES = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_ARCHIVO = 15 * 1024 * 1024
MAX_DOCUMENTOS = 300
CAMPOS_DATOS = ("nif", "telefono", "email", "direccion", "fecha_alta", "contrato", "notas")
LARGO_CAMPO = {"notas": 2000, "direccion": 300}


def _puede(q: Quien, s: Session, profesional_id: int) -> bool:
    if q.rol == "admin":
        return True
    u = s.get(Usuaria, q.usuaria_id) if q.usuaria_id else None
    return bool(u and u.profesional_id == profesional_id)


def _acceso(q: Quien, s: Session, profesional_id: int) -> None:
    if not _puede(q, s, profesional_id):
        raise HTTPException(403, "Solo puedes ver tu propio perfil")


def _registrar(s: Session, q: Quien, profesional_id: int, que: str) -> None:
    s.add(AccesoPersonal(usuaria=q.nombre, profesional_id=profesional_id, que=que[:120]))


def _dias_del_anio(a: Ausencia, anio: int) -> int:
    ini, fin = max(a.desde, date(anio, 1, 1)), min(a.hasta, date(anio, 12, 31))
    return max((fin - ini).days + 1, 0)


def _resumen(ausencias: list[Ausencia], anio: int) -> dict[str, int]:
    r = {"vacaciones": 0, "asuntos": 0, "baja": 0, "otro": 0}
    for a in ausencias:
        r[a.tipo if a.tipo in r else "otro"] += _dias_del_anio(a, anio)
    return r


def _perfil_fila(s: Session, profesional_id: int) -> PerfilPersonal:
    p = s.scalar(select(PerfilPersonal).where(PerfilPersonal.profesional_id == profesional_id))
    if p is None:
        p = PerfilPersonal(profesional_id=profesional_id, dias_vacaciones=30, dias_asuntos=0)
        s.add(p)
        s.flush()
    return p


def _datos(n: Nucleo, p: PerfilPersonal) -> dict:
    if not p.datos_cifrados:
        return {}
    if n.cifrador is None:
        return {}
    try:
        d = n.cifrador.descifrar(p.datos_cifrados)
    except ValueError:
        return {}
    return {k: str(d.get(k, "")) for k in CAMPOS_DATOS}


def _doc(d: DocumentoPersonal) -> dict:
    return {"id": d.id, "tipo": d.tipo, "titulo": d.titulo, "fecha": d.fecha.isoformat() if d.fecha else None,
            "ausencia_id": d.ausencia_id, "nombre_archivo": d.nombre_archivo, "tipo_mime": d.tipo_mime,
            "bytes": d.bytes_originales, "subido_por": d.subido_por, "creado": d.creado.isoformat()}


def _prof(s: Session, profesional_id: int) -> Profesional:
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "No existe esa trabajadora")
    return p


@router.get("")
def lista(q: Quien = Depends(quien), s: Session = Depends(sesion)) -> list[dict]:
    """Administración: todas las trabajadoras con lo gastado del año. Una empleada: solo la suya."""
    anio = date.today().year
    profs = list(s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(Profesional.nombre)))
    salida = []
    for p in profs:
        if not _puede(q, s, p.id):
            continue
        fila = s.scalar(select(PerfilPersonal).where(PerfilPersonal.profesional_id == p.id))
        aus = list(s.scalars(select(Ausencia).where(Ausencia.profesional_id == p.id, Ausencia.hasta >= date(anio, 1, 1),
                                                     Ausencia.desde <= date(anio, 12, 31))))
        r = _resumen(aus, anio)
        docs = s.scalar(select(func.count()).select_from(DocumentoPersonal).where(DocumentoPersonal.profesional_id == p.id)) or 0
        salida.append({"profesional_id": p.id, "nombre": p.nombre, "color": p.color,
                       "dias_vacaciones": fila.dias_vacaciones if fila else 30, "vacaciones_usadas": r["vacaciones"],
                       "dias_asuntos": fila.dias_asuntos if fila else 0, "asuntos_usados": r["asuntos"],
                       "baja": r["baja"], "documentos": docs})
    return salida


@router.get("/{profesional_id}")
def ver(profesional_id: int, anio: int | None = None, q: Quien = Depends(quien), s: Session = Depends(sesion),
        n: Nucleo = Depends(nucleo_actual)) -> dict:
    _acceso(q, s, profesional_id)
    prof = _prof(s, profesional_id)
    anio = anio or date.today().year
    if not 2000 <= anio <= 2100:
        raise HTTPException(400, "Año no válido")
    fila = _perfil_fila(s, profesional_id)
    todas = list(s.scalars(select(Ausencia).where(Ausencia.profesional_id == profesional_id).order_by(Ausencia.desde.desc())))
    del_anio = [a for a in todas if _dias_del_anio(a, anio)]
    docs = list(s.scalars(select(DocumentoPersonal).where(DocumentoPersonal.profesional_id == profesional_id)
                          .order_by(DocumentoPersonal.creado.desc())))
    _registrar(s, q, profesional_id, "ver perfil")
    s.commit()
    r = _resumen(del_anio, anio)
    return {
        "profesional_id": prof.id, "nombre": prof.nombre, "anio": anio, "cifrado_listo": n.cifrador is not None,
        "dias_vacaciones": fila.dias_vacaciones, "dias_asuntos": fila.dias_asuntos,
        "usados": r, "quedan_vacaciones": fila.dias_vacaciones - r["vacaciones"],
        "quedan_asuntos": fila.dias_asuntos - r["asuntos"],
        "datos": _datos(n, fila),
        "ausencias": [{"id": a.id, "desde": a.desde.isoformat(), "hasta": a.hasta.isoformat(), "tipo": a.tipo, "nota": a.nota,
                       "dias": _dias_del_anio(a, anio)} for a in todas if a.hasta.year >= anio - 1],
        "documentos": [_doc(d) for d in docs],
        "es_admin": q.rol == "admin",
    }


class DatosPerfil(BaseModel):
    dias_vacaciones: int | None = Field(default=None, ge=0, le=60)
    dias_asuntos: int | None = Field(default=None, ge=0, le=30)
    datos: dict[str, str] | None = None


@router.put("/{profesional_id}")
def guardar(profesional_id: int, d: DatosPerfil, q: Quien = Depends(solo_admin), s: Session = Depends(sesion),
            n: Nucleo = Depends(nucleo_actual)) -> dict:
    _prof(s, profesional_id)
    fila = _perfil_fila(s, profesional_id)
    if d.dias_vacaciones is not None:
        fila.dias_vacaciones = d.dias_vacaciones
    if d.dias_asuntos is not None:
        fila.dias_asuntos = d.dias_asuntos
    if d.datos is not None:
        if n.cifrador is None:
            raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se guardan datos personales")
        limpio = {k: (d.datos.get(k) or "").strip()[:LARGO_CAMPO.get(k, 120)] for k in CAMPOS_DATOS}
        if limpio["fecha_alta"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", limpio["fecha_alta"]):
            raise HTTPException(400, "La fecha de alta debe ser AAAA-MM-DD")
        fila.datos_cifrados = n.cifrador.cifrar(limpio)
    _registrar(s, q, profesional_id, "editar perfil")
    s.commit()
    return {"ok": True}


@router.post("/{profesional_id}/documentos")
async def subir(profesional_id: int, archivo: UploadFile = File(...), tipo: str = Form("otro"), titulo: str = Form(""),
                fecha: str = Form(""), ausencia_id: str = Form(""), q: Quien = Depends(solo_admin),
                s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    _prof(s, profesional_id)
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se guardan documentos")
    if tipo not in TIPOS_DOC:
        raise HTTPException(400, "Tipo de documento no válido")
    if archivo.content_type not in MIMES:
        raise HTTPException(400, "Sube un PDF o una imagen (JPG, PNG, WebP)")
    datos = await archivo.read(MAX_ARCHIVO + 1)
    if not datos:
        raise HTTPException(400, "El archivo está vacío")
    if len(datos) > MAX_ARCHIVO:
        raise HTTPException(400, "El archivo pasa de 15 MB")
    if s.scalar(select(func.count()).select_from(DocumentoPersonal).where(DocumentoPersonal.profesional_id == profesional_id)) >= MAX_DOCUMENTOS:
        raise HTTPException(400, "Demasiados documentos en este perfil")
    try:
        f = date.fromisoformat(fecha) if fecha else None
    except ValueError:
        raise HTTPException(400, "Fecha no válida")
    aus = None
    if ausencia_id:
        aus = s.get(Ausencia, int(ausencia_id)) if ausencia_id.isdigit() else None
        if aus is None or aus.profesional_id != profesional_id:
            raise HTTPException(400, "Esa ausencia no es de esta trabajadora")
    nombre = re.sub(r"[^\w .()\-]", "_", archivo.filename or f"documento.{MIMES[archivo.content_type]}")[:200]
    d = DocumentoPersonal(profesional_id=profesional_id, tipo=tipo, titulo=titulo.strip()[:200], fecha=f,
                          ausencia_id=aus.id if aus else None, nombre_archivo=nombre, tipo_mime=archivo.content_type,
                          bytes_originales=len(datos), datos_cifrados=n.cifrador.cifrar_bytes(datos), subido_por=q.nombre)
    s.add(d)
    s.flush()
    _registrar(s, q, profesional_id, f"subir documento {d.id} ({tipo})")
    s.commit()
    return _doc(d)


def _documento(s: Session, profesional_id: int, doc_id: int) -> DocumentoPersonal:
    d = s.get(DocumentoPersonal, doc_id)
    if d is None or d.profesional_id != profesional_id:
        raise HTTPException(404, "No existe")
    return d


@router.get("/{profesional_id}/documentos/{doc_id}")
def abrir(profesional_id: int, doc_id: int, q: Quien = Depends(quien), s: Session = Depends(sesion),
          n: Nucleo = Depends(nucleo_actual)) -> Response:
    _acceso(q, s, profesional_id)
    d = _documento(s, profesional_id, doc_id)
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor")
    try:
        datos = n.cifrador.descifrar_bytes(d.datos_cifrados)
    except ValueError as e:
        raise HTTPException(500, str(e))
    _registrar(s, q, profesional_id, f"abrir documento {d.id} ({d.tipo})")
    s.commit()
    return Response(datos, media_type=d.tipo_mime, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="documento-{d.id}.{MIMES.get(d.tipo_mime, "bin")}"'})


@router.delete("/{profesional_id}/documentos/{doc_id}")
def borrar(profesional_id: int, doc_id: int, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    d = _documento(s, profesional_id, doc_id)
    _registrar(s, q, profesional_id, f"borrar documento {d.id} ({d.tipo})")
    s.delete(d)
    s.commit()
    return {"ok": True}


@router.get("/{profesional_id}/accesos")
def accesos(profesional_id: int, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    filas = s.scalars(select(AccesoPersonal).where(AccesoPersonal.profesional_id == profesional_id)
                      .order_by(AccesoPersonal.cuando.desc(), AccesoPersonal.id.desc()).limit(100))
    return [{"usuaria": a.usuaria, "que": a.que, "cuando": a.cuando.isoformat()} for a in filas]
