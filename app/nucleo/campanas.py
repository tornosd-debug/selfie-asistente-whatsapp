"""Calendario de campañas de marketing: propone qué anunciar y cuándo (fechas comerciales, festivos del centro e
histórico de ventas de los últimos años) y genera los anuncios de cada campaña (ver anuncios.py).

Todo es calculado, sin IA ni coste: la IA solo entra si se pulsa «Redactar con IA» (unos céntimos). Nada se publica
solo: el equipo revisa la propuesta, la aprueba y comparte el anuncio. La única excepción es el banner de la web, que
sale mientras dure una campaña aprobada con «Mostrar en la web» marcado.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import anthropic
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from .api import Quien, nucleo_actual, permiso, quien, sesion
from .modelos import Campana, DiaEspecial, LineaVenta, Venta
from . import anuncios

log = logging.getLogger("selfie.nucleo.campanas")
router = APIRouter(prefix="/api/v1/marketing/campanas", tags=["marketing"])
publico = APIRouter(prefix="/api/v1/publico", tags=["publico"])
ZONA = ZoneInfo("Europe/Madrid")
MESES = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
HORIZONTE_DIAS = 150  # hasta dónde se proponen campañas
ANIOS_HISTORICO = 3
TARJETA = "Tarjeta regalo"

# foco → foto del centro (se mira el texto del servicio/categoría)
_FOTO_POR_PALABRA = [
    (("laser", "depil", "ipl", "luz pulsada", "leaxer"), "depilacion-laser"),
    (("una", "manicur", "pedicur", "semiperm", "acril", "gel"), "unas"),
    (("ceja", "pestan", "lifting", "microblad", "lash"), "cejas-y-pestanas"),
    (("peluq", "corte", "color", "mechas", "tinte", "keratin", "alisado", "peinado", "mecha"), "peluqueria"),
    (("facial", "rostro", "hidra", "peeling", "limpieza", "antiedad", "dermapen", "microneedling", "radiofrec"), "estetica-facial"),
    (("corporal", "criolip", "presoter", "masaje", "celulit", "reductor", "madero", "onda", "cuerpo", "body"), "estetica-corporal"),
]


def _plano(t: str) -> str:
    return unicodedata.normalize("NFD", (t or "").lower()).encode("ascii", "ignore").decode()


def foto_de(foco: str, por_defecto: str = "centro-salon") -> str:
    p = _plano(foco)
    for palabras, foto in _FOTO_POR_PALABRA:
        if any(w in p for w in palabras):
            return foto
    return por_defecto


# --- Fechas señaladas ----------------------------------------------------------------------

def _pascua(a: int) -> date:
    """Domingo de Pascua (algoritmo anónimo gregoriano)."""
    g, c = a % 19, a // 100
    h = (c - c // 4 - (8 * c + 13) // 25 + 19 * g + 15) % 30
    i = h - (h // 28) * (1 - (h // 28) * (29 // (h + 1)) * ((21 - g) // 11))
    j = (a + a // 4 + i + 2 - c + c // 4) % 7
    l = i - j
    mes = 3 + (l + 40) // 44
    return date(a, mes, l + 28 - 31 * (mes // 4))


def _dia_semana(a: int, mes: int, semana: int, dia: int) -> date:
    """La `semana`-ésima ocurrencia (1..) de `dia` (0 = lunes) del mes."""
    d = date(a, mes, 1)
    d += timedelta(days=(dia - d.weekday()) % 7 + 7 * (semana - 1))
    return d


# clave, título, día, días de antelación, foco por defecto, ¿es de regalo?, gancho, subtítulo, texto
_BASE = {
    "reyes": ("Reyes Magos", lambda a: date(a, 1, 5), 21, TARJETA, "Regala belleza estos Reyes", "La tarjeta regalo que siempre acierta",
              "Este año los Reyes llegan con regalo de belleza ✨ La tarjeta regalo de Selfie Beauty vale para cualquier tratamiento, y tú pones el importe."),
    "ano-nuevo": ("Año nuevo, piel nueva", lambda a: date(a, 1, 12), 10, "Tratamiento facial", "Empieza el año cuidándote", "Tu primer plan del año",
                  "Enero es el mes perfecto para empezar cuidándote ✨ Pide cita para {foco} y empieza el año con buen pie."),
    "san-valentin": ("San Valentín", lambda a: date(a, 2, 14), 14, TARJETA, "Regala (o regálate) belleza", "San Valentín en Selfie Beauty",
                     "San Valentín es el 14 de febrero 💕 Sorprende con una tarjeta regalo o regálate un momento para ti."),
    "mujer": ("Día de la Mujer", lambda a: date(a, 3, 8), 7, "Tratamiento facial", "Un día para ti", "8 de marzo: tómate tu tiempo",
              "El 8 de marzo, un rato solo para ti 💜 Reserva {foco} y date el cuidado que te mereces."),
    "padre": ("Día del Padre", lambda a: date(a, 3, 19), 12, TARJETA, "Regala cuidado a papá", "Tarjeta regalo para el Día del Padre",
              "El 19 de marzo, regálale a papá un rato de cuidado 💙 Tarjeta regalo con el importe que quieras."),
    "semana-santa": ("Semana Santa", lambda a: _pascua(a) - timedelta(days=7), 14, "Manicura y pedicura", "Tus manos y tus cejas, listas", "Semana Santa en Selfie Beauty",
                     "Llega la Semana Santa y toca lucir 🙌 Reserva {foco} y ven perfecta a procesiones y estrenos."),
    "madre": ("Día de la Madre", lambda a: _dia_semana(a, 5, 1, 6), 21, TARJETA, "Regala belleza a mamá", "Tarjeta regalo para el Día de la Madre",
              "El Día de la Madre es el primer domingo de mayo 🌷 Regálale un tratamiento de los que no se hace ella misma: tarjeta regalo con el importe que quieras."),
    "operacion-verano": ("Operación verano", lambda a: date(a, 6, 1), 40, "Tratamiento corporal", "El verano se prepara ahora", "Corporal y depilación, a tiempo",
                         "Quedan pocas semanas para el verano ☀️ Empieza ya con {foco} y llega a la playa como quieres."),
    "vacaciones": ("Antes de vacaciones", lambda a: date(a, 7, 10), 14, "Pestañas y uñas", "Prepárate para las vacaciones", "Que no te falte nada en la maleta",
                   "¿Vacaciones a la vista? 🌴 Deja listas pestañas, uñas y cejas con {foco} antes de irte."),
    "vuelta": ("Vuelta a la rutina", lambda a: date(a, 9, 8), 14, "Tratamiento facial", "Septiembre: vuelve a cuidarte", "Repara la piel del verano",
               "Septiembre llega y la piel lo nota 🍂 Pide cita para {foco} y recupera la rutina con buen pie."),
    "laser-otono": ("Empieza la depilación láser", lambda a: date(a, 10, 1), 21, "Depilación láser", "Otoño: el mejor momento para el láser", "Empieza ahora y llega al verano sin pelos",
                    "Otoño-invierno es la época ideal para empezar la depilación láser ❄️ Con {foco} llegas al verano sin preocuparte."),
    "black-friday": ("Black Friday", lambda a: _dia_semana(a, 11, 4, 4), 10, TARJETA, "Black Friday en Selfie Beauty", "Aprovecha antes de que acabe",
                     "Esta semana es Black Friday 🖤 Mira lo que hemos preparado y reserva antes de que se acabe."),
    "navidad": ("Navidad: tarjeta regalo", lambda a: date(a, 12, 23), 23, TARJETA, "Regala belleza esta Navidad", "La tarjeta regalo de Selfie Beauty",
                "Esta Navidad regala algo que se disfruta 🎁 Tarjeta regalo de Selfie Beauty con el importe que quieras, lista en minutos."),
    "nochevieja": ("Nochevieja", lambda a: date(a, 12, 31), 12, "Peluquería y uñas", "Entra en el año nuevo brillando", "Peinado, uñas y maquillaje para Nochevieja",
                   "Nochevieja se acerca 🥂 Reserva {foco} cuanto antes: los huecos de última hora vuelan."),
}


def _nombre_mes(m: int) -> str:
    return MESES[m]


def _euros(x) -> str:
    n = round(float(x))
    return f"{n:,}".replace(",", ".") + " €"


# --- Histórico de ventas -------------------------------------------------------------------

def historico(s: Session, hoy: date) -> dict:
    """Ventas por mes y por categoría de los últimos años (sin tarjetas regalo, que no son un servicio)."""
    desde = datetime(hoy.year - ANIOS_HISTORICO, hoy.month, 1, tzinfo=ZONA)
    filas = s.execute(select(Venta.fecha, LineaVenta.categoria, LineaVenta.concepto, LineaVenta.total, LineaVenta.tipo)
                      .join(Venta, Venta.id == LineaVenta.venta_id).where(Venta.fecha >= desde)).all()
    por_mes: dict[tuple[int, int], Decimal] = defaultdict(Decimal)
    por_cat: dict[int, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    por_serv: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for f, cat, conc, total, tipo in filas:
        if tipo == "tarjeta_regalo" or "tarjeta regalo" in _plano(conc):
            continue
        f = f.astimezone(ZONA) if f.tzinfo else f
        # el mes en curso está a medias y distorsionaría la media
        if (f.year, f.month) == (hoy.year, hoy.month):
            continue
        t = Decimal(total or 0)
        por_mes[(f.year, f.month)] += t
        nombre_cat = (cat or "").strip() or (conc or "").strip()
        por_cat[f.month][nombre_cat] += t
        por_serv[nombre_cat][(conc or "").strip()] += t
    medias: dict[int, float] = {}
    for m in range(1, 13):
        vals = [float(v) for (a, mm), v in por_mes.items() if mm == m and v > 0]
        if vals:
            medias[m] = sum(vals) / len(vals)
    media_global = sum(medias.values()) / len(medias) if medias else 0
    indice = {m: (medias[m] / media_global if media_global else 1) for m in medias}
    anios = {m: sorted(a for (a, mm) in por_mes if mm == m) for m in range(1, 13)}
    return {"medias": medias, "indice": indice, "por_cat": por_cat, "por_serv": por_serv, "anios": anios,
            "hay": bool(por_mes)}


def _top_cat(h: dict, mes: int, palabras: tuple[str, ...] = (), n: int = 3) -> list[tuple[str, Decimal]]:
    cats = h["por_cat"].get(mes, {})
    if palabras:
        cats = {k: v for k, v in cats.items() if any(p in _plano(k) for p in palabras)}
    return sorted(((k, v) for k, v in cats.items() if v > 0), key=lambda kv: -kv[1])[:n]


def _servicio_estrella(h: dict, categoria: str) -> str:
    servs = h["por_serv"].get(categoria, {})
    if not servs:
        return categoria
    return max(servs.items(), key=lambda kv: kv[1])[0] or categoria


def _frase_historico(h: dict, mes: int, top: list[tuple[str, Decimal]]) -> str:
    if not h["hay"] or mes not in h["medias"]:
        return "Todavía no hay histórico de ventas de ese mes."
    ind = h["indice"][mes]
    anios = ", ".join(str(a) for a in h["anios"][mes])
    dif = round((ind - 1) * 100)
    tendencia = (f"{abs(dif)} % por encima de un mes normal" if dif >= 5 else
                 f"{abs(dif)} % por debajo de un mes normal" if dif <= -5 else "un mes normal")
    frase = f"{_nombre_mes(mes).capitalize()} ({anios}): se factura de media {_euros(h['medias'][mes])}, {tendencia}."
    if top:
        frase += " Lo que más se vende: " + ", ".join(f"{k} ({_euros(v)})" for k, v in top) + "."
    return frase


# --- Propuestas ----------------------------------------------------------------------------

def _rellenar(plantilla: str, c: dict) -> str:
    return re.sub(r"\s+", " ", plantilla.replace("{foco}", c["foco"].lower() if c["foco"] != TARJETA else "la tarjeta regalo")).strip()


def _cierre(texto: str) -> str:
    return (texto + "\n\n📍 Selfie Beauty · Nervión, Sevilla\n📲 Reserva en selfie-beauty.com o por WhatsApp 954 424 813")


def _proponer_fecha(h: dict, clave: str, a: int, hoy: date) -> dict | None:
    titulo, dia, antelacion, foco_def, gancho, subtitulo, texto = _BASE[clave]
    evento = dia(a)
    inicio = evento - timedelta(days=antelacion)
    if evento < hoy:
        return None
    mes = evento.month
    # si el foco por defecto es un servicio, se afina con lo que de verdad se vende ese mes en ese terreno
    foco = foco_def
    palabras = ()
    if foco_def != TARJETA:
        palabras = tuple(w for ws, _ in _FOTO_POR_PALABRA if any(w2 in _plano(foco_def) for w2 in ws) for w in ws) or ()
    top = _top_cat(h, mes, palabras) if palabras else _top_cat(h, mes)
    if foco_def != TARJETA and top:
        foco = _servicio_estrella(h, top[0][0])
    foto = foto_de(foco) if foco_def != TARJETA else "centro-salon"
    ficha = {"foco": foco}
    c = {
        "clave": f"{clave}-{a}", "tipo": "fecha", "titulo": titulo, "evento": evento, "inicio": inicio, "fin": evento,
        "foco": foco, "foto": foto, "gancho": gancho, "oferta": "",
        "texto": _cierre(_rellenar(texto, ficha)),
        "motivo": _frase_historico(h, mes, _top_cat(h, mes)),
        "datos": {"subtitulo": subtitulo},
    }
    if foco_def == TARJETA:
        c["motivo"] += " Fecha de regalo: la tarjeta regalo es lo que más funciona."
    return c


def _proponer_empuje(h: dict, a: int, mes: int, hoy: date) -> dict | None:
    """Mes flojo (por debajo del 90 % de lo normal): campaña de empuje con el servicio que más cae ese mes."""
    if mes not in h["indice"] or h["indice"][mes] >= 0.9:
        return None
    primero = date(a, mes, 1)
    inicio, fin = primero - timedelta(days=7), primero + timedelta(days=14)
    if fin < hoy:
        return None
    tot_cat: dict[str, Decimal] = defaultdict(Decimal)
    for m in h["por_cat"]:
        for k, v in h["por_cat"][m].items():
            tot_cat[k] += v
    total = sum(tot_cat.values()) or Decimal(1)
    delmes = h["por_cat"].get(mes, {})
    total_mes = sum(delmes.values()) or Decimal(1)
    # categoría importante en el año cuyo peso cae más en este mes
    candidatas = [(k, (delmes.get(k, Decimal(0)) / total_mes) / (v / total)) for k, v in tot_cat.items()
                  if v / total >= Decimal("0.04")]
    if not candidatas:
        return None
    cat = min(candidatas, key=lambda kv: kv[1])[0]
    foco = _servicio_estrella(h, cat)
    nombre = _nombre_mes(mes)
    dif = round((1 - h["indice"][mes]) * 100)
    return {
        "clave": f"empuje-{a}-{mes:02d}", "tipo": "empuje", "titulo": f"Empuje de {nombre}", "evento": primero, "inicio": inicio,
        "fin": fin, "foco": foco, "foto": foto_de(foco), "gancho": f"Este {nombre}, {foco.lower()}",
        "oferta": "", "texto": _cierre(f"{nombre.capitalize()} es un buen momento para cuidarte con calma ✨ Reserva {foco.lower()} y elige el hueco que mejor te venga."),
        "motivo": (f"{nombre.capitalize()} es un mes flojo: se factura un {dif} % menos que un mes normal. "
                   f"«{cat}» pesa menos en ese mes que en el resto del año: es donde más hueco hay para empujar."),
        "datos": {"subtitulo": "Elige tu hueco, tenemos disponibilidad"},
    }


def _feria(s: Session, a: int, hoy: date, h: dict) -> list[dict]:
    """La Feria u otros días señalados del centro que estén cargados en el calendario de festivos."""
    salida = []
    for d in s.scalars(select(DiaEspecial)):
        if "feria" not in _plano(d.nombre) or d.fecha is None or d.fecha < hoy or d.fecha.year != a:
            continue
        clave = f"feria-{d.fecha.isoformat()}"
        top = _top_cat(h, d.fecha.month, ("peluq", "una", "manicur", "pedicur", "ceja", "pestan", "maquill"))
        foco = _servicio_estrella(h, top[0][0]) if top else "Peluquería y uñas"
        salida.append({
            "clave": clave, "tipo": "fecha", "titulo": d.nombre, "evento": d.fecha, "inicio": d.fecha - timedelta(days=12),
            "fin": d.fecha, "foco": foco, "foto": foto_de(foco, "peluqueria"), "gancho": "Luce tu mejor look en la Feria",
            "oferta": "", "texto": _cierre(f"¡Llega la Feria! 💃 Reserva {foco.lower()} cuanto antes: la semana de antes se llena."),
            "motivo": _frase_historico(h, d.fecha.month, top) + f" Está en tu calendario de festivos: {d.nombre}.",
            "datos": {"subtitulo": "Peinado, uñas y cejas para la Feria"},
        })
    return salida


def asegurar_propuestas(s: Session, hoy: date | None = None) -> int:
    """Crea las propuestas que falten para los próximos meses (idempotente: cada clave solo una vez)."""
    hoy = hoy or datetime.now(ZONA).date()
    limite = hoy + timedelta(days=HORIZONTE_DIAS)
    h = historico(s, hoy)
    nuevas: list[dict] = []
    for a in (hoy.year, hoy.year + 1):
        for clave in _BASE:
            p = _proponer_fecha(h, clave, a, hoy)
            if p:
                nuevas.append(p)
        nuevas += _feria(s, a, hoy, h)
        for mes in range(1, 13):
            if date(a, mes, 1) >= hoy.replace(day=1):
                p = _proponer_empuje(h, a, mes, hoy)
                if p:
                    nuevas.append(p)
    existentes = set(s.scalars(select(Campana.clave)))
    n = 0
    for p in nuevas:
        if p["clave"] in existentes or p["inicio"] > limite:
            continue
        s.add(Campana(**p))
        n += 1
    if n:
        s.commit()
    return n


# --- API -----------------------------------------------------------------------------------

# Periodos antes de que arranque la campaña, en días: se crea el anuncio, se prepara y produce (imprimir, grabar,
# programar) y se pone en marcha (publicar, colocar el cartel, avisar al equipo). Se pueden cambiar en cada campaña.
FASES = (("creacion", "Creación"), ("ejecucion", "Ejecución"), ("puesta", "Puesta en marcha"))
DIAS_FASES = {"fecha": (14, 7, 3), "empuje": (10, 5, 2), "manual": (7, 3, 1)}


def _dias_fases(c: Campana) -> tuple[int, int, int]:
    por_defecto = DIAS_FASES.get(c.tipo, DIAS_FASES["fecha"])
    guardados = (c.datos or {}).get("fases") or {}
    return tuple(max(0, min(60, int(guardados.get(k, por_defecto[i])))) for i, (k, _) in enumerate(FASES))


def fases(c: Campana) -> list[dict]:
    """Creación → ejecución → puesta en marcha, seguidas y acabando el día antes de empezar la campaña."""
    dias = _dias_fases(c)
    fin = c.inicio - timedelta(days=1)
    salida = []
    for (clave, nombre), n in reversed(list(zip(FASES, dias))):
        if n == 0:
            continue
        desde = fin - timedelta(days=n - 1)
        salida.append({"id": clave, "nombre": nombre, "dias": n, "desde": desde.isoformat(), "hasta": fin.isoformat()})
        fin = desde - timedelta(days=1)
    return list(reversed(salida))


def _arranque(c: Campana) -> date:
    """Primer día de trabajo de la campaña (el inicio de su primera fase)."""
    return c.inicio - timedelta(days=sum(_dias_fases(c)))


def _dic(c: Campana) -> dict:
    return {"id": c.id, "clave": c.clave, "tipo": c.tipo, "titulo": c.titulo, "evento": c.evento.isoformat() if c.evento else None,
            "inicio": c.inicio.isoformat(), "fin": c.fin.isoformat(), "foco": c.foco, "foto": c.foto, "gancho": c.gancho,
            "subtitulo": (c.datos or {}).get("subtitulo", ""), "texto": c.texto, "oferta": c.oferta, "motivo": c.motivo,
            "estado": c.estado, "web": c.web, "foto_propia": c.foto_propia is not None, "canva": (c.datos or {}).get("canva", ""),
            "fases": fases(c), "dias_fases": dict(zip((k for k, _ in FASES), _dias_fases(c)))}


@router.get("", dependencies=[Depends(permiso("marketing"))])
def calendario(mes: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
               anio: int | None = Query(default=None, ge=2000, le=2100), s: Session = Depends(sesion)) -> dict:
    """Un mes (`mes=2027-05`) o el año entero (`anio=2027`): campañas, festivos y propuestas por decidir."""
    hoy = datetime.now(ZONA).date()
    asegurar_propuestas(s, hoy)
    if anio:
        primero, siguiente = date(anio, 1, 1), date(anio + 1, 1, 1)
    else:
        primero = date.fromisoformat(f"{mes}-01") if mes else hoy.replace(day=1)
        siguiente = (primero.replace(day=28) + timedelta(days=4)).replace(day=1)
    camp = [c for c in s.scalars(select(Campana).where(Campana.inicio < siguiente + timedelta(days=130), Campana.fin >= primero,
                                                       Campana.estado != "descartada").order_by(Campana.inicio))
            if _arranque(c) < siguiente]
    ahora = [c for c in s.scalars(select(Campana).where(Campana.estado != "descartada", Campana.fin >= hoy,
                                                        Campana.inicio < hoy + timedelta(days=130)).order_by(Campana.inicio))
             if _arranque(c) <= hoy <= c.fin]
    dias = []
    for d in s.scalars(select(DiaEspecial)):
        fechas = [d.fecha] if d.fecha else []
        if d.mes_dia:
            for a in range(primero.year, siguiente.year + 1):
                try:
                    fechas.append(date(a, int(d.mes_dia[:2]), int(d.mes_dia[3:])))
                except ValueError:
                    pass
        dias += [{"fecha": f.isoformat(), "nombre": d.nombre, "tipo": d.tipo} for f in fechas if primero <= f < siguiente]
    por_decidir = s.scalars(select(Campana).where(Campana.estado == "propuesta", Campana.fin >= hoy)
                            .order_by(Campana.inicio).limit(12)).all()
    h = historico(s, hoy)
    return {
        "mes": primero.isoformat()[:7], "anio": anio, "hoy": hoy.isoformat(), "campanas": [_dic(c) for c in camp], "dias": dias,
        "ahora": [{**_dic(c), "fase_actual": next((f["nombre"] for f in fases(c) if f["desde"] <= hoy.isoformat() <= f["hasta"]),
                                                  "En marcha")} for c in ahora],
        "por_decidir": [_dic(c) for c in por_decidir],
        "estacionalidad": [{"mes": m, "indice": round(h["indice"][m], 2), "media": round(h["medias"][m])} for m in sorted(h["indice"])],
        "fotos": [{"clave": k, "nombre": v} for k, v in anuncios.NOMBRES_FOTO.items()],
    }


class CampanaDatos(BaseModel):
    titulo: str | None = Field(default=None, max_length=160)
    inicio: date | None = None
    fin: date | None = None
    foco: str | None = Field(default=None, max_length=160)
    foto: str | None = Field(default=None, max_length=40)
    gancho: str | None = Field(default=None, max_length=160)
    subtitulo: str | None = Field(default=None, max_length=200)
    texto: str | None = Field(default=None, max_length=2000)
    oferta: str | None = Field(default=None, max_length=120)
    estado: str | None = Field(default=None, pattern="^(propuesta|aprobada|descartada)$")
    web: bool | None = None
    canva: str | None = Field(default=None, max_length=300)  # enlace al diseño de esta campaña en Canva
    dias_creacion: int | None = Field(default=None, ge=0, le=60)
    dias_ejecucion: int | None = Field(default=None, ge=0, le=60)
    dias_puesta: int | None = Field(default=None, ge=0, le=60)


def _aplicar(c: Campana, d: CampanaDatos) -> None:
    for k in ("titulo", "inicio", "fin", "foco", "foto", "gancho", "texto", "oferta", "estado", "web"):
        v = getattr(d, k)
        if v is not None:
            setattr(c, k, v.strip() if isinstance(v, str) else v)
    if d.subtitulo is not None:
        c.datos = {**(c.datos or {}), "subtitulo": d.subtitulo.strip()}
    if any(x is not None for x in (d.dias_creacion, d.dias_ejecucion, d.dias_puesta)):
        actuales = dict(zip((k for k, _ in FASES), _dias_fases(c)))
        nuevos = {"creacion": d.dias_creacion, "ejecucion": d.dias_ejecucion, "puesta": d.dias_puesta}
        c.datos = {**(c.datos or {}), "fases": {k: (nuevos[k] if nuevos[k] is not None else actuales[k]) for k in actuales}}
    if d.canva is not None:
        enlace = d.canva.strip()
        if enlace and not re.match(r"^https://([a-z0-9-]+\.)?canva\.(com|link)/", enlace):
            raise HTTPException(422, "El enlace debe ser de Canva (https://www.canva.com/...)")
        c.datos = {**(c.datos or {}), "canva": enlace}
    if d.foto is not None and d.foto not in anuncios.FOTOS:
        raise HTTPException(422, "Esa foto no existe")
    if c.fin < c.inicio:
        raise HTTPException(422, "La campaña no puede acabar antes de empezar")


@router.post("", status_code=201, dependencies=[Depends(permiso("marketing"))])
def crear(datos: CampanaDatos, s: Session = Depends(sesion)) -> dict:
    if not datos.titulo or not datos.inicio or not datos.fin:
        raise HTTPException(422, "Faltan título y fechas")
    c = Campana(clave=f"manual-{datetime.now(ZONA):%Y%m%d%H%M%S%f}", tipo="manual", titulo=datos.titulo, inicio=datos.inicio,
                fin=datos.fin, foto="centro-salon", estado="aprobada")
    _aplicar(c, datos)
    c.gancho = c.gancho or c.titulo
    s.add(c)
    s.commit()
    return _dic(c)


def _campana(s: Session, cid: int) -> Campana:
    c = s.get(Campana, cid)
    if c is None:
        raise HTTPException(404, "No existe esa campaña")
    return c


@router.put("/{cid}", dependencies=[Depends(permiso("marketing"))])
def editar(cid: int, datos: CampanaDatos, s: Session = Depends(sesion)) -> dict:
    c = _campana(s, cid)
    _aplicar(c, datos)
    if c.estado != "aprobada":
        c.web = False
    s.commit()
    return _dic(c)


@router.post("/{cid}/foto", dependencies=[Depends(permiso("marketing"))])
async def subir_foto(cid: int, request: Request, s: Session = Depends(sesion)) -> dict:
    """Foto propia para los anuncios de esta campaña: el cuerpo es la imagen (JPEG, PNG o WebP, hasta 12 MB)."""
    c = _campana(s, cid)
    crudo = await request.body()
    if not crudo or len(crudo) > 12_000_000:
        raise HTTPException(413, "La foto debe pesar menos de 12 MB")
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(crudo))).convert("RGB")
    except Exception:
        raise HTTPException(422, "Eso no parece una foto (usa JPG, PNG o WebP)")
    im.thumbnail((1600, 1600))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    c.foto_propia = buf.getvalue()
    s.commit()
    return _dic(c)


@router.delete("/{cid}/foto", dependencies=[Depends(permiso("marketing"))])
def quitar_foto(cid: int, s: Session = Depends(sesion)) -> dict:
    c = _campana(s, cid)
    c.foto_propia = None
    s.commit()
    return _dic(c)


@router.get("/{cid}/anuncio", dependencies=[Depends(permiso("marketing"))])
def anuncio(cid: int, formato: str = Query(pattern="^(feed|story|cartel|tv|web)$"), s: Session = Depends(sesion)) -> Response:
    c = _campana(s, cid)
    cuerpo, tipo, ext = anuncios.imagen(_para_anuncio(c), formato)
    return Response(cuerpo, media_type=tipo, headers={"Content-Disposition": f'inline; filename="{c.clave}-{formato}.{ext}"'})


@router.get("/{cid}/video", dependencies=[Depends(permiso("marketing"))])
def video(cid: int, formato: str = Query(default="story", pattern="^(story|tv)$"), s: Session = Depends(sesion)) -> Response:
    c = _campana(s, cid)
    try:
        cuerpo = anuncios.video(_para_anuncio(c), formato)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    return Response(cuerpo, media_type="video/mp4", headers={"Content-Disposition": f'inline; filename="{c.clave}-{formato}.mp4"'})


def _para_anuncio(c: Campana) -> dict:
    return {"titulo": c.titulo, "gancho": c.gancho, "subtitulo": (c.datos or {}).get("subtitulo", ""),
            "foco": "" if c.foco == TARJETA else c.foco, "oferta": c.oferta, "foto": c.foto, "foto_bytes": c.foto_propia}


INSTRUCCIONES_REDACTAR = (
    "Eres la community manager de Selfie Beauty, un centro de estética y peluquería en Nervión (Sevilla). Escribes en español de "
    "España, tuteando, cercana y elegante, sin tecnicismos ni promesas médicas (nada de «elimina», «cura», «garantizado»), sin "
    "inventar precios, descuentos ni datos que no te den. Responde SOLO un JSON con tres claves: «gancho» (titular de 3 a 8 palabras, "
    "sin punto final), «subtitulo» (una línea de menos de 60 caracteres) y «texto» (el pie del post de Instagram: 2 o 3 frases con "
    "algún emoji y una llamada a reservar; añade una línea con 3 o 4 hashtags; no pongas teléfono ni web: se añaden aparte)."
)


@router.post("/{cid}/redactar", dependencies=[Depends(permiso("marketing"))])
def redactar(cid: int, s: Session = Depends(sesion)) -> dict:
    """Escribe de nuevo el titular y el texto con IA (unos céntimos). Devuelve la propuesta: no la guarda."""
    c = _campana(s, cid)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "Falta ANTHROPIC_API_KEY en el servidor")
    modelo = os.environ.get("CLAUDE_MODEL", Settings.claude_model)
    peticion = (f"Campaña: {c.titulo}\nFecha señalada: {c.evento or 'ninguna'} (campaña del {c.inicio} al {c.fin})\n"
                f"Qué anunciar: {c.foco or 'el centro en general'}\nOferta (decidida por el equipo): {c.oferta or 'ninguna, no inventes ninguna'}\n"
                f"Por qué se propone: {c.motivo}")
    try:
        r = anthropic.Anthropic().messages.create(model=modelo, max_tokens=700, system=INSTRUCCIONES_REDACTAR,
                                                  messages=[{"role": "user", "content": peticion}])
        bruto = "".join(b.text for b in r.content if b.type == "text")
        datos = json.loads(bruto[bruto.index("{"):bruto.rindex("}") + 1])
    except (anthropic.APIError, ValueError, KeyError) as e:
        log.exception("Redactar campaña: %s", e)
        raise HTTPException(502, "La IA no pudo redactarlo; inténtalo otra vez")
    return {"gancho": str(datos.get("gancho", ""))[:160], "subtitulo": str(datos.get("subtitulo", ""))[:200],
            "texto": _cierre(str(datos.get("texto", "")).strip())}


# --- Banner de la web -----------------------------------------------------------------------

def _activa_web(s: Session) -> Campana | None:
    hoy = datetime.now(ZONA).date()
    return s.scalars(select(Campana).where(Campana.estado == "aprobada", Campana.web == True,  # noqa: E712 Campana.inicio <= hoy,
                                           Campana.fin >= hoy).order_by(Campana.inicio.desc())).first()


@publico.get("/promocion")
def promocion_web(n=Depends(nucleo_actual)) -> dict:
    with n.sesiones() as s:
        c = _activa_web(s)
        return {"activa": False} if c is None else {"activa": True, "id": c.id, "titulo": c.gancho or c.titulo, "oferta": c.oferta,
                                                    "hasta": c.fin.isoformat()}


@publico.get("/promocion/banner")
def banner_web(id: int, n=Depends(nucleo_actual)) -> Response:
    with n.sesiones() as s:
        c = _activa_web(s)
        if c is None or c.id != id:
            raise HTTPException(404, "No hay promoción")
        cuerpo, tipo, _ = anuncios.imagen(_para_anuncio(c), "web")
    return Response(cuerpo, media_type=tipo, headers={"Cache-Control": "public, max-age=900"})
