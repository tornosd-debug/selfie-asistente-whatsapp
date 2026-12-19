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
import unicodedata
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, quien, sesion, solo_admin
from .informe_personal import informe as _informe
from .informe_personal import rango as _rango
from .modelos import (AccesoPersonal, Ausencia, DocumentoPersonal, NominaMes, PerfilPersonal, Profesional, Usuaria, ahora)
from .nucleo import Nucleo

router = APIRouter(prefix="/api/v1/personal", tags=["personal"])

TIPOS_DOC = ("baja", "alta", "justificante", "nomina", "contrato", "otro")
MIMES = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_ARCHIVO = 15 * 1024 * 1024
MAX_DOCUMENTOS = 300
CAMPOS_DATOS = ("puesto", "nif", "telefono", "email", "email2", "iban", "direccion", "codigo_postal", "ciudad",
                "fecha_nacimiento", "fecha_alta", "fecha_baja", "contrato", "notas")
CAMPOS_FECHA = ("fecha_nacimiento", "fecha_alta", "fecha_baja")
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
            "ausencia_id": d.ausencia_id, "mes": d.mes, "nombre_archivo": d.nombre_archivo, "tipo_mime": d.tipo_mime,
            "bytes": d.bytes_originales, "subido_por": d.subido_por, "creado": d.creado.isoformat()}


def _prof(s: Session, profesional_id: int) -> Profesional:
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "No existe esa trabajadora")
    return p


@router.get("")
def lista(q: Quien = Depends(quien), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> list[dict]:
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
        datos = _datos(n, fila) if fila else {}
        salida.append({"profesional_id": p.id, "nombre": p.nombre, "color": p.color, "puesto": datos.get("puesto", ""),
                       "dias_vacaciones": fila.dias_vacaciones if fila else 30, "vacaciones_usadas": r["vacaciones"],
                       "dias_asuntos": fila.dias_asuntos if fila else 0, "asuntos_usados": r["asuntos"],
                       "baja": r["baja"], "documentos": docs})
    return salida


# --- Importar los datos desde un Excel ----------------------------------------------------------------

CABECERAS = {"puesto": "puesto", "nombre": "nombre", "apellido": "apellido", "apellidos": "apellido", "dni": "nif",
             "d n i": "nif", "nif": "nif", "telefono": "telefono", "f alta": "fecha_alta", "fecha alta": "fecha_alta",
             "f baja": "fecha_baja", "fecha baja": "fecha_baja", "correo electronico": "email", "correo": "email",
             "email": "email", "columna 1": "email2", "numero de cuenta": "iban", "iban": "iban",
             "direccion postal": "direccion", "direccion": "direccion", "c postal": "codigo_postal",
             "codigo postal": "codigo_postal", "ciudad": "ciudad", "nacimiento": "fecha_nacimiento",
             "fecha nacimiento": "fecha_nacimiento"}


def _norm(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


def _valor(campo: str, v) -> str:
    if v is None:
        return ""
    if campo in CAMPOS_FECHA:
        if hasattr(v, "date"):
            return v.date().isoformat()
        if isinstance(v, date):
            return v.isoformat()
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(v).strip())
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    if campo == "nif":
        s = re.sub(r"[\s.\-]", "", s).upper()
    elif campo == "iban":
        s = re.sub(r"\s+", " ", s).upper()
    elif campo == "codigo_postal":
        s = s.zfill(5) if s.isdigit() else s
    return s[:LARGO_CAMPO.get(campo, 120)]


def _pareja(nombre: str, profs: list[Profesional]) -> int | None:
    """Empareja la fila del Excel con la profesional de OlivIA por el nombre de pila (Marga ↔ Margarita)."""
    todo = _norm(nombre)
    pila = todo.split()
    if not pila:
        return None
    for p in profs:
        n = _norm(p.nombre)
        if n and (n == pila[0] or n == todo or pila[0].startswith(n) or n.startswith(pila[0])):
            return p.id
    return None


@router.post("/importar/leer")
async def importar_leer(archivo: UploadFile = File(...), _: Quien = Depends(solo_admin),
                        s: Session = Depends(sesion)) -> dict:
    """Lee el Excel y propone a qué profesional va cada fila. No guarda nada: se revisa y se confirma."""
    from io import BytesIO

    from openpyxl import load_workbook
    datos = await archivo.read(5 * 1024 * 1024 + 1)
    if len(datos) > 5 * 1024 * 1024:
        raise HTTPException(400, "El archivo es demasiado grande")
    try:
        ws = load_workbook(BytesIO(datos), data_only=True, read_only=True).active
        filas = list(ws.iter_rows(values_only=True))
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "No se puede leer ese Excel")
    if not filas:
        raise HTTPException(400, "El Excel está vacío")
    cols = {i: CABECERAS[_norm(h)] for i, h in enumerate(filas[0]) if _norm(h) in CABECERAS}
    if "nombre" not in cols.values():
        raise HTTPException(400, "No encuentro la columna «Nombre»")
    profs = list(s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(Profesional.nombre)))
    salida = []
    for f in filas[1:]:
        reg = {cols[i]: _valor(cols[i], f[i]) for i in cols if i < len(f)}
        if not reg.get("nombre"):
            continue
        nombre = f"{reg.pop('nombre')} {reg.pop('apellido', '')}".strip()
        salida.append({"nombre": nombre, "profesional_id": _pareja(nombre, profs), "datos": reg})
    return {"filas": salida, "profesionales": [{"id": p.id, "nombre": p.nombre} for p in profs]}


class FilaImportar(BaseModel):
    profesional_id: int
    datos: dict[str, str]


@router.put("/importar")
def importar_guardar(filas: list[FilaImportar], q: Quien = Depends(solo_admin), s: Session = Depends(sesion),
                     n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Guarda las filas confirmadas, cifradas. Lo que ya había y no viene en el Excel se conserva."""
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se guardan datos personales")
    if len({f.profesional_id for f in filas}) != len(filas):
        raise HTTPException(400, "Dos filas apuntan a la misma trabajadora")
    for f in filas:
        _prof(s, f.profesional_id)
        fila = _perfil_fila(s, f.profesional_id)
        actuales = _datos(n, fila)
        nuevos = {k: (v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v or "") else "") if k in CAMPOS_FECHA else v.strip()[:LARGO_CAMPO.get(k, 120)]
                  for k, v in f.datos.items() if k in CAMPOS_DATOS}
        fila.datos_cifrados = n.cifrador.cifrar({**{k: actuales.get(k, "") for k in CAMPOS_DATOS},
                                                 **{k: v for k, v in nuevos.items() if v}})
        _registrar(s, q, f.profesional_id, "importar datos desde Excel")
    s.commit()
    return {"ok": True, "guardadas": len(filas)}


def _nominas(s: Session, profesional_id: int, docs: list[DocumentoPersonal], admin: bool) -> list[dict]:
    """Meses con nómina o informe. La trabajadora solo ve los que administración ha publicado."""
    filas = list(s.scalars(select(NominaMes).where(NominaMes.profesional_id == profesional_id).order_by(NominaMes.mes.desc())))
    meses = {f.mes: f for f in filas}
    for d in docs:
        if d.tipo == "nomina" and d.mes and d.mes not in meses:
            meses[d.mes] = None
    salida = []
    for mes in sorted(meses, reverse=True):
        f = meses[mes]
        if not admin and not (f and f.publicado):
            continue
        doc = next((d for d in docs if d.tipo == "nomina" and d.mes == mes), None)
        salida.append({"mes": mes, "publicado": bool(f and f.publicado), "documento_id": doc.id if doc else None,
                       **({"bruto": float(f.bruto), "ss_empresa": float(f.ss_empresa), "gastos_centro": float(f.gastos_centro),
                           "comision": float(f.comision), "jornada_horas": f.jornada_horas,
                           "objetivo_centro": float(f.objetivo_centro) if f.objetivo_centro else None,
                           "objetivo_individual": float(f.objetivo_individual) if f.objetivo_individual else None} if (f and admin) else {})})
    return salida


class DatosNomina(BaseModel):
    bruto: float = Field(default=0, ge=0, le=100000)
    ss_empresa: float = Field(default=0, ge=0, le=100000)
    gastos_centro: float = Field(default=0, ge=0, le=100000)
    comision: float = Field(default=0, ge=0, le=100000)
    jornada_horas: int = Field(default=40, ge=1, le=60)
    objetivo_centro: float | None = Field(default=None, ge=0, le=1000000)
    objetivo_individual: float | None = Field(default=None, ge=0, le=1000000)
    publicado: bool = False


@router.put("/{profesional_id}/nominas/{mes}")
def guardar_nomina(profesional_id: int, mes: str, d: DatosNomina, q: Quien = Depends(solo_admin),
                   s: Session = Depends(sesion)) -> dict:
    _prof(s, profesional_id)
    try:
        _rango(mes)
    except ValueError as e:
        raise HTTPException(400, str(e))
    f = s.scalar(select(NominaMes).where(NominaMes.profesional_id == profesional_id, NominaMes.mes == mes))
    if f is None:
        f = NominaMes(profesional_id=profesional_id, mes=mes)
        s.add(f)
    f.bruto, f.ss_empresa, f.gastos_centro, f.comision = (Decimal(str(x)) for x in (d.bruto, d.ss_empresa, d.gastos_centro, d.comision))
    f.jornada_horas, f.publicado = d.jornada_horas, d.publicado
    f.objetivo_centro = Decimal(str(d.objetivo_centro)) if d.objetivo_centro else None
    f.objetivo_individual = Decimal(str(d.objetivo_individual)) if d.objetivo_individual else None
    _registrar(s, q, profesional_id, f"nómina {mes}" + (" (publicada)" if d.publicado else ""))
    s.commit()
    return {"ok": True}


@router.get("/{profesional_id}/informe")
def informe_mensual(profesional_id: int, mes: str, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    _acceso(q, s, profesional_id)
    prof = _prof(s, profesional_id)
    try:
        _rango(mes)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if q.rol != "admin":
        f = s.scalar(select(NominaMes).where(NominaMes.profesional_id == profesional_id, NominaMes.mes == mes))
        if not (f and f.publicado):
            raise HTTPException(403, "Ese informe todavía no está publicado")
    _registrar(s, q, profesional_id, f"ver informe {mes}")
    s.commit()
    return _informe(s, prof, mes)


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
    publicados = {x.mes for x in s.scalars(select(NominaMes).where(NominaMes.profesional_id == profesional_id,
                                                                    NominaMes.publicado.is_(True)))}
    r = _resumen(del_anio, anio)
    return {
        "profesional_id": prof.id, "nombre": prof.nombre, "anio": anio, "cifrado_listo": n.cifrador is not None,
        "dias_vacaciones": fila.dias_vacaciones, "dias_asuntos": fila.dias_asuntos,
        "usados": r, "quedan_vacaciones": fila.dias_vacaciones - r["vacaciones"],
        "quedan_asuntos": fila.dias_asuntos - r["asuntos"],
        "datos": _datos(n, fila),
        "ausencias": [{"id": a.id, "desde": a.desde.isoformat(), "hasta": a.hasta.isoformat(), "tipo": a.tipo, "nota": a.nota,
                       "dias": _dias_del_anio(a, anio)} for a in todas if a.hasta.year >= anio - 1],
        "documentos": [_doc(d) for d in docs if q.rol == "admin" or d.tipo != "nomina" or d.mes in publicados],
        "nominas": _nominas(s, profesional_id, docs, q.rol == "admin"),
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
        for k in CAMPOS_FECHA:
            if limpio[k] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", limpio[k]):
                raise HTTPException(400, "Las fechas deben ser AAAA-MM-DD")
        fila.datos_cifrados = n.cifrador.cifrar(limpio)
    _registrar(s, q, profesional_id, "editar perfil")
    s.commit()
    return {"ok": True}


@router.post("/{profesional_id}/documentos")
async def subir(profesional_id: int, archivo: UploadFile = File(...), tipo: str = Form("otro"), titulo: str = Form(""),
                fecha: str = Form(""), mes: str = Form(""), ausencia_id: str = Form(""), q: Quien = Depends(solo_admin),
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
    if mes:
        try:
            _rango(mes)
        except ValueError as e:
            raise HTTPException(400, str(e))
    aus = None
    if ausencia_id:
        aus = s.get(Ausencia, int(ausencia_id)) if ausencia_id.isdigit() else None
        if aus is None or aus.profesional_id != profesional_id:
            raise HTTPException(400, "Esa ausencia no es de esta trabajadora")
    nombre = re.sub(r"[^\w .()\-]", "_", archivo.filename or f"documento.{MIMES[archivo.content_type]}")[:200]
    d = DocumentoPersonal(profesional_id=profesional_id, tipo=tipo, titulo=titulo.strip()[:200], fecha=f,
                          ausencia_id=aus.id if aus else None, mes=mes or None, nombre_archivo=nombre, tipo_mime=archivo.content_type,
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
    if q.rol != "admin" and d.tipo == "nomina":
        f = s.scalar(select(NominaMes).where(NominaMes.profesional_id == profesional_id, NominaMes.mes == d.mes))
        if not (f and f.publicado):
            raise HTTPException(403, "Esa nómina todavía no está publicada")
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
