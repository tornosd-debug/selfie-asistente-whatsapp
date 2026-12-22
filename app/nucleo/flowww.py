"""Histórico de Flowww (programa anterior a Koibox): importación, emparejado con las fichas y totales.

Reglas de david (19-dic-2026):
- El historial de Flowww se guarda aparte; los datos originales se conservan tal cual.
- Se une por persona: email > teléfono > nombre. Un teléfono compartido no basta (familias) y el nombre
  solo nunca une. Las coincidencias dudosas van a revisión manual y no se unen. Se reutilizan las reglas de
  `duplicados.comparar` (Lucy ≠ Lucía, la fecha de nacimiento separa a familiares).
- Koibox manda en los datos de contacto: aquí nunca se modifica una ficha de OlivIA.
- Un ticket tiene varias líneas: los tickets se cuentan por número único, el importe suma las líneas.
- La serie mensual «fiscal» no se usa; enero de 2022 se toma de la serie anual (15.470 €) y se reparte
  entre los días laborables para el análisis diario.
- Los vendedores de Flowww: «3 ROCIO» y «RRRROCIO» son la misma persona; «LUCY» y «LUCIA» no; «DAVID» es el
  peluquero, no el propietario.

Entrada: el paquete que genera `scripts/flowww_empaquetar.py` (JSON, opcionalmente .gz).
"""
from __future__ import annotations

import gzip
import io
import json
import logging
import re
import threading
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
import difflib
import unicodedata

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, quien, sesion, solo_admin
from .duplicados import EMAIL_COMUN_DESDE, _email, _telefono, comparar, emails_comunes, principal_de
from .modelos import (Categoria, Clienta, FacturacionFamilia, FacturacionMensual, FlowwwClienta, FlowwwEquivalencia,
                      FlowwwLinea, FlowwwPago, LineaVenta, Profesional, Servicio, Sincronizacion, Venta, ahora)
from .nucleo import Nucleo
from .sync import normalizar_movil

log = logging.getLogger("selfie.nucleo.flowww")
router = APIRouter(prefix="/api/v1", tags=["flowww"])

ENERO_2022 = (2022, 1)
MAX_PAQUETE = 80 * 1024 * 1024
_en_marcha = threading.Lock()

# Alias de vendedores/profesionales de Flowww (clave normalizada → nombre). Solo los acordados.
ALIAS_EQUIPO = {"RRRROCIO": "ROCIO"}


def normalizar_equipo(texto: str | None) -> str:
    """'3 ROCIO' → 'ROCIO'; '2 DAVID,4 MAITE' → 'DAVID, MAITE'. Sin tocar Lucy/Lucía."""
    partes = []
    for p in str(texto or "").split(","):
        p = re.sub(r"^\s*\d+\s+", "", p).strip().upper()
        if p and p != "NAN":
            partes.append(ALIAS_EQUIPO.get(p, p))
    return ", ".join(partes)


def _dec(v) -> Decimal | None:
    return None if v is None else Decimal(str(v)).quantize(Decimal("0.01"))


def clave_ticket(anio, ticket) -> str:
    """El nº de ticket de Flowww se repite cada año (1T/773 en 2022 y en 2023): el año forma parte de la clave."""
    return f"{int(anio)}-{ticket}" if anio else str(ticket)


def _hora(v) -> time | None:
    try:
        return time.fromisoformat(str(v)[:8]) if v else None
    except ValueError:
        return None


def _fecha(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


# --- Carga -------------------------------------------------------------------------------------

def _por_tandas(s: Session, modelo, filas: list[dict], tanda: int = 2000) -> None:
    for i in range(0, len(filas), tanda):
        s.execute(insert(modelo), filas[i:i + tanda])


def cargar(s: Session, paquete: dict) -> dict:
    """Sustituye el histórico por el del paquete y vuelve a emparejar. Respeta las decisiones manuales."""
    if any(r.get("anio") is None for r in paquete.get("lineas", [])[:50]):
        raise ValueError("Paquete antiguo: no trae el año de cada ticket (el nº de ticket se repite cada año). "
                         "Vuelve a generarlo con scripts/flowww_empaquetar.py")
    manuales = {f.id_flowww: (f.estado, f.motivo, f.clienta_id, f.revisada_por, f.revisada_en)
                for f in s.scalars(select(FlowwwClienta).where(FlowwwClienta.manual.is_(True)))}
    for t in (FlowwwLinea, FlowwwPago, FacturacionMensual, FacturacionFamilia, FlowwwClienta):
        s.execute(delete(t))

    clientas = []
    for c in paquete.get("clientas", []):
        clientas.append(dict(
            id_flowww=int(c["id"]), nombre=(c.get("nombre") or "").strip(), apellido1=(c.get("apellido1") or "").strip(),
            apellido2=(c.get("apellido2") or "").strip(), email=(c.get("email") or "").strip().lower(),
            movil_normalizado=normalizar_movil(c.get("movil")) if c.get("movil") else "",
            fecha_nacimiento=_fecha(c.get("nacimiento")), fecha_alta=_fecha(c.get("alta")),
            facturacion_total=_dec(c.get("total")), notas=(c.get("notas") or "").strip(),
            en_listado=bool(c.get("en_listado")), estado="sin_vincular", motivo="", manual=False))
    _por_tandas(s, FlowwwClienta, clientas)

    lineas = []
    for r in paquete.get("lineas", []):
        lineas.append(dict(
            ticket=clave_ticket(r.get("anio"), r["ticket"]), fecha=_fecha(r.get("fecha")), hora=_hora(r.get("hora")),
            id_flowww=r.get("cliente"), familia=(r.get("familia") or "").strip(), producto=(r.get("producto") or "").strip(),
            tipo=(r.get("tipo") or "").strip(), unidades=_dec(r.get("unidades")), total=_dec(r.get("total")) or 0,
            base=_dec(r.get("base")), iva=_dec(r.get("iva")),
            vendedor=normalizar_equipo(r.get("vendedor")), profesional=normalizar_equipo(r.get("profesional")),
            vendedor_original=str(r.get("vendedor") or "")[:80], profesional_original=str(r.get("profesional") or "")[:80],
            sesion=r.get("sesion"), rectificada=bool(r.get("rect"))))
    _por_tandas(s, FlowwwLinea, lineas)

    pagos = [dict(ticket=clave_ticket(r.get("anio"), r["ticket"]), fecha=_fecha(r.get("fecha")), id_flowww=r.get("cliente"),
                  forma_pago=(r.get("forma") or "").strip(), total=_dec(r.get("total")) or 0)
             for r in paquete.get("pagos", [])]
    _por_tandas(s, FlowwwPago, pagos)

    serie = [dict(anio=int(r["anio"]), mes=int(r["mes"]), importe=_dec(r.get("importe")), fiscal=bool(r.get("fiscal")),
                  nota=(r.get("nota") or "")[:200]) for r in paquete.get("serie", [])]
    _por_tandas(s, FacturacionMensual, serie)
    _por_tandas(s, FacturacionFamilia, [dict(anio=int(r["anio"]), familia=r["familia"], importe=_dec(r.get("importe")))
                                        for r in paquete.get("familias", [])])
    s.flush()
    cifras = emparejar(s, manuales)
    s.commit()
    ventas = materializar(s)
    return {"clientas": len(clientas), "lineas": len(lineas), "pagos": len(pagos), "meses_serie": len(serie),
            **cifras, **ventas}


# --- Emparejado --------------------------------------------------------------------------------

def _sombra(f: FlowwwClienta) -> Clienta:
    """La ficha de Flowww como una Clienta sin guardar, para reutilizar las reglas de `duplicados`."""
    return Clienta(nombre=f.nombre, apellido1=f.apellido1, apellido2=f.apellido2, email=f.email,
                   movil_normalizado=f.movil_normalizado, fecha_nacimiento=f.fecha_nacimiento)


def _clave_nombre(c: Clienta) -> str:
    from .duplicados import _apellido, _nombre
    n, a = _nombre(c), _apellido(c)
    return f"{n}|{a}" if n and a else ""


def _distancia(a: str, b: str, tope: int = 3) -> int:
    """Letras cambiadas, quitadas o puestas entre dos textos (Levenshtein); corta al pasar `tope`."""
    if abs(len(a) - len(b)) >= tope:
        return tope
    previa = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        actual = [i]
        for j, y in enumerate(b, 1):
            actual.append(min(previa[j] + 1, actual[j - 1] + 1, previa[j - 1] + (x != y)))
        if min(actual) >= tope:
            return tope
        previa = actual
    return min(previa[-1], tope)


def _mismo_nombre_completo(a: Clienta, b: Clienta) -> bool:
    """Regla de david (20-dic, solo Flowww): nombre y los DOS apellidos iguales, con 1 o 2 letras de diferencia en
    total y sin contar acentos, son la misma persona. El nombre de pila pasa por `casi_iguales` (Lucy ≠ Lucía,
    María ≠ Mario); un apellido de menos de 5 letras admite solo 1 letra. Con fechas de nacimiento distintas no."""
    from .duplicados import _apellido, _nacimientos_distintos, _nombre, _palabras, casi_iguales
    ap2a, ap2b = " ".join(_palabras(a.apellido2)), " ".join(_palabras(b.apellido2))
    ap1a, ap1b = _apellido(a), _apellido(b)
    if not (ap2a and ap2b and ap1a and ap1b) or _nacimientos_distintos(a, b):
        return False
    if not casi_iguales(_nombre(a), _nombre(b)):
        return False
    total = 0
    for x, y in ((ap1a, ap1b), (ap2a, ap2b)):
        d = _distancia(x, y)
        if d > (2 if min(len(x), len(y)) >= 5 else 1):
            return False
        total += d
    return total <= 2


def emparejar(s: Session, manuales: dict | None = None) -> dict:
    """Clasifica cada clienta de Flowww: vinculada (segura), dudosa (a revisión) o sin_vincular."""
    fichas = list(s.scalars(select(Clienta).where(Clienta.unida_a_id.is_(None))))
    por_email: dict[str, list[Clienta]] = defaultdict(list)
    por_tel: dict[str, list[Clienta]] = defaultdict(list)
    por_nombre: dict[str, list[Clienta]] = defaultdict(list)
    por_nacimiento: dict[date, list[Clienta]] = defaultdict(list)
    for c in fichas:
        if c.fecha_nacimiento:
            por_nacimiento[c.fecha_nacimiento].append(c)
        if _email(c):
            por_email[_email(c)].append(c)
        if _telefono(c):
            por_tel[_telefono(c)].append(c)
        if _clave_nombre(c):
            por_nombre[_clave_nombre(c)].append(c)

    flowww = list(s.scalars(select(FlowwwClienta)))
    tel_flowww: dict[str, int] = defaultdict(int)
    for f in flowww:
        if len(f.movil_normalizado) >= 9:
            tel_flowww[f.movil_normalizado] += 1
    por_inicial: dict[str, list[Clienta]] = defaultdict(list)
    for c in fichas:
        if c.apellido2 and c.apellido2.strip():
            from .duplicados import _nombre
            por_inicial[(_nombre(c) or "?")[0]].append(c)
    manuales = manuales or {}
    # Un email repetido en muchas clientas (el de una persona puesto en todas, o uno de relleno como a@gmail.com)
    # no vale para emparejar: ni en las fichas de OlivIA ni en las del propio Flowww
    comunes = emails_comunes(s)
    por_correo_flowww: dict[str, int] = defaultdict(int)
    for f in flowww:
        if _email(_sombra(f)):
            por_correo_flowww[_email(_sombra(f))] += 1
    comunes |= {e for e, n in por_correo_flowww.items() if n >= EMAIL_COMUN_DESDE}
    cuenta = defaultdict(int)
    for f in flowww:
        if f.id_flowww in manuales:
            estado, motivo, clienta_id, por, cuando = manuales[f.id_flowww]
            destino = s.get(Clienta, clienta_id) if clienta_id is not None else None
            if destino is not None and destino.unida_a_id is not None:  # la ficha se unió a otra: va a la principal
                destino = principal_de(s, destino)
                clienta_id = destino.id if destino is not None else None
            if clienta_id is None or destino is not None:
                f.estado, f.motivo, f.clienta_id, f.manual = estado, motivo, clienta_id, True
                f.revisada_por, f.revisada_en = por, cuando
                cuenta[estado] += 1
                continue
        sombra = _sombra(f)
        candidatas: dict[int, Clienta] = {}
        if _email(sombra) and _email(sombra) not in comunes:
            candidatas.update({c.id: c for c in por_email.get(_email(sombra), [])})
        if _telefono(sombra):
            candidatas.update({c.id: c for c in por_tel.get(_telefono(sombra), [])})
        if _clave_nombre(sombra):
            candidatas.update({c.id: c for c in por_nombre.get(_clave_nombre(sombra), [])})
        if sombra.fecha_nacimiento:  # misma fecha de nacimiento: comparar decide si el nombre encaja (con erratas)
            candidatas.update({c.id: c for c in por_nacimiento.get(sombra.fecha_nacimiento, [])})
        fuertes, dudosas, vinculos = [], [], []
        for c in candidatas.values():
            r = comparar(sombra, c, comunes)
            if r is None:
                continue
            {"fuerte": fuertes, "dudosa": dudosas, "vinculo": vinculos}[r["nivel"]].append((c, r))
        f.clienta_id = f.candidata_id = None
        completas: list[Clienta] = []
        if sombra.apellido2.strip():
            from .duplicados import _nombre
            completas = [c for c in por_inicial.get((_nombre(sombra) or "?")[0], []) if _mismo_nombre_completo(sombra, c)]
        if len(completas) == 1 and not (len(fuertes) > 1 or (fuertes and fuertes[0][0].id != completas[0].id)):
            f.estado, f.clienta_id = "vinculada", completas[0].id
            f.motivo = "mismo nombre y dos apellidos (admite 1-2 letras y acentos)"
            cuenta[f.estado] += 1
            continue
        tel_unico = bool(_telefono(sombra)) and tel_flowww[_telefono(sombra)] == 1 \
            and len(por_tel.get(_telefono(sombra), [])) == 1
        if len(fuertes) == 1 and not dudosas:
            c, r = fuertes[0]
            f.estado, f.clienta_id, f.motivo = "vinculada", c.id, "; ".join(r["motivos"])
        elif fuertes or dudosas:
            c, r = (fuertes + dudosas)[0]
            # Teléfono que solo tiene una persona a cada lado y mismo nombre y apellido: es ella
            if (len(dudosas) == 1 and not fuertes and tel_unico
                    and "mismo teléfono" in r["motivos"] and "mismo nombre y primer apellido" in r["motivos"]):
                f.estado, f.clienta_id, f.motivo = "vinculada", c.id, "teléfono único y mismo nombre y primer apellido"
            else:
                f.estado, f.candidata_id = "dudosa", c.id
                f.motivo = ("varias candidatas: " if len(fuertes) + len(dudosas) > 1 else "") + "; ".join(r["motivos"])
        elif vinculos:
            c, r = vinculos[0]
            f.estado, f.candidata_id = "sin_vincular", c.id
            f.motivo = "misma persona de contacto, otra persona (posible familiar): " + "; ".join(r["motivos"])
        else:
            f.estado, f.motivo = "sin_vincular", "sin coincidencia"
        f.motivo = f.motivo[:200]
        cuenta[f.estado] += 1
    # Regla de david (21-dic-2026): a la ficha vinculada se le rellena lo que le falte con lo que tenga Flowww
    # (nunca se pisa un dato que ya tiene)
    por_id = {c.id: c for c in fichas}
    for f in flowww:
        c = por_id.get(f.clienta_id) if f.estado == "vinculada" else None
        if c is None:
            continue
        if c.fecha_nacimiento is None and f.fecha_nacimiento:
            c.fecha_nacimiento = f.fecha_nacimiento
        if not (c.apellido2 or "").strip() and (f.apellido2 or "").strip() and \
                _sin(c.nombre) == _sin(f.nombre) and _sin(c.apellido1) == _sin(f.apellido1):
            c.apellido2 = f.apellido2.strip()
        # Teléfono distinto: el de Flowww queda como secundario (en «fijo» si está libre)
        tf = (f.movil_normalizado or "")
        if len(tf) >= 9 and (c.movil or "").strip() and _telefono(c) != tf and not (c.fijo or "").strip() \
                and tf[-9:] not in (c.fijo or "") and normalizar_movil(c.fijo or "") != tf:
            c.fijo = tf[-9:]
        if not _email(c) and _email(_sombra(f)) and _email(_sombra(f)) not in comunes:
            c.email = f.email
    return {"vinculadas": cuenta["vinculada"], "dudosas": cuenta["dudosa"], "sin_vincular": cuenta["sin_vincular"]}


# --- Ventas normales: Flowww como si fuera Koibox ------------------------------------------------
# Cada ticket de Flowww pasa a ser una Venta con sus LineaVenta (origen «flowww»), con la clienta, la
# profesional y el servicio de OlivIA cuando se saben. Así estadísticas, caja, informes y la ficha del cliente
# no distinguen de dónde viene. Lo que no se sabe con seguridad se queda con su texto original.

MADRID = ZoneInfo("Europe/Madrid")
PREFIJO = "FW-"
FAMILIAS = {"color": "Color Peluquería", "servicios tecnicos": "S. Técnicos Peluquería",
            "tratamientos": "Tratamientos Peluquería"}
TIPOS = {"servicio sin parametros": "servicio", "servicio con parametros": "servicio", "producto a la venta": "producto",
         "bono de servicio": "bono", "paquete": "pack", "cheque regalo": "tarjeta_regalo",
         "suscripciones": "suscripcion", "anticipos": "anticipo"}
# Quien no es una persona del equipo
NO_PERSONAS = {"CAJA 2", "EXTRA", "8 EXTRA"}
# Nombres con tilde que Flowww escribe sin ella
BONITOS = {"ROCIO": "Rocío", "LUCIA": "Lucía", "MARIA": "María"}


def _sin(t: str | None) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def _nombre_servicio(t: str | None) -> str:
    return " ".join(re.sub(r"\b(m|h)\b", " ", _sin(re.sub(r"\(\*\)|\(m\)|\(h\)", " ", (t or "").lower()))).split())


def familia_olivia(familia: str | None) -> str:
    """'09. Servicios Tecnicos' → 'S. Técnicos Peluquería'; '02. Cera Mujer' → 'Cera Mujer'."""
    # Hay líneas con varias familias juntas («01. Laser Mujer,01. Laser Mujer,6 PROMOCIONES…»): vale la primera
    limpia = re.sub(r"^\s*\d+\.?\s*", "", (familia or "").split(",")[0].strip()).strip()
    return FAMILIAS.get(_sin(limpia), limpia)


def _persona(texto: str | None) -> str:
    """Primera persona de «2 DAVID,4 MAITE» sin el número; vacío si no es una persona del equipo."""
    n = normalizar_equipo(texto).split(",")[0].strip()
    return "" if not n or n in NO_PERSONAS else n


def _profesionales(s: Session, nombres: set[str]) -> dict[str, int]:
    """Nombre de Flowww → Profesional. Se une por nombre exacto (sin tildes); el resto se crea como antigua (inactiva).
    DAVID de Flowww es el peluquero: nunca se une a una ficha «David» del propietario."""
    existentes = {_sin(p.nombre): p for p in s.scalars(select(Profesional))}
    mapa = {}
    for n in sorted(nombres):
        if n == "DAVID":
            nombre, clave = "David (peluquero Flowww)", _sin("David (peluquero Flowww)")
        else:
            nombre, clave = BONITOS.get(n, n.title()), _sin(n)
        p = existentes.get(clave)
        if p is None:
            p = Profesional(nombre=nombre, activa=False)
            s.add(p)
            s.flush()
            existentes[clave] = p
        mapa[n] = p.id
    return mapa


def proponer_equivalencias(s: Session) -> dict:
    """Rellena flowww_equivalencias: exacto, similar (a confirmar) o ninguno. Las manuales no se tocan."""
    servicios = list(s.scalars(select(Servicio)))
    categorias = {c.id: c.nombre for c in s.scalars(select(Categoria))}
    por_nombre: dict[str, list[Servicio]] = defaultdict(list)
    for sv in servicios:
        por_nombre[_nombre_servicio(sv.nombre)].append(sv)
    por_categoria: dict[str, list[Servicio]] = defaultdict(list)
    for sv in servicios:
        por_categoria[_sin(categorias.get(sv.categoria_id, ""))].append(sv)
    previas = {(e.producto, e.familia): e for e in s.scalars(select(FlowwwEquivalencia))}
    pares = s.execute(select(FlowwwLinea.producto, FlowwwLinea.familia).where(
        func.lower(FlowwwLinea.tipo).like("servicio%")).distinct()).all()
    cuenta = defaultdict(int)
    for producto, familia in pares:
        e = previas.get((producto, familia))
        if e is not None and (e.confirmada or e.metodo == "manual"):
            cuenta[e.metodo] += 1
            continue
        cat = _sin(familia_olivia(familia))
        n = _nombre_servicio(producto)
        elegido, metodo = None, "ninguno"
        candidatos = por_nombre.get(n, [])
        if candidatos:
            elegido = next((c for c in candidatos if _sin(categorias.get(c.categoria_id, "")) == cat), None)
            if elegido is not None:
                metodo = "exacto"
            else:  # mismo nombre en otra familia: se propone, pero lo confirma una persona
                elegido, metodo = candidatos[0], "similar"
        else:
            propias = {_nombre_servicio(c.nombre): c for c in por_categoria.get(cat, [])}
            parecidos = difflib.get_close_matches(n, list(propias), 1, 0.55) if n else []
            if parecidos:
                # Errata, plural, orden de las palabras: se da por igual sin preguntar. Lo demás, a confirmar.
                casi = difflib.SequenceMatcher(None, n, parecidos[0]).ratio() >= 0.9 or \
                    " ".join(sorted(n.split())) == " ".join(sorted(parecidos[0].split()))
                elegido, metodo = propias[parecidos[0]], ("casi" if casi else "similar")
        if e is None:
            e = FlowwwEquivalencia(producto=producto, familia=familia)
            s.add(e)
        e.servicio_id, e.metodo, e.confirmada = (elegido.id if elegido else None), metodo, False
        cuenta[metodo] += 1
    s.flush()
    return dict(cuenta)


def _forma_pago(formas: list[str]) -> str:
    def una(f: str) -> str:
        f = _sin(f)
        return "Tarjeta" if "tarjeta" in f or "visa" in f else "Efectivo" if "efectivo" in f else "Otros"
    return " + ".join(dict.fromkeys(una(f) for f in formas)) or ""


def materializar(s: Session) -> dict:
    """(Re)crea las ventas de origen «flowww» a partir de las líneas importadas. No toca nada de Koibox."""
    s.execute(delete(LineaVenta).where(LineaVenta.venta_id.in_(select(Venta.id).where(Venta.origen == "flowww"))))
    s.execute(delete(Venta).where(Venta.origen == "flowww"))
    equiv = proponer_equivalencias(s)
    servicio_de = {(e.producto, e.familia): e.servicio_id for e in s.scalars(select(FlowwwEquivalencia))
                   if e.metodo in ("exacto", "casi", "manual") or e.confirmada}
    lineas = list(s.scalars(select(FlowwwLinea).order_by(FlowwwLinea.ticket, FlowwwLinea.id)))
    nombres = {n for ln in lineas for n in (_persona(ln.vendedor), _persona(ln.profesional)) if n}
    prof = _profesionales(s, nombres)
    clientas = {f.id_flowww: f for f in s.scalars(select(FlowwwClienta))}
    formas: dict[str, list[str]] = defaultdict(list)
    for t, forma in s.execute(select(FlowwwPago.ticket, FlowwwPago.forma_pago)):
        formas[t].append(forma)
    por_ticket: dict[str, list[FlowwwLinea]] = defaultdict(list)
    for ln in lineas:
        por_ticket[ln.ticket].append(ln)
    hechas = 0
    for ticket, ls in por_ticket.items():
        primera = min(ls, key=lambda x: (x.fecha or date.max, x.hora or time.min))
        if primera.fecha is None:
            continue
        f = clientas.get(primera.id_flowww) if primera.id_flowww else None
        total = sum((Decimal(x.total) for x in ls), Decimal(0))
        base = sum((Decimal(x.base if x.base is not None else x.total) for x in ls), Decimal(0))
        rect = all(x.rectificada for x in ls)
        v = Venta(
            ticket=("R-" if rect else "") + PREFIJO + ticket,
            fecha=datetime.combine(primera.fecha, primera.hora or time(12, 0), tzinfo=MADRID),
            clienta_id=f.clienta_id if f is not None and f.estado == "vinculada" else None,
            nombre_clienta=(" ".join(p for p in (f.nombre, f.apellido1, f.apellido2) if p) if f else "")[:200],
            cobrada_por_id=prof.get(_persona(primera.vendedor)), forma_pago=_forma_pago(formas.get(ticket, [])),
            subtotal=base, impuestos=total - base, descuento=0, total=total, deuda=0, origen="flowww",
            observaciones="Importada de Flowww (programa anterior a Koibox)")
        for x in ls:
            v.lineas.append(LineaVenta(
                concepto=x.producto[:300], categoria=familia_olivia(x.familia)[:120],
                servicio_id=servicio_de.get((x.producto, x.familia)), realizada_por_id=prof.get(_persona(x.profesional)),
                cantidad=x.unidades if x.unidades is not None else 1,
                subtotal=x.base if x.base is not None else x.total, cuota=x.iva or 0, descuento=0, total=x.total,
                impuesto_pct=21 if x.iva else None, tipo=TIPOS.get(_sin(x.tipo), "")))
        s.add(v)
        hechas += 1
        if hechas % 500 == 0:
            s.flush()
    s.commit()
    return {"ventas_creadas": hechas, "profesionales_antiguas": len(prof), **{f"servicios_{k}": v for k, v in equiv.items()}}


def enlazar_ventas(s: Session, id_flowww: int) -> None:
    """Tras confirmar o descartar una vinculación: las ventas de esa clienta de Flowww siguen su decisión."""
    f = s.get(FlowwwClienta, id_flowww)
    tickets = {t for (t,) in s.execute(select(FlowwwLinea.ticket).where(FlowwwLinea.id_flowww == id_flowww))}
    if f is None or not tickets:
        return
    destino = f.clienta_id if f.estado == "vinculada" else None
    nombres = [PREFIJO + t for t in tickets] + ["R-" + PREFIJO + t for t in tickets]
    s.execute(update(Venta).where(Venta.origen == "flowww", Venta.ticket.in_(nombres)).values(clienta_id=destino))


# --- Totales -----------------------------------------------------------------------------------

def _dias_laborables(s: Session) -> set[int]:
    """Días de la semana (0=lunes) en que Flowww vende de verdad: al menos el 2 % de los tickets (febrero-diciembre 2022)."""
    filas = s.execute(select(FlowwwLinea.fecha, FlowwwLinea.ticket).where(
        FlowwwLinea.fecha >= date(2022, 2, 1), FlowwwLinea.fecha < date(2023, 1, 1))).all()
    cuenta: dict[int, set] = defaultdict(set)
    for fecha, ticket in filas:
        if fecha:
            cuenta[fecha.weekday()].add(ticket)
    total = sum(len(v) for v in cuenta.values()) or 1
    dias = {d for d, v in cuenta.items() if len(v) / total >= 0.02}
    return dias or {0, 1, 2, 3, 4, 5}


def repartir_enero_2022(s: Session) -> list[dict]:
    """El importe de enero de 2022 (serie anual) repartido a partes iguales entre sus días laborables.
    El total del mes se conserva al céntimo (el resto va a los primeros días)."""
    fila = s.scalar(select(FacturacionMensual).where(
        FacturacionMensual.anio == 2022, FacturacionMensual.mes == 1, FacturacionMensual.fiscal.is_(False)))
    if fila is None or fila.importe is None:
        return []
    laborables = _dias_laborables(s)
    dias, d = [], date(2022, 1, 1)
    while d.month == 1:
        if d.weekday() in laborables:
            dias.append(d)
        d += timedelta(days=1)
    centimos = int((Decimal(fila.importe) * 100).to_integral_value())
    base, resto = divmod(centimos, len(dias))
    return [{"fecha": dia.isoformat(), "importe": float(Decimal(base + (1 if i < resto else 0)) / 100)}
            for i, dia in enumerate(dias)]


def resumen(s: Session) -> dict:
    """Por año: serie mensual válida (sin «fiscal») frente a los tickets de Flowww, y los tickets únicos."""
    serie: dict[int, Decimal] = defaultdict(Decimal)
    fiscal_anios: set[int] = set()
    fiscal_importe: dict[int, Decimal] = defaultdict(Decimal)
    for f in s.scalars(select(FacturacionMensual)):
        if f.fiscal:
            fiscal_anios.add(f.anio)
            fiscal_importe[f.anio] += Decimal(f.importe or 0)  # solo para contrastar: no entra en la serie
        elif f.importe is not None:
            serie[f.anio] += Decimal(f.importe)
    anio = func.extract("year", FlowwwLinea.fecha)
    tickets = {int(a): (Decimal(t or 0), int(n)) for a, t, n in s.execute(
        select(anio, func.sum(FlowwwLinea.total), func.count(func.distinct(FlowwwLinea.ticket)))
        .where(FlowwwLinea.fecha.is_not(None)).group_by(anio))}
    filas = []
    for a in sorted(set(serie) | set(tickets) | fiscal_anios):
        t_imp, t_n = tickets.get(a, (None, None))
        s_imp = serie.get(a)
        filas.append({
            "anio": a,
            "serie": float(s_imp) if s_imp is not None else None,
            "tickets_importe": float(t_imp) if t_imp is not None else None,
            "tickets": t_n,
            "diferencia": round(float(t_imp - s_imp), 2) if t_imp is not None and s_imp is not None else None,
            "solo_fiscal": a in fiscal_anios and a not in serie,
            "fiscal_no_usada": float(fiscal_importe[a]) if a in fiscal_anios else None})
    estados = dict(s.execute(select(FlowwwClienta.estado, func.count()).group_by(FlowwwClienta.estado)).all())
    return {"anios": filas, "clientas": estados,
            "enero_2022_repartido": sum(d["importe"] for d in repartir_enero_2022(s))}


def historial_de(s: Session, clienta_id: int) -> dict:
    """Lo que Flowww sabe de una ficha de OlivIA (solo las vinculadas con seguridad)."""
    ids = [i for (i,) in s.execute(select(FlowwwClienta.id_flowww).where(
        FlowwwClienta.clienta_id == clienta_id, FlowwwClienta.estado == "vinculada"))]
    if not ids:
        return {"vinculada": False}
    anio = func.extract("year", FlowwwLinea.fecha)
    por_anio = [{"anio": int(a), "total": float(t), "tickets": n} for a, t, n in s.execute(
        select(anio, func.sum(FlowwwLinea.total), func.count(func.distinct(FlowwwLinea.ticket)))
        .where(FlowwwLinea.id_flowww.in_(ids), FlowwwLinea.fecha.is_not(None)).group_by(anio).order_by(anio))]
    top = [{"producto": p, "familia": fam, "veces": n, "total": float(t)} for p, fam, n, t in s.execute(
        select(FlowwwLinea.producto, FlowwwLinea.familia, func.count(), func.sum(FlowwwLinea.total))
        .where(FlowwwLinea.id_flowww.in_(ids)).group_by(FlowwwLinea.producto, FlowwwLinea.familia)
        .order_by(func.count().desc()).limit(15))]
    ultima = s.scalar(select(func.max(FlowwwLinea.fecha)).where(FlowwwLinea.id_flowww.in_(ids)))
    notas = [n for (n,) in s.execute(select(FlowwwClienta.notas).where(FlowwwClienta.id_flowww.in_(ids))) if n]
    return {"vinculada": True, "ids_flowww": ids, "por_anio": por_anio, "servicios": top,
            "ultima_visita": ultima.isoformat() if ultima else None, "notas": notas}


# --- API (solo administración) -----------------------------------------------------------------

def _leer_paquete(datos: bytes) -> dict:
    if datos[:2] == b"\x1f\x8b":
        datos = gzip.decompress(datos)
    paquete = json.loads(datos)
    if not isinstance(paquete, dict) or paquete.get("formato") != "flowww-1":
        raise ValueError("No es un paquete de Flowww (genéralo con scripts/flowww_empaquetar.py)")
    return paquete


def _en_segundo_plano(n: Nucleo, ruta: str, quien_importa: str) -> None:
    import os
    with n.sesiones() as s:
        reg = Sincronizacion(tipo="flowww", resumen={})
        s.add(reg)
        s.commit()
        rid = reg.id
    try:
        with open(ruta, "rb") as f:
            paquete = _leer_paquete(f.read())
        with n.sesiones() as s:
            cifras = cargar(s, paquete)
        with n.sesiones() as s:
            r = s.get(Sincronizacion, rid)
            r.ok, r.resumen, r.fin, r.elementos = True, cifras, ahora(), cifras["lineas"]
            s.commit()
        log.info("%s importó el histórico de Flowww: %s", quien_importa, cifras)
    except Exception as e:  # noqa: BLE001
        log.exception("Falló la importación de Flowww")
        with n.sesiones() as s:
            r = s.get(Sincronizacion, rid)
            r.error, r.fin = f"{type(e).__name__}: {e}"[:500], ahora()
            s.commit()
    finally:
        os.unlink(ruta)
        _en_marcha.release()


@router.post("/importar/flowww", status_code=202)
async def importar_flowww(archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                          n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Sube el paquete de Flowww. Se importa en segundo plano; el avance, en GET /importar/flowww."""
    import tempfile
    if not _en_marcha.acquire(blocking=False):
        raise HTTPException(409, "Ya hay una importación de Flowww en marcha")
    tmp = tempfile.NamedTemporaryFile(prefix="flowww-", suffix=".json", delete=False)
    try:
        with tmp:
            total = 0
            while bloque := await archivo.read(4 * 1024 * 1024):
                total += len(bloque)
                if total > MAX_PAQUETE:
                    raise HTTPException(413, "El paquete pasa de 80 MB")
                tmp.write(bloque)
    except BaseException:
        _en_marcha.release()
        import os
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    threading.Thread(target=_en_segundo_plano, args=(n, tmp.name, q.nombre), daemon=True).start()
    return {"aceptado": True, "mb": round(total / 1024 / 1024, 1)}


@router.get("/importar/flowww")
def estado_flowww(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    filas = s.scalars(select(Sincronizacion).where(Sincronizacion.tipo == "flowww")
                      .order_by(Sincronizacion.id.desc()).limit(5))
    return [{"inicio": r.inicio.isoformat(), "fin": r.fin.isoformat() if r.fin else None, "ok": r.ok,
             "error": r.error or None, "resumen": r.resumen or {}} for r in filas]


@router.get("/flowww/resumen")
def resumen_flowww(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    return resumen(s)


@router.get("/flowww/enero-2022")
def enero_2022(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    return repartir_enero_2022(s)


def _nombre(f: FlowwwClienta | Clienta) -> str:
    return " ".join(p for p in (f.nombre, f.apellido1, f.apellido2) if p)


@router.get("/flowww/revision")
def cola_revision(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> list[dict]:
    """Coincidencias dudosas y posibles familiares, con las dos fichas lado a lado. Sin móvil ni email completos."""
    filas = s.scalars(select(FlowwwClienta).where(
        FlowwwClienta.manual.is_(False), FlowwwClienta.candidata_id.is_not(None))
        .order_by(FlowwwClienta.estado, FlowwwClienta.facturacion_total.desc().nulls_last()).limit(500))
    salida = []
    for f in filas:
        c = s.get(Clienta, f.candidata_id)
        if c is None:
            continue
        salida.append({"id_flowww": f.id_flowww, "estado": f.estado, "motivo": f.motivo,
                       "flowww": {"nombre": _nombre(f), "nacimiento": f.fecha_nacimiento.isoformat() if f.fecha_nacimiento else None,
                                  "facturacion": float(f.facturacion_total) if f.facturacion_total is not None else None},
                       "olivia": {"id": c.id, "nombre": _nombre(c),
                                  "nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else None}})
    return salida


class Decision(BaseModel):
    accion: str  # vincular | no_es_la_misma


@router.post("/flowww/revision/{id_flowww}")
def decidir(id_flowww: int, d: Decision, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    f = s.get(FlowwwClienta, id_flowww)
    if f is None:
        raise HTTPException(404, "No existe esa clienta de Flowww")
    if d.accion == "vincular":
        if f.candidata_id is None and f.clienta_id is None:
            raise HTTPException(400, "No hay ficha candidata")
        f.clienta_id = f.clienta_id or f.candidata_id
        f.estado, f.motivo = "vinculada", "confirmada por el equipo"
    elif d.accion == "no_es_la_misma":
        f.clienta_id, f.estado, f.motivo = None, "sin_vincular", "descartada por el equipo"
    else:
        raise HTTPException(400, "Acción desconocida")
    f.candidata_id, f.manual, f.revisada_por, f.revisada_en = None, True, q.nombre, ahora()
    s.flush()
    enlazar_ventas(s, id_flowww)
    s.commit()
    return {"ok": True, "estado": f.estado}


class DecisionLote(BaseModel):
    id_flowww: int
    accion: str  # vincular | no_es_la_misma


class Lote(BaseModel):
    decisiones: list[DecisionLote]


@router.post("/flowww/revision-lote")
def decidir_lote(lote: Lote, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    """Varias decisiones de la cola de una vez (la app manda 10). Las que no se pueden aplicar se cuentan aparte."""
    hechas, saltadas = 0, 0
    for d in lote.decisiones[:50]:
        f = s.get(FlowwwClienta, d.id_flowww)
        if f is None or d.accion not in ("vincular", "no_es_la_misma") or \
                (d.accion == "vincular" and f.candidata_id is None and f.clienta_id is None):
            saltadas += 1
            continue
        if d.accion == "vincular":
            f.clienta_id = f.clienta_id or f.candidata_id
            f.estado, f.motivo = "vinculada", "confirmada por el equipo"
        else:
            f.clienta_id, f.estado, f.motivo = None, "sin_vincular", "descartada por el equipo"
        f.candidata_id, f.manual, f.revisada_por, f.revisada_en = None, True, q.nombre, ahora()
        s.flush()
        enlazar_ventas(s, d.id_flowww)
        hechas += 1
    s.commit()
    return {"ok": True, "hechas": hechas, "saltadas": saltadas}


@router.get("/flowww/clientas/{clienta_id}/historial")
def historial(clienta_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    return historial_de(s, clienta_id)


# --- Equivalencias de servicios (las dudosas las confirma una persona) -------------------------------

@router.get("/flowww/equivalencias")
def equivalencias(solo: str = "pendientes", s: Session = Depends(sesion), _: Quien = Depends(quien)) -> list[dict]:
    """Servicios de Flowww con la propuesta de equivalencia, los más usados primero."""
    usos = {(p, f): (n, float(t or 0)) for p, f, n, t in s.execute(
        select(FlowwwLinea.producto, FlowwwLinea.familia, func.count(), func.sum(FlowwwLinea.total))
        .group_by(FlowwwLinea.producto, FlowwwLinea.familia))}
    q = select(FlowwwEquivalencia)
    if solo == "pendientes":
        q = q.where(FlowwwEquivalencia.confirmada.is_(False), FlowwwEquivalencia.metodo.in_(("similar", "ninguno")))
    elif solo == "sin_asignar":  # las que se decidió no asignar a ningún servicio actual
        q = q.where(FlowwwEquivalencia.metodo == "manual", FlowwwEquivalencia.servicio_id.is_(None))
    categorias = {c.id: c.nombre for c in s.scalars(select(Categoria))}
    salida = []
    for e in s.scalars(q):
        sv = s.get(Servicio, e.servicio_id) if e.servicio_id else None
        n, t = usos.get((e.producto, e.familia), (0, 0.0))
        salida.append({"id": e.id, "producto": e.producto, "familia": familia_olivia(e.familia), "lineas": n, "total": t,
                       "metodo": e.metodo, "confirmada": e.confirmada,
                       "propuesta": {"id": sv.id, "nombre": sv.nombre, "familia": categorias.get(sv.categoria_id, "")} if sv else None})
    return sorted(salida, key=lambda x: -x["lineas"])[:200]


@router.get("/flowww/contadores")
def contadores(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    """Lo que queda por decidir: clientas dudosas (y posibles familiares) y servicios por confirmar."""
    def n(q) -> int:
        return s.scalar(q) or 0
    pend = n(select(func.count()).select_from(FlowwwEquivalencia).where(
        FlowwwEquivalencia.confirmada.is_(False), FlowwwEquivalencia.metodo.in_(("similar", "ninguno"))))
    sin = n(select(func.count()).select_from(FlowwwEquivalencia).where(
        FlowwwEquivalencia.metodo == "manual", FlowwwEquivalencia.servicio_id.is_(None)))
    cola = select(func.count()).select_from(FlowwwClienta).where(
        FlowwwClienta.manual.is_(False), FlowwwClienta.candidata_id.is_not(None))
    return {"clientas_por_revisar": n(cola.where(FlowwwClienta.estado == "dudosa")),
            "clientas_posibles_familiares": n(cola.where(FlowwwClienta.estado == "sin_vincular")),
            "servicios_por_confirmar": pend, "servicios_sin_equivalencia": sin}


@router.get("/flowww/servicios-destino")
def servicios_destino(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> list[dict]:
    """Todos los servicios actuales por familia, para el desplegable de equivalencias."""
    categorias = {c.id: c.nombre for c in s.scalars(select(Categoria))}
    filas = [{"id": sv.id, "nombre": sv.nombre, "familia": categorias.get(sv.categoria_id) or "Sin familia"}
             for sv in s.scalars(select(Servicio).where(Servicio.activo.is_(True)))]
    return sorted(filas, key=lambda x: (x["familia"].lower(), x["nombre"].lower()))


class Equivalencia(BaseModel):
    servicio_id: int | None = None  # None = ninguno de los servicios actuales


@router.post("/flowww/equivalencias/{eid}")
def decidir_equivalencia(eid: int, d: Equivalencia, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    e = s.get(FlowwwEquivalencia, eid)
    if e is None:
        raise HTTPException(404, "No existe")
    if d.servicio_id is not None and s.get(Servicio, d.servicio_id) is None:
        raise HTTPException(404, "Ese servicio no existe")
    e.servicio_id, e.metodo, e.confirmada, e.por = d.servicio_id, "manual", True, q.nombre
    s.execute(update(LineaVenta).where(
        LineaVenta.concepto == e.producto[:300], LineaVenta.categoria == familia_olivia(e.familia)[:120],
        LineaVenta.venta_id.in_(select(Venta.id).where(Venta.origen == "flowww"))).values(servicio_id=d.servicio_id))
    s.commit()
    return {"ok": True}


@router.post("/flowww/equivalencias/{eid}/reabrir")
def reabrir_equivalencia(eid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    """Deshace «No asignar» (o una confirmación): vuelve a la lista de pendientes y las ventas conservan su nombre."""
    e = s.get(FlowwwEquivalencia, eid)
    if e is None:
        raise HTTPException(404, "No existe")
    e.servicio_id, e.metodo, e.confirmada, e.por = None, "ninguno", False, ""
    s.execute(update(LineaVenta).where(
        LineaVenta.concepto == e.producto[:300], LineaVenta.categoria == familia_olivia(e.familia)[:120],
        LineaVenta.venta_id.in_(select(Venta.id).where(Venta.origen == "flowww"))).values(servicio_id=None))
    s.commit()
    return {"ok": True}


@router.post("/flowww/reemparejar")
def reemparejar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Vuelve a emparejar las clientas de Flowww con las fichas (respeta lo decidido a mano) y rehace las ventas."""
    manuales = {f.id_flowww: (f.estado, f.motivo, f.clienta_id, f.revisada_por, f.revisada_en)
                for f in s.scalars(select(FlowwwClienta).where(FlowwwClienta.manual.is_(True)))}
    cifras = emparejar(s, manuales)
    s.commit()
    return {**cifras, **materializar(s)}


@router.post("/flowww/ventas/recalcular")
def recalcular_ventas(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Vuelve a crear las ventas de Flowww desde las líneas ya importadas (p. ej. tras fusionar fichas)."""
    return materializar(s)
