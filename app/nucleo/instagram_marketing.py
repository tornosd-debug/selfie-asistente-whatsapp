"""Instagram dentro de Marketing: palabras clave en comentarios (como Pulpia) y estadísticas de la cuenta.

Quien comenta una palabra clave («LÁSER») en una publicación recibe una respuesta pública corta y, además,
un mensaje privado con la información. Las palabras y los textos se editan desde Marketing › Instagram.
Instagram limita la respuesta privada a una por comentario y dentro de los 7 días siguientes.
"""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.instagram import coincide

from .api import Quien, autorizado, quien, sesion, solo_admin, permiso
from .modelos import ComentarioInstagram, Mensaje, ReglaInstagram

log = logging.getLogger("selfie.instagram")
router = APIRouter(prefix="/api/v1/marketing/instagram", tags=["marketing-instagram"])

TELEFONO = "954 42 48 13"
# Palabras y textos de partida. Sin precios ni promesas: eso lo decide el salón al editarlos.
REGLAS_INICIALES = [
    ("LASER", "¡Hola! Te acabamos de escribir por privado con la información de la depilación láser 💛",
     "¡Hola! Gracias por tu interés en la depilación láser de Selfie Beauty. Cuéntanos qué zonas te interesan "
     f"y si es tu primera vez, y te contestamos por aquí. Si prefieres llamar: {TELEFONO}."),
    ("CUERPO", "¡Hola! Te hemos escrito por privado con la información de nuestros tratamientos corporales 💛",
     "¡Hola! Gracias por escribirnos. Cuéntanos qué quieres mejorar de tu cuerpo y te explicamos qué "
     f"tratamiento te conviene. Si prefieres llamar: {TELEFONO}."),
    ("FACIAL", "¡Hola! Te acabamos de escribir por privado con la información de nuestros faciales 💛",
     "¡Hola! Gracias por tu interés en nuestros tratamientos faciales. Cuéntanos qué te gustaría mejorar "
     f"de tu piel y te recomendamos el mejor. Si prefieres llamar: {TELEFONO}."),
    ("NUTRICION", "¡Hola! Te hemos escrito por privado con la información de nutrición 💛",
     "¡Hola! Gracias por tu interés en nuestro servicio de nutrición. Cuéntanos tu objetivo y te explicamos "
     f"cómo funciona la primera consulta. Si prefieres llamar: {TELEFONO}."),
    ("PELO", "¡Hola! Te acabamos de escribir por privado con la información de peluquería 💛",
     "¡Hola! Gracias por escribirnos. Cuéntanos qué te gustaría hacerte en el pelo y te decimos cómo "
     f"reservar. Si prefieres llamar: {TELEFONO}."),
    ("CITA", "¡Hola! Te hemos escrito por privado para ayudarte a reservar 💛",
     "¡Hola! Para reservar dinos qué tratamiento quieres y qué días te vienen bien, y te ayudamos. "
     f"Si prefieres llamar: {TELEFONO}."),
]


def sembrar(s: Session) -> None:
    """La primera vez deja las palabras de partida, para que se vea cómo funciona y se editen."""
    if s.scalar(select(func.count()).select_from(ReglaInstagram)):
        return
    for palabra, publica, privado in REGLAS_INICIALES:
        s.add(ReglaInstagram(palabra=palabra, respuesta_publica=publica, mensaje_privado=privado))
    s.flush()


def buscar_regla(s: Session, texto: str) -> ReglaInstagram | None:
    for r in s.scalars(select(ReglaInstagram).where(ReglaInstagram.activa.is_(True)).order_by(ReglaInstagram.id)):
        if coincide(r.palabra, texto):
            return r
    return None


def atender_comentario(s: Session, c: dict, ig) -> dict | None:
    """Registra el comentario y, si lleva una palabra clave, contesta en público y por privado.

    Devuelve {igsid, texto, usuario} si mandó el privado (para dejarlo en el Chat), o None.
    Un comentario ya visto no se vuelve a contestar.
    """
    if s.scalar(select(ComentarioInstagram.id).where(ComentarioInstagram.comentario_id == c["id"])):
        return None
    sembrar(s)  # sin esto, si nadie abrió la pestaña las palabras de partida no existían y nada se contestaba
    regla = buscar_regla(s, c["texto"])
    fila = ComentarioInstagram(comentario_id=c["id"], igsid=c["igsid"], usuario=c.get("usuario", ""),
                               texto=c["texto"][:2000], regla_id=regla.id if regla else None,
                               palabra=regla.palabra if regla else "")
    s.add(fila)
    s.flush()
    if regla is None:
        return None
    fallos, privado = [], None
    if regla.respuesta_publica.strip():
        try:
            ig.responder_comentario(c["id"], regla.respuesta_publica)
        except httpx.HTTPError as e:
            fallos.append(f"público: {e}")
    if regla.mensaje_privado.strip():
        try:
            ig.respuesta_privada(c["id"], regla.mensaje_privado)
            privado = {"igsid": c["igsid"], "texto": regla.mensaje_privado, "usuario": c.get("usuario", "")}
        except httpx.HTTPError as e:
            fallos.append(f"privado: {e}")
    intentos = bool(regla.respuesta_publica.strip()) + bool(regla.mensaje_privado.strip())
    fila.estado = "respondido" if not fallos else ("error" if len(fallos) >= intentos else "parcial")
    fila.detalle = "; ".join(fallos)[:500]
    return privado


# --- API para la pestaña ------------------------------------------------------------------------

class ReglaDatos(BaseModel):
    palabra: str = Field(min_length=2, max_length=40)
    respuesta_publica: str = Field(default="", max_length=2000)
    mensaje_privado: str = Field(default="", max_length=1000)
    activa: bool = True


def _regla(r: ReglaInstagram, n_comentarios: int = 0) -> dict:
    return {"id": r.id, "palabra": r.palabra, "respuesta_publica": r.respuesta_publica,
            "mensaje_privado": r.mensaje_privado, "activa": r.activa, "comentarios": n_comentarios}


@router.get("/reglas", dependencies=[Depends(permiso("marketing"))])
def reglas(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    sembrar(s)
    s.commit()  # sin commit las palabras de partida solo existían en pantalla, no en la base de datos
    cuentas = dict(s.execute(select(ComentarioInstagram.regla_id, func.count()).group_by(
        ComentarioInstagram.regla_id)).all())
    return {"reglas": [_regla(r, cuentas.get(r.id, 0)) for r in s.scalars(select(ReglaInstagram).order_by(ReglaInstagram.id))]}


def _limpiar(d: ReglaDatos) -> ReglaDatos:
    palabra = " ".join(d.palabra.upper().split())
    if not palabra.replace(" ", "").isalnum():
        raise HTTPException(422, "La palabra clave solo puede llevar letras y números")
    return d.model_copy(update={"palabra": palabra})


@router.post("/reglas")
def crear_regla(datos: ReglaDatos, s: Session = Depends(sesion), _: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    d = _limpiar(datos)
    if s.scalar(select(ReglaInstagram.id).where(ReglaInstagram.palabra == d.palabra)):
        raise HTTPException(409, "Esa palabra ya existe")
    r = ReglaInstagram(**d.model_dump())
    s.add(r)
    s.commit()
    return _regla(r)


@router.put("/reglas/{rid}")
def editar_regla(rid: int, datos: ReglaDatos, s: Session = Depends(sesion), _: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    r = s.get(ReglaInstagram, rid)
    if r is None:
        raise HTTPException(404, "No existe esa palabra")
    d = _limpiar(datos)
    otra = s.scalar(select(ReglaInstagram.id).where(ReglaInstagram.palabra == d.palabra, ReglaInstagram.id != rid))
    if otra:
        raise HTTPException(409, "Esa palabra ya existe")
    for k, v in d.model_dump().items():
        setattr(r, k, v)
    s.commit()
    return _regla(r)


@router.delete("/reglas/{rid}")
def borrar_regla(rid: int, s: Session = Depends(sesion), _: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    r = s.get(ReglaInstagram, rid)
    if r is None:
        raise HTTPException(404, "No existe esa palabra")
    s.delete(r)
    s.commit()
    return {"ok": True}


@router.get("/comentarios", dependencies=[Depends(permiso("marketing"))])
def comentarios(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    filas = s.scalars(select(ComentarioInstagram).order_by(ComentarioInstagram.id.desc()).limit(50)).all()
    return {"comentarios": [{"id": c.id, "usuario": c.usuario or c.igsid, "texto": c.texto, "palabra": c.palabra,
                             "estado": c.estado, "detalle": c.detalle, "creado": c.creado.isoformat()} for c in filas]}


@router.get("/estadisticas", dependencies=[Depends(permiso("marketing"))])
def estadisticas(n=Depends(autorizado), _: Quien = Depends(quien)) -> dict:
    """Seguidores y últimas publicaciones, tal como las da Instagram. Si falta la conexión, lo dice."""
    ig = getattr(n, "instagram", None)
    if ig is None:
        return {"conectado": False}
    try:
        perfil, posts = ig.perfil(), ig.publicaciones()
    except httpx.HTTPError as e:
        log.warning("No se pudieron leer las estadísticas de Instagram: %s", e)
        return {"conectado": False, "error": "Instagram no dejó leer la cuenta (puede faltar un permiso de la app de Meta)."}
    return {"conectado": True, "usuario": perfil.get("username", ""), "seguidores": perfil.get("followers_count"),
            "siguiendo": perfil.get("follows_count"), "publicaciones": perfil.get("media_count"),
            "ultimas": [{"id": p.get("id"), "texto": (p.get("caption") or "")[:140], "tipo": p.get("media_type"),
                         "enlace": p.get("permalink"),
                         "imagen": p.get("thumbnail_url") or p.get("media_url"), "fecha": p.get("timestamp"),
                         "me_gusta": p.get("like_count"), "comentarios": p.get("comments_count")} for p in posts]}
