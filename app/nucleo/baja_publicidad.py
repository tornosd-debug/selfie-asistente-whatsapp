"""Baja de la publicidad por WhatsApp: la clienta responde «BAJA» a un mensaje comercial y se le quita el permiso.

Los avisos de sus citas no son publicidad y siguen llegando. La línea «responde BAJA» la incluye quien manda
el envío (hoy, los vídeos de david). LSSI art. 21: cada comunicación comercial debe
ofrecer una forma sencilla y gratuita de oponerse; esta es esa forma.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from sqlalchemy import and_, or_, select

from .modelos import Clienta
from .sync import normalizar_movil

RESPUESTA_BAJA = "Hecho ✅ No te enviaremos más publicidad. Los avisos de tus citas sí te seguirán llegando."

_PETICIONES = (
    r"baja", r"stop", r"darme de baja", r"dame de baja", r"dar de baja", r"quiero la baja", r"quiero darme de baja",
    r"no quiero (recibir )?(mas )?(publicidad|mensajes|ofertas|promociones|novedades)",
    r"(no )?(me )?(mandeis|enviéis|enviais|mandes|envies) (mas )?(publicidad|mensajes|ofertas)",
    r"no mas (publicidad|mensajes|ofertas)", r"cancelar (la )?(publicidad|suscripcion)",
)


def _plano(texto: str) -> str:
    sin = unicodedata.normalize("NFD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", sin.lower())).strip()


def es_baja(texto: str) -> bool:
    """Solo mensajes cortos que sean una petición de baja (no «voy a darme de baja del gimnasio»)."""
    t = _plano(texto)
    if not t or len(t.split()) > 8:
        return False
    return any(re.fullmatch(p, t) for p in _PETICIONES)


def dar_de_baja(n, telefono: str) -> int:
    """Quita el permiso de publicidad a las fichas con ese móvil. Devuelve cuántas cambió."""
    tel = normalizar_movil(telefono)
    if not tel:
        return 0
    cambiadas = 0
    with n.sesiones() as s:
        candidatas = s.scalars(select(Clienta).where(or_(
            Clienta.movil_normalizado == tel, and_(Clienta.movil_normalizado == "", Clienta.movil != ""))))
        for c in candidatas:
            if normalizar_movil(c.movil) != tel:
                continue
            if c.acepta_email or c.acepta_sms:
                c.acepta_email = c.acepta_sms = False
                cambiadas += 1
            nota = f"{date.today().isoformat()}: pidió la baja de la publicidad por WhatsApp."
            c.notas = (c.notas + "\n" if c.notas else "") + nota
        s.commit()
    return cambiadas
