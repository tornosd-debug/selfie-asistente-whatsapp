"""Pasa los «servicios combinados» de Koibox a servicios normales con fases.

En Koibox hay una familia «Servicios combinados» con servicios que duran todo el proceso (aplicar color,
esperar y lavar) y, aparte, los mismos servicios sueltos en su familia real. Para OlivIA son un único servicio con
tiempos muertos: aquí se dejan en su familia, con fases de trabajo y de espera, y el servicio suelto que
duplicaban se da de baja. Lo convertido queda como `gestion_local`, así que la copia de Koibox no lo deshace.

Es idempotente: solo toca lo que sigue en la familia «Servicios combinados» de Koibox.
"""

from __future__ import annotations

import logging
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .modelos import Categoria, FaseServicio, Servicio

log = logging.getLogger("selfie.nucleo.unificar")

FAMILIA_COMBINADOS = "servicios combinados"
LAVADO_MIN = 15  # lavado al final del color, como en «Lavado (Champú - Crema)»

# Servicio combinado -> servicio suelto que ya incluye, cuando el nombre no es igual
ALIAS = {
    "color hd completo": "color hd organic, completo", "color hd raiz": "color hd organic, raiz",
    "color oil completo": "color oil infusion, completo", "color oil raiz": "color oil infusion, raiz",
    "color organico completo": "color organico, completo", "color organico raiz": "color organico, raiz",
    "color con amoniaco completo": "color con amoniaco completo", "color con amoniaco raiz": "color con amoniaco raiz",
    "barro cristal": "bano de cristal con barros",
}
# Sin servicio suelto equivalente: a qué familia van, por palabras del nombre
FAMILIA_POR_PALABRA = (
    (("pestana", "lifting"), "Mirada & Hilo"),
    (("criolip",), "Corporales"),
    (("luminao", "nutricion", "beautox", "rebirth"), "Tratamientos Peluquería"),
)


def _n(texto: str | None) -> str:
    sin = "".join(c for c in unicodedata.normalize("NFD", (texto or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[()/\-]", " ", sin)).strip()


def _clave(texto: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[()/\-]", " ", _n(texto))).strip()


def _familia(s: Session, nombre: str) -> Categoria | None:
    return next((c for c in s.scalars(select(Categoria)) if _clave(c.nombre) == _clave(nombre)), None)


def unificar_combinados(s: Session) -> dict:
    """Devuelve {convertidos: [...], dados_de_baja: [...], sin_familia: [...]} (nombres, para el registro)."""
    familia = next((c for c in s.scalars(select(Categoria)) if _clave(c.nombre) == FAMILIA_COMBINADOS), None)
    resultado = {"convertidos": [], "dados_de_baja": [], "sin_familia": []}
    todos = list(s.scalars(select(Servicio).options(selectinload(Servicio.categoria), selectinload(Servicio.fases),
                                                    selectinload(Servicio.profesionales),
                                                    selectinload(Servicio.recursos))))
    sueltos = {}
    for x in todos:
        if (familia is None or x.categoria_id != familia.id) and x.activo and not x.combinado_koibox_id:
            sueltos.setdefault(_clave(x.nombre), []).append(x)
    for x in [x for x in todos if familia is not None and x.categoria_id == familia.id]:
        # Si hay varios sueltos con ese nombre, el que se reserva por internet manda para duración y datos
        repetidos = sorted(sueltos.get(_clave(ALIAS.get(_clave(x.nombre), x.nombre)), []),
                           key=lambda b: (not b.online, b.id))
        base = repetidos[0] if repetidos else None
        total = x.duracion_min or 0
        if base is not None and base.duracion_min and total > base.duracion_min:
            espera = total - base.duracion_min - LAVADO_MIN
            if espera >= 5:
                x.fases = [FaseServicio(orden=0, tipo="trabajo", nombre=base.nombre, duracion_min=base.duracion_min),
                           FaseServicio(orden=1, tipo="espera", nombre="Espera", duracion_min=espera),
                           FaseServicio(orden=2, tipo="trabajo", nombre="Lavado", duracion_min=LAVADO_MIN)]
            x.categoria_id = base.categoria_id
            for lista, destino in ((base.profesionales, x.profesionales), (base.recursos, x.recursos)):
                if not destino:
                    destino.extend(lista)
            if not x.texto_web and base.texto_web:
                x.texto_web = base.texto_web
            for b in repetidos:  # lo duplicaban: queda el servicio unificado
                b.activo = b.online = False
                b.gestion_local = True
                resultado["dados_de_baja"].append(b.nombre)
        else:
            destino = next((_familia(s, f) for palabras, f in FAMILIA_POR_PALABRA
                            if any(p in _n(x.nombre) for p in palabras)), None)
            if destino is None:
                resultado["sin_familia"].append(x.nombre)
                continue
            x.categoria_id = destino.id
            if total:
                x.fases = [FaseServicio(orden=0, tipo="trabajo", nombre=x.nombre, duracion_min=total)]
        x.gestion_local = True
        resultado["convertidos"].append(x.nombre)
    # Repaso de los ya convertidos: si quedó algún suelto duplicado sin dar de baja (mismo nombre y tiempo que su
    # primera fase, misma familia), se da de baja. Lo que ya se trató (gestion_local) no se toca.
    for x in todos:
        trabajo = [f for f in x.fases if f.tipo == "trabajo"]
        if not x.gestion_local or not x.activo or len(x.fases) != 3 or x.fases[1].tipo != "espera" or not trabajo:
            continue
        for b in todos:
            if (b is not x and b.activo and not b.gestion_local and not b.fases and b.categoria_id == x.categoria_id
                    and not b.combinado_koibox_id and _clave(b.nombre) == _clave(trabajo[0].nombre)
                    and b.duracion_min == trabajo[0].duracion_min):
                b.activo = b.online = False
                b.gestion_local = True
                resultado["dados_de_baja"].append(b.nombre)
    if resultado["convertidos"] or resultado["dados_de_baja"]:
        log.info("Servicios combinados unificados: %s; dados de baja: %s; sin familia: %s",
                 resultado["convertidos"], resultado["dados_de_baja"], resultado["sin_familia"])
    return resultado
