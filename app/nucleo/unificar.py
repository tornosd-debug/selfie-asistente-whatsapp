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
    # Servicios con fases (los de un combinado de Koibox, o ya convertidos arriba) y sus duplicados sueltos:
    #  - mismo nombre que el unificado: es el mismo servicio, se da de baja;
    #  - el servicio de su primera fase cuando es un color suelto (familia Color): ya no se reserva por internet, solo dentro del unificado.
    # Lo ya tratado (gestion_local) no se vuelve a tocar, así que reactivar uno a mano se respeta.
    for x in todos:
        trabajo = [f for f in x.fases if f.tipo == "trabajo"]
        if not x.activo or not trabajo or not any(f.tipo == "espera" for f in x.fases):
            continue
        if not (x.combinado_koibox_id or x.gestion_local):
            continue
        for b in todos:
            if b is x or not b.activo or b.gestion_local or b.fases or b.combinado_koibox_id:
                continue
            if _clave(b.nombre) == _clave(x.nombre):
                b.activo = b.online = False
                b.gestion_local = True
                resultado["dados_de_baja"].append(b.nombre)
            elif (b.online and b.categoria is not None and "color" in _clave(b.categoria.nombre)
                  and _clave(b.nombre) == _clave(trabajo[0].nombre) and b.categoria_id == x.categoria_id
                  and b.duracion_min == trabajo[0].duracion_min):
                b.online = False
                b.gestion_local = True
                resultado["dados_de_baja"].append(b.nombre)
    if resultado["convertidos"] or resultado["dados_de_baja"]:
        log.info("Servicios combinados unificados: %s; dados de baja: %s; sin familia: %s",
                 resultado["convertidos"], resultado["dados_de_baja"], resultado["sin_familia"])
    return resultado


def reparar_ocultados_de_mas(s: Session) -> int:
    """Una sola vez: el PR 101 ocultó por internet el servicio de la primera fase de cualquier combinado, no solo
    el color suelto. Aquí se devuelven los que no son de la familia Color (activos, ocultos y sin fases)."""
    from .modelos import Sincronizacion

    if s.scalar(select(Sincronizacion.id).where(Sincronizacion.tipo == "reparar_unificar_101").limit(1)):
        return 0
    todos = list(s.scalars(select(Servicio).options(selectinload(Servicio.categoria), selectinload(Servicio.fases))))
    n = 0
    for x in todos:
        trabajo = [f for f in x.fases if f.tipo == "trabajo"]
        if not x.combinado_koibox_id or not trabajo or not x.activo:
            continue
        for b in todos:
            if (b is not x and b.activo and not b.online and b.gestion_local and not b.fases and not b.combinado_koibox_id
                    and _clave(b.nombre) == _clave(trabajo[0].nombre) and b.categoria_id == x.categoria_id
                    and b.duracion_min == trabajo[0].duracion_min
                    and not (b.categoria is not None and "color" in _clave(b.categoria.nombre))):
                b.online, b.gestion_local = True, False
                n += 1
    s.add(Sincronizacion(tipo="reparar_unificar_101", ok=True, elementos=n))
    return n


# Pedido de david (2026-12-20): los de 10 min de Lifting y Permanente de pestaña desaparecen; quedan los de 40 y 50 min
SUELTOS_DE_PESTANAS_A_RETIRAR = ("lifting de pestana", "lifting + tinte pestana", "permanente pestana",
                                 "permanente pestana + tinte")


def retirar_pestanas_de_10_min(s: Session) -> int:
    """Una sola vez: da de baja los Lifting y Permanente de pestaña de 10 min, que duplican a los de 40-70 min."""
    from .modelos import Sincronizacion

    if s.scalar(select(Sincronizacion.id).where(Sincronizacion.tipo == "retirar_pestanas_10").limit(1)):
        return 0
    n = 0
    for x in s.scalars(select(Servicio).where(Servicio.activo.is_(True), Servicio.duracion_min == 10)):
        if _clave(x.nombre) in SUELTOS_DE_PESTANAS_A_RETIRAR:
            x.activo = x.online = False
            x.gestion_local = True
            n += 1
    s.add(Sincronizacion(tipo="retirar_pestanas_10", ok=True, elementos=n))
    return n


def unir_firmes(s: Session) -> int:
    """Una sola vez (david 2026-12-23): «Abdomen/Brazos/Gluteos/Piernas Firme(s)» son tres partes sueltas en Koibox
    (1/3 el tratamiento, 2/3 retirar BodySculpt, 3/3 retirar presoterapia). El servicio dura la suma de todas."""
    from .modelos import Sincronizacion

    if s.scalar(select(Sincronizacion.id).where(Sincronizacion.tipo == "unir_firmes").limit(1)):
        return 0
    todos = list(s.scalars(select(Servicio).options(selectinload(Servicio.fases)).where(Servicio.activo.is_(True))))
    n = 0
    for x in todos:
        m = re.fullmatch(r"(\w+) firmes?", _clave(x.nombre))
        if not m or x.fases or x.combinado_koibox_id:
            continue
        base = m.group(1)
        def parte(n_parte: str):
            return next((b for b in todos if b is not x and _clave(b.nombre).startswith(f"{base} firme")
                         and f" {n_parte} " in f" {_clave(b.nombre)} "), None)
        sculpt, preso = parte("2 3"), parte("3 3")
        if not sculpt or not preso:
            continue
        x.fases = [FaseServicio(orden=0, tipo="trabajo", nombre=x.nombre, duracion_min=x.duracion_min),
                   FaseServicio(orden=1, tipo="trabajo", nombre="Retirar BodySculpt", duracion_min=sculpt.duracion_min or 5),
                   FaseServicio(orden=2, tipo="trabajo", nombre="Retirar presoterapia", duracion_min=preso.duracion_min or 5)]
        x.duracion_min = sum(f.duracion_min for f in x.fases)
        x.gestion_local = True
        n += 1
    s.add(Sincronizacion(tipo="unir_firmes", ok=True, elementos=n))
    return n
