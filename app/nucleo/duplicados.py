"""Fichas duplicadas y vínculos entre clientes.

Reglas de david (19-dic-2026):
- El email es una coincidencia fuerte; la fecha de nacimiento igual con el mismo nombre también.
- Un teléfono compartido NO basta (las familias comparten número): es candidato a vínculo familiar.
- El nombre solo nunca une. Lucy y Lucía son personas distintas: nombres de pila distintos no se dan por iguales.
- Los casos dudosos van a revisión manual y nada se une sin que alguien del equipo lo confirme.
- Los datos originales se conservan siempre: la ficha unida queda oculta (no se borra) y la unión se deshace.

La detección es por reglas, sin IA. La IA (opcional) solo da una segunda opinión sobre un par dudoso y recibe
nombre, apellidos, fecha de nacimiento y cifras de actividad: nunca teléfono, email, DNI ni datos de salud.
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime
from itertools import combinations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .sync import normalizar_movil
from .api import Quien, quien, sesion, permiso
from .activas import solo_activas, ultima_visita
from .modelos import (AccesoDatos, FlowwwClienta, PagoRedsys, CorreoQuitado, BonoVendido, Cita, Clienta, Conversacion, EsperaAgenda, FirmaConsentimiento,
                      Llamada, ParejaRevisada, ResenaPedida, SolicitudFirma, Tarea, UnionClienta, Venta,
                      VinculoClienta, ahora)

router = APIRouter(prefix="/api/v1", tags=["duplicados"])

# Tablas con clienta_id que pasan a la ficha principal al unir
TABLAS = (Cita, Conversacion, Llamada, Tarea, Venta, BonoVendido, EsperaAgenda, ResenaPedida, SolicitudFirma,
          FirmaConsentimiento, AccesoDatos, PagoRedsys, CorreoQuitado)
# Datos de la ficha principal que se rellenan si están vacíos (nunca se pisa lo que ya tiene)
CAMPOS_RELLENABLES = ("apellido2", "movil", "movil_normalizado", "fijo", "email", "fecha_nacimiento", "codigo",
                      "dni_cifrado", "informacion_clinica_cifrada", "condiciones_cifradas")
# Datos que se pueden editar al unir (la persona decide qué queda en la ficha final)
CAMPOS_EDITABLES = ("nombre", "apellido1", "apellido2", "movil", "fijo", "email", "fecha_nacimiento")
# Cifras que se suman o se adelantan
CAMPOS_FECHA = ("fecha_nacimiento",)
EMAIL_COMUN_DESDE = 4  # un email en 4 fichas o más es de la tienda o un error: no cuenta como coincidencia
GRUPO_MAXIMO = 6  # un teléfono o email en más fichas que esto es de la tienda o de un error, no de una familia

# tipo -> (inverso, texto de «X es ... de Y»)
TIPOS = {
    "progenitor": ("hijo", "Madre/padre"),
    "hijo": ("progenitor", "Hijo/a"),
    "pareja": ("pareja", "Pareja/cónyuge"),
    "hermano": ("hermano", "Hermano/a"),
    "abuelo": ("nieto", "Abuela/o"),
    "nieto": ("abuelo", "Nieta/o"),
    "tio": ("sobrino", "Tía/o"),
    "sobrino": ("tio", "Sobrina/o"),
    "familiar": ("familiar", "Otro familiar"),
    "otro": ("otro", "Otra relación"),
}


# --- Comparar fichas -----------------------------------------------------------------------------

def _sin_acentos(t: str | None) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


def _palabras(t: str | None) -> list[str]:
    return _sin_acentos(t).split()


def _nombre(c: Clienta) -> str:
    return " ".join(_palabras(c.nombre))


def _apellido(c: Clienta) -> str:
    return " ".join(_palabras(c.apellido1))


def _email(c: Clienta) -> str:
    e = (c.email or "").strip().lower()
    return e if "@" in e and "." in e.split("@")[-1] else ""


def _distancia_uno(a: str, b: str) -> bool:
    """¿Se pasa de una a otra cambiando, quitando o poniendo una sola letra?"""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    corta, larga = sorted((a, b), key=len)
    return any(larga[:i] + larga[i + 1:] == corta for i in range(len(larga)))


def casi_iguales(a: str, b: str, umbral: float = 0.85) -> bool:
    """Mismas palabras con una errata (una letra cambiada, de más o de menos). Con palabras cortas (menos de 5
    letras) solo vale la igualdad exacta; Lucy y Lucía (0,67) siguen siendo personas distintas, y también
    María y Mario, o Marta y Marto: cambiar la vocal final suele cambiar de persona, no de grafía."""
    if a == b:
        return True
    if min(len(a), len(b)) < 5 or a[0] != b[0]:
        return False
    if _distancia_uno(a, b):
        return not (a[-1] != b[-1] and a[-1] in "aoe" and b[-1] in "aoe" and len(a) == len(b))
    return difflib.SequenceMatcher(None, a, b).ratio() >= umbral


def _compatibles(c1: Clienta, c2: Clienta) -> tuple[bool, str]:
    """¿Pueden ser la misma persona por nombre y apellidos? Nombres de pila distintos: nunca (Lucy ≠ Lucía)."""
    n1, n2 = _nombre(c1), _nombre(c2)
    if not n1 or not n2:
        return False, "falta el nombre en una de las fichas"
    if not casi_iguales(n1, n2):
        return False, f"nombres distintos ({c1.nombre.strip()} / {c2.nombre.strip()})"
    a1, a2 = _apellido(c1), _apellido(c2)
    if a1 and a2 and not casi_iguales(a1, a2):
        return False, f"primer apellido distinto ({c1.apellido1.strip()} / {c2.apellido1.strip()})"
    return True, ""


def _nacimientos_distintos(c1: Clienta, c2: Clienta) -> bool:
    return bool(c1.fecha_nacimiento and c2.fecha_nacimiento and c1.fecha_nacimiento != c2.fecha_nacimiento)


def con_prefijo(telefono: str | None) -> str:
    """Si al teléfono le falta el prefijo del país (600111222), se lo añade (+34600111222). Si ya lo trae, no lo toca."""
    texto = (telefono or "").strip()
    if not texto or texto.startswith("+"):
        return texto
    digitos = "".join(ch for ch in texto if ch.isdigit())
    if len(digitos) == 9 and digitos[0] in "6789":
        return "+34" + digitos
    return texto


def _telefono(c: Clienta) -> str:
    n = c.movil_normalizado or ""
    if len(n) == 9 and n[0] in "6789":  # sin prefijo: se compara como si lo tuviera
        n = "34" + n
    return n if len(n) >= 9 else ""


def comparar(c1: Clienta, c2: Clienta, emails_comunes: frozenset[str] | set[str] = frozenset()) -> dict | None:
    """Propuesta para un par, o None si no hay nada que decir. nivel: fuerte | dudosa | vinculo."""
    compatibles, por_que_no = _compatibles(c1, c2)
    mismo_nacimiento = bool(c1.fecha_nacimiento and c1.fecha_nacimiento == c2.fecha_nacimiento)
    mismo_email = bool(_email(c1) and _email(c1) == _email(c2) and _email(c1) not in emails_comunes)
    mismo_telefono = bool(_telefono(c1) and _telefono(c1) == _telefono(c2))
    motivos: list[str] = []
    if mismo_email:
        motivos.append("mismo email")
    if mismo_nacimiento:
        motivos.append("misma fecha de nacimiento")
    if mismo_telefono:
        motivos.append("mismo teléfono")

    if compatibles and not _nacimientos_distintos(c1, c2):
        if mismo_email or mismo_nacimiento:
            return {"nivel": "fuerte", "motivos": motivos + ["mismo nombre y primer apellido"]}
        mismo_nombre = casi_iguales(_nombre(c1), _nombre(c2)) and _apellido(c1) and casi_iguales(_apellido(c1), _apellido(c2))
        if mismo_telefono and mismo_nombre:
            # Mismo teléfono y mismo nombre y apellido, sin más datos: parece la misma, pero el teléfono solo no basta
            return {"nivel": "dudosa", "motivos": motivos + ["mismo nombre y primer apellido"]}
        if mismo_nombre and (c1.apellido2 or "").strip() and _palabras(c1.apellido2) == _palabras(c2.apellido2):
            return {"nivel": "dudosa", "motivos": ["mismo nombre y dos apellidos (sin email ni nacimiento que lo confirme)"]}
        return None
    if mismo_email:
        # Mismo email pero no encaja el nombre: suele ser una madre y una hija con el correo de una
        extra = [por_que_no] if por_que_no else ["fechas de nacimiento distintas"]
        return {"nivel": "dudosa", "motivos": motivos + extra, "sugerir_vinculo": True}
    if mismo_telefono:
        extra = [por_que_no] if por_que_no else ["fechas de nacimiento distintas"]
        return {"nivel": "vinculo", "motivos": motivos + extra, "sugerir_vinculo": True}
    return None


def _anios(desde: date, hasta: date) -> int:
    return hasta.year - desde.year - ((hasta.month, hasta.day) < (desde.month, desde.day))


def sugerir_parentesco(c1: Clienta, c2: Clienta) -> dict | None:
    """Con las fechas de nacimiento: ¿quién podría ser madre/padre y quién hija/o? Solo una pista:
    también podría ser una tía o una abuela, así que siempre lo confirma una persona."""
    if not (c1.fecha_nacimiento and c2.fecha_nacimiento):
        return None
    mayor, menor = (c1, c2) if c1.fecha_nacimiento <= c2.fecha_nacimiento else (c2, c1)
    diferencia = _anios(mayor.fecha_nacimiento, menor.fecha_nacimiento)
    pistas = [f"{diferencia} años de diferencia"]
    am1, am2 = _apellido(mayor), " ".join(_palabras(mayor.apellido2))
    hm1, hm2 = _apellido(menor), " ".join(_palabras(menor.apellido2))
    if diferencia < 16:
        # Edades cercanas: en España los hermanos comparten los dos apellidos y la pareja no
        if am1 and hm1 and am1 == hm1 and (not am2 or not hm2 or am2 == hm2):
            pistas.append("mismos apellidos" if am2 and hm2 else "mismo primer apellido")
            return {"mayor_id": mayor.id, "menor_id": menor.id, "tipo": "hermano",
                    "texto": "posibles hermanas/os", "diferencia": diferencia, "pistas": pistas}
        if am1 and hm1 and am1 != hm1:
            pistas.append("apellidos distintos")
            return {"mayor_id": mayor.id, "menor_id": menor.id, "tipo": "pareja",
                    "texto": "posible pareja/cónyuge", "diferencia": diferencia, "pistas": pistas}
        return None
    if am1 and (am1 == hm1 or am1 == hm2):
        pistas.append("comparten apellido" + (" (el 1.º de la mayor es el 2.º de la menor)" if am1 != hm1 else ""))
    elif am1 and hm1 and am1 != hm1:
        pistas.append("apellidos distintos (puede ser la madre, que lleva su apellido)")
    if diferencia <= 45:
        tipo, texto = "progenitor", "posible madre/padre e hija/o"
    elif diferencia <= 70:
        tipo, texto = "abuelo", "posible abuela/o y nieta/o (o tía/o)"
    else:
        return None
    return {"mayor_id": mayor.id, "menor_id": menor.id, "tipo": tipo, "texto": texto, "diferencia": diferencia,
            "pistas": pistas}


def _par(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def emails_comunes(s: Session) -> set[str]:
    """Emails que están en muchas fichas (p. ej. el de una clienta puesto en todos sus familiares): no sirven para unir."""
    e = func.lower(func.trim(Clienta.email))
    return {x for x in s.scalars(select(e).where(Clienta.unida_a_id.is_(None), Clienta.email != "")
                                 .group_by(e).having(func.count(Clienta.id) >= EMAIL_COMUN_DESDE))}


def proponer(s: Session) -> tuple[list[dict], dict]:
    """Recorre todas las fichas visibles y devuelve las propuestas ordenadas de más a menos segura."""
    # Las no activas no entran: ni se cuentan ni salen en duplicados o familias
    fichas = list(s.scalars(solo_activas(select(Clienta).where(Clienta.unida_a_id.is_(None)))))
    por_id = {c.id: c for c in fichas}
    comunes = emails_comunes(s)
    descartadas = {(a, b) for a, b in s.execute(select(ParejaRevisada.a_id, ParejaRevisada.b_id))}
    vinculadas = {_par(a, b) for a, b in s.execute(select(VinculoClienta.clienta_id, VinculoClienta.otra_id))}

    grupos: dict[tuple[str, str], list[int]] = defaultdict(list)
    for c in fichas:
        if _email(c) and _email(c) not in comunes:
            grupos[("e", _email(c))].append(c.id)
        if _telefono(c):
            grupos[("t", _telefono(c))].append(c.id)
        if c.fecha_nacimiento and _nombre(c):
            grupos[("n", f"{c.fecha_nacimiento.isoformat()}|{_nombre(c)}")].append(c.id)
        if _nombre(c) and _apellido(c):
            grupos[("p", f"{_nombre(c)}|{_apellido(c)}|{_palabras(c.apellido2) and ' '.join(_palabras(c.apellido2))}")].append(c.id)

    pares: set[tuple[int, int]] = set()
    omitidos = 0
    for (tipo, _), ids in grupos.items():
        if len(ids) < 2:
            continue
        if len(ids) > GRUPO_MAXIMO:
            omitidos += 1
            continue
        pares.update(_par(a, b) for a, b in combinations(ids, 2))

    propuestas = []
    for a, b in pares:
        if (a, b) in descartadas:
            continue
        r = comparar(por_id[a], por_id[b], comunes)
        if r is None:
            continue
        if r["nivel"] == "vinculo" and (a, b) in vinculadas:
            continue
        if r["nivel"] != "fuerte":
            r["parentesco"] = sugerir_parentesco(por_id[a], por_id[b])
        propuestas.append({"a": a, "b": b, **r})
    orden = {"fuerte": 0, "dudosa": 1, "vinculo": 2}
    propuestas.sort(key=lambda p: (orden[p["nivel"]], p["a"], p["b"]))
    return propuestas, {"grupos_omitidos": omitidos, "fichas": len(fichas)}


# --- Unir y deshacer -----------------------------------------------------------------------------

def _guardable(v):
    return v.isoformat() if isinstance(v, (date, datetime)) else v


def _leer_fecha(v):
    return date.fromisoformat(v) if v else None


def principal_de(s: Session, c: Clienta | None) -> Clienta | None:
    """La ficha a la que hay que enlazar lo nuevo: si esta fue unida a otra, esa otra."""
    vistas = 0
    while c is not None and c.unida_a_id is not None and vistas < 10:
        c = s.get(Clienta, c.unida_a_id)
        vistas += 1
    return c


def mapa_koibox(s: Session) -> dict[int, int]:
    """koibox_id -> id de la ficha visible. Para que las importaciones no resuciten fichas unidas."""
    filas = s.execute(select(Clienta.koibox_id, Clienta.id, Clienta.unida_a_id)
                      .where(Clienta.koibox_id.is_not(None))).all()
    destino = {cid: uid for _, cid, uid in filas if uid is not None}

    def raiz(i: int) -> int:
        for _ in range(10):
            if i not in destino:
                break
            i = destino[i]
        return i
    return {k: raiz(cid) for k, cid, _ in filas}


def unir(s: Session, principal_id: int, absorbida_id: int, por: str, motivo: str = "",
         datos: dict | None = None) -> UnionClienta:
    if principal_id == absorbida_id:
        raise HTTPException(400, "Elige dos fichas distintas")
    p, a = s.get(Clienta, principal_id), s.get(Clienta, absorbida_id)
    if p is None or a is None:
        raise HTTPException(404, "No existe la ficha")
    if p.unida_a_id is not None or a.unida_a_id is not None:
        raise HTTPException(409, "Una de las fichas ya está unida a otra")

    movidos: dict[str, list[int]] = {}
    for modelo in TABLAS:
        ids = list(s.scalars(select(modelo.id).where(modelo.clienta_id == a.id)))
        if ids:
            s.query(modelo).filter(modelo.id.in_(ids)).update({"clienta_id": p.id}, synchronize_session=False)
            movidos[modelo.__tablename__] = ids

    # Clientas del histórico de Flowww enlazadas a la absorbida (sus ventas de Flowww ya van en Venta): pasan a la
    # principal, o al rehacer las ventas de Flowww volverían a la ficha oculta
    flowww = {"clienta": list(s.scalars(select(FlowwwClienta.id_flowww).where(FlowwwClienta.clienta_id == a.id))),
              "candidata": list(s.scalars(select(FlowwwClienta.id_flowww).where(FlowwwClienta.candidata_id == a.id)))}
    if flowww["clienta"]:
        s.query(FlowwwClienta).filter(FlowwwClienta.id_flowww.in_(flowww["clienta"])) \
            .update({"clienta_id": p.id}, synchronize_session=False)
    if flowww["candidata"]:
        s.query(FlowwwClienta).filter(FlowwwClienta.id_flowww.in_(flowww["candidata"])) \
            .update({"candidata_id": p.id}, synchronize_session=False)

    # Vínculos: los que unían las dos fichas desaparecen (se guardan para deshacer); el resto pasa a la principal
    vinculos_borrados, vinculos_movidos = [], []
    for v in list(s.scalars(select(VinculoClienta).where(or_(VinculoClienta.clienta_id == a.id,
                                                              VinculoClienta.otra_id == a.id)))):
        otra = v.otra_id if v.clienta_id == a.id else v.clienta_id
        ya = s.scalar(select(VinculoClienta.id).where(
            or_((VinculoClienta.clienta_id == p.id) & (VinculoClienta.otra_id == otra),
                (VinculoClienta.otra_id == p.id) & (VinculoClienta.clienta_id == otra))))
        if otra == p.id or ya:
            vinculos_borrados.append({"clienta_id": v.clienta_id, "otra_id": v.otra_id, "tipo": v.tipo,
                                      "nota": v.nota, "por": v.por})
            s.delete(v)
        else:
            vinculos_movidos.append({"id": v.id, "lado": "clienta_id" if v.clienta_id == a.id else "otra_id"})
            setattr(v, "clienta_id" if v.clienta_id == a.id else "otra_id", p.id)

    antes = {}
    for campo in CAMPOS_RELLENABLES:
        mio, suyo = getattr(p, campo), getattr(a, campo)
        if (mio is None or mio == "") and suyo not in (None, ""):
            antes[campo] = _guardable(mio)
            setattr(p, campo, suyo)
    # Regla de david (21-dic-2026): si los teléfonos no coinciden, el de la otra ficha queda como secundario
    # (en «fijo» si está libre; si no, anotado en las notas)
    otro = con_prefijo(a.movil)
    if otro and (p.movil or "").strip() and _telefono(a) != _telefono(p) and otro not in (p.fijo or "") \
            and otro not in (p.notas or ""):
        if not (p.fijo or "").strip():
            antes.setdefault("fijo", _guardable(p.fijo))
            p.fijo = otro
        else:
            antes.setdefault("notas", p.notas)
            p.notas = ((p.notas or "").rstrip() + f"\nTeléfono secundario (ficha unida): {otro}").strip()
    # Datos que la persona editó antes de confirmar: mandan sobre lo que propone la regla
    for campo, valor in (datos or {}).items():
        if campo not in CAMPOS_EDITABLES:
            continue
        if campo == "fecha_nacimiento":
            valor = _leer_fecha(valor) if valor else None
        else:
            valor = (valor or "").strip()
        if getattr(p, campo) != valor:
            antes.setdefault(campo, _guardable(getattr(p, campo)))
            setattr(p, campo, valor)
            if campo == "movil":
                antes.setdefault("movil_normalizado", p.movil_normalizado)
                p.movil_normalizado = normalizar_movil(valor) if valor else ""
    # Al móvil que quede le falta el prefijo del país: se le suma (+34)
    if (p.movil or "").strip() and con_prefijo(p.movil) != (p.movil or "").strip():
        antes.setdefault("movil", _guardable(p.movil))
        antes.setdefault("movil_normalizado", p.movil_normalizado)
        p.movil = con_prefijo(p.movil)
        p.movil_normalizado = normalizar_movil(p.movil)
    for campo in ("total_citas_realizadas",):
        antes[campo] = getattr(p, campo)
        setattr(p, campo, (getattr(p, campo) or 0) + (getattr(a, campo) or 0))
    antes["importe_ventas"] = str(p.importe_ventas or 0)
    p.importe_ventas = (p.importe_ventas or 0) + (a.importe_ventas or 0)
    if (a.fecha_ultima_cita or "") > (p.fecha_ultima_cita or ""):
        antes["fecha_ultima_cita"] = p.fecha_ultima_cita
        p.fecha_ultima_cita = a.fecha_ultima_cita
    if a.fecha_alta and (not p.fecha_alta or a.fecha_alta < p.fecha_alta):
        antes["fecha_alta"] = p.fecha_alta
        p.fecha_alta = a.fecha_alta

    originales = {c: _guardable(getattr(a, c)) for c in ("nombre", "apellido1", "apellido2", "movil", "fijo", "email",
                                                          "fecha_nacimiento", "codigo", "notas", "koibox_id")}
    detalle = {"movidos": movidos, "flowww": flowww, "antes": antes, "originales": originales, "activa_antes": a.activa,
               "vinculos_borrados": vinculos_borrados, "vinculos_movidos": vinculos_movidos}
    a.unida_a_id, a.unida_en, a.activa = p.id, ahora(), False
    u = UnionClienta(principal_id=p.id, absorbida_id=a.id, por=por, motivo=motivo[:300],
                     detalle=json.dumps(detalle, ensure_ascii=False))
    s.add(u)
    s.flush()
    return u


def deshacer(s: Session, union_id: int) -> UnionClienta:
    u = s.get(UnionClienta, union_id)
    if u is None:
        raise HTTPException(404, "No existe esa unión")
    if u.deshecha_en is not None:
        raise HTTPException(409, "Esa unión ya se deshizo")
    p, a = s.get(Clienta, u.principal_id), s.get(Clienta, u.absorbida_id)
    if p.unida_a_id is not None:
        raise HTTPException(409, "La ficha principal se unió después a otra: deshaz antes esa unión")
    d = json.loads(u.detalle or "{}")
    for modelo in TABLAS:
        ids = d.get("movidos", {}).get(modelo.__tablename__)
        if ids:
            s.query(modelo).filter(modelo.id.in_(ids), modelo.clienta_id == p.id) \
                .update({"clienta_id": a.id}, synchronize_session=False)
    fw = d.get("flowww") or {}
    if fw.get("clienta"):
        s.query(FlowwwClienta).filter(FlowwwClienta.id_flowww.in_(fw["clienta"]), FlowwwClienta.clienta_id == p.id) \
            .update({"clienta_id": a.id}, synchronize_session=False)
    if fw.get("candidata"):
        s.query(FlowwwClienta).filter(FlowwwClienta.id_flowww.in_(fw["candidata"]), FlowwwClienta.candidata_id == p.id) \
            .update({"candidata_id": a.id}, synchronize_session=False)
    for campo, valor in d.get("antes", {}).items():
        if campo in CAMPOS_FECHA:
            valor = _leer_fecha(valor)
        elif campo == "importe_ventas":
            from decimal import Decimal
            valor = Decimal(valor)
        setattr(p, campo, valor)
    for m in d.get("vinculos_movidos", []):
        v = s.get(VinculoClienta, m["id"])
        if v is not None:
            setattr(v, m["lado"], a.id)
    for v in d.get("vinculos_borrados", []):
        s.add(VinculoClienta(**v))
    a.unida_a_id, a.unida_en, a.activa = None, None, d.get("activa_antes", True)
    u.deshecha_en = ahora()
    s.flush()
    return u


# --- Ficha resumida para comparar -----------------------------------------------------------------

def _cifras(s: Session, c: Clienta) -> dict:
    citas = s.scalar(select(func.count(Cita.id)).where(Cita.clienta_id == c.id)) or 0
    ventas = s.scalar(select(func.count(Venta.id)).where(Venta.clienta_id == c.id)) or 0
    bonos = s.scalar(select(func.count(BonoVendido.id)).where(BonoVendido.clienta_id == c.id)) or 0
    firmas = s.scalar(select(func.count(FirmaConsentimiento.id)).where(FirmaConsentimiento.clienta_id == c.id)) or 0
    return {"citas": citas, "ventas": ventas, "bonos": bonos, "consentimientos": firmas}


def _tarjeta(s: Session, c: Clienta) -> dict:
    return {"id": c.id, "nombre": c.etiqueta or "(sin nombre)", "nombre_pila": c.nombre, "apellido1": c.apellido1,
            "apellido2": c.apellido2, "movil": c.movil, "fijo": c.fijo, "email": c.email,
            "fecha_nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else None,
            "codigo": c.codigo, "alta": c.fecha_alta[:10] if c.fecha_alta else None,
            "ultima_cita": c.fecha_ultima_cita[:10] if c.fecha_ultima_cita else None,
            "ultima_visita": ultima_visita(s, c), **_cifras(s, c)}


class _Sombra:
    """Para comparar el par sin tocar la base de datos."""


@router.get("/duplicados", dependencies=[Depends(permiso("duplicados"))])
def lista_duplicados(nivel: str | None = Query(None, pattern="^(fuerte|dudosa|vinculo)$"),
                     pagina: int = Query(1, ge=1), s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    todas, info = proponer(s)
    cuentas = {n: sum(1 for p in todas if p["nivel"] == n) for n in ("fuerte", "dudosa", "vinculo")}
    filtradas = [p for p in todas if nivel is None or p["nivel"] == nivel]
    por_pagina = 20
    trozo = filtradas[(pagina - 1) * por_pagina: pagina * por_pagina]
    fichas = {c.id: c for c in s.scalars(select(Clienta).where(Clienta.id.in_({i for p in trozo for i in (p["a"], p["b"])})))}
    salida = []
    for p in trozo:
        a, b = _tarjeta(s, fichas[p["a"]]), _tarjeta(s, fichas[p["b"]])
        actividad = lambda t: t["citas"] + t["ventas"] + t["bonos"] + t["consentimientos"]  # noqa: E731
        # Regla de david (21-dic-2026): queda como principal la de la última visita (los datos que le falten los
        # toma de la otra al unir); a igualdad, la de más historial y luego la más antigua
        principal = a["id"] if (a["ultima_visita"] or "", actividad(a), -a["id"]) >= \
            (b["ultima_visita"] or "", actividad(b), -b["id"]) else b["id"]
        salida.append({**p, "a": a, "b": b, "principal_sugerida": principal})
    return {"total": len(filtradas), "por_pagina": por_pagina, "cuentas": cuentas, **info, "propuestas": salida}


class Union(BaseModel):
    principal_id: int
    absorbida_id: int
    motivo: str = Field("", max_length=300)
    datos: dict[str, str | None] | None = None  # valores finales editados (ver CAMPOS_EDITABLES)


@router.post("/duplicados/unir", status_code=201, dependencies=[Depends(permiso("duplicados"))])
def unir_fichas(datos: Union, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    d = datos.datos or {}
    if d.get("email") and "@" not in d["email"]:
        raise HTTPException(400, "El correo no es válido")
    if d.get("fecha_nacimiento"):
        try:
            date.fromisoformat(d["fecha_nacimiento"])
        except ValueError:
            raise HTTPException(400, "La fecha de nacimiento no es válida")
    if "nombre" in d and not (d["nombre"] or "").strip():
        raise HTTPException(400, "El nombre no puede quedar vacío")
    u = unir(s, datos.principal_id, datos.absorbida_id, q.nombre, datos.motivo, d)
    s.commit()
    return {"union_id": u.id, "principal_id": u.principal_id, "absorbida_id": u.absorbida_id}


@router.post("/duplicados/uniones/{union_id}/deshacer", dependencies=[Depends(permiso("duplicados"))])
def deshacer_union(union_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    u = deshacer(s, union_id)
    s.commit()
    return {"union_id": u.id, "principal_id": u.principal_id, "absorbida_id": u.absorbida_id}


@router.get("/duplicados/uniones", dependencies=[Depends(permiso("duplicados"))])
def historial_uniones(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> list[dict]:
    filas = s.scalars(select(UnionClienta).order_by(UnionClienta.id.desc()).limit(100))
    ids = set()
    uniones = list(filas)
    for u in uniones:
        ids.update((u.principal_id, u.absorbida_id))
    nombres = {c.id: c.etiqueta for c in s.scalars(select(Clienta).where(Clienta.id.in_(ids)))} if ids else {}
    return [{"id": u.id, "principal": {"id": u.principal_id, "nombre": nombres.get(u.principal_id, "")},
             "absorbida": {"id": u.absorbida_id, "nombre": nombres.get(u.absorbida_id, "")}, "por": u.por,
             "motivo": u.motivo, "creada": u.creada.isoformat(), "deshecha": u.deshecha_en is not None,
             "originales": json.loads(u.detalle or "{}").get("originales", {})} for u in uniones]


class NoEsLaMisma(BaseModel):
    a_id: int
    b_id: int


@router.post("/duplicados/no-es-la-misma", status_code=201, dependencies=[Depends(permiso("duplicados"))])
def no_es_la_misma(datos: NoEsLaMisma, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    a, b = _par(datos.a_id, datos.b_id)
    if a == b or s.get(Clienta, a) is None or s.get(Clienta, b) is None:
        raise HTTPException(400, "Fichas no válidas")
    if s.scalar(select(ParejaRevisada.id).where(ParejaRevisada.a_id == a, ParejaRevisada.b_id == b)) is None:
        s.add(ParejaRevisada(a_id=a, b_id=b, por=q.nombre))
        s.commit()
    return {"ok": True}


# --- Segunda opinión de la IA (opcional) ---------------------------------------------------------

def datos_para_ia(s: Session, a: Clienta, b: Clienta) -> dict:
    """Lo ÚNICO que ve la IA: nombre, apellidos, nacimiento y cifras. Sin teléfono, email, DNI ni salud."""
    def ficha(c):
        return {"nombre": c.nombre, "apellido1": c.apellido1, "apellido2": c.apellido2,
                "nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else None, **_cifras(s, c)}
    r = comparar(a, b, emails_comunes(s)) or {"motivos": []}
    return {"ficha_a": ficha(a), "ficha_b": ficha(b),
            "coincidencias": [m for m in r["motivos"] if "email" not in m and "teléfono" not in m] +
                             (["coincide el email"] if "mismo email" in r["motivos"] else []) +
                             (["coincide el teléfono"] if "mismo teléfono" in r["motivos"] else [])}


PROMPT_IA = ("Eres una ayudante de un salón de belleza español. Decide si dos fichas de cliente son la misma "
             "persona. Reglas: nunca basta el nombre solo; Lucy y Lucía son personas distintas (nombres de pila "
             "distintos no se igualan); un teléfono compartido suele ser de una familia; fecha de nacimiento "
             "igual con mismo nombre es una coincidencia fuerte. Responde SOLO con JSON: "
             '{"veredicto": "misma"|"familia"|"distintas"|"no_se", "razon": "una frase en español"}.')


def consultar_ia(cliente, modelo: str, datos: dict) -> dict:
    r = cliente.messages.create(model=modelo, max_tokens=200, system=PROMPT_IA,
                                messages=[{"role": "user", "content": json.dumps(datos, ensure_ascii=False)}])
    texto = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    m = re.search(r"\{.*\}", texto, re.S)
    try:
        out = json.loads(m.group(0)) if m else {}
    except ValueError:
        out = {}
    veredicto = out.get("veredicto") if out.get("veredicto") in ("misma", "familia", "distintas", "no_se") else "no_se"
    return {"veredicto": veredicto, "razon": str(out.get("razon", ""))[:300]}


@router.get("/duplicados/{a_id}/{b_id}/ia", dependencies=[Depends(permiso("duplicados"))])
def segunda_opinion(a_id: int, b_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    import os
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "La IA no está configurada (falta ANTHROPIC_API_KEY)")
    a, b = s.get(Clienta, a_id), s.get(Clienta, b_id)
    if a is None or b is None:
        raise HTTPException(404, "No existe la ficha")
    import anthropic
    from ..config import Settings
    try:
        return consultar_ia(anthropic.Anthropic(), os.environ.get("CLAUDE_MODEL", Settings.claude_model),
                            datos_para_ia(s, a, b))
    except anthropic.APIError:
        raise HTTPException(502, "La IA no ha respondido")


# --- Vínculos --------------------------------------------------------------------------------------

class VinculoNuevo(BaseModel):
    otra_id: int
    tipo: str  # lo que ESTA clienta es de la otra: «hijo» = esta es hijo/a de la otra
    nota: str = Field("", max_length=300)


def _vinculos_de(s: Session, cid: int) -> list[dict]:
    filas = list(s.scalars(select(VinculoClienta).where(or_(VinculoClienta.clienta_id == cid,
                                                             VinculoClienta.otra_id == cid))))
    otras = {(v.otra_id if v.clienta_id == cid else v.clienta_id) for v in filas}
    # Las no activas no aparecen como parientes (el vínculo se conserva por si vuelven a estarlo)
    nombres = {c.id: c for c in s.scalars(solo_activas(select(Clienta).where(Clienta.id.in_(otras))))} if otras else {}
    salida = []
    for v in filas:
        propio = v.clienta_id == cid
        otra = nombres.get(v.otra_id if propio else v.clienta_id)
        if otra is None:
            continue
        # «otra es <tipo> de mí»: si yo soy el lado clienta, la otra es el inverso de v.tipo
        tipo_otra = TIPOS[v.tipo][0] if propio else v.tipo
        salida.append({"id": v.id, "otra_id": otra.id,
                       "otra": otra.etiqueta, "movil": otra.movil, "ultima_visita": ultima_visita(s, otra),
                       "tipo": tipo_otra, "texto": TIPOS[tipo_otra][1], "nota": v.nota, "por": v.por})
    return sorted(salida, key=lambda x: x["otra"])


@router.post("/clientas/{clienta_id}/no-activa", dependencies=[Depends(permiso("duplicados"))])
def poner_no_activa(clienta_id: int, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    """La aparta de búsquedas, duplicados, familias y cifras; Koibox no la reactiva. Se revierte con /activa."""
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    c.baja_manual = True
    s.commit()
    return {"id": c.id, "activa": False}


@router.post("/clientas/{clienta_id}/activa", dependencies=[Depends(permiso("duplicados"))])
def quitar_baja_manual(clienta_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    c.baja_manual = False
    s.commit()
    return {"id": c.id, "baja_manual": False}


@router.get("/clientas/{clienta_id}/vinculos", dependencies=[Depends(permiso("duplicados"))])
def vinculos(clienta_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    # Sin vínculo, mismo teléfono o email: sugerencias para crear uno con un clic
    sugeridas = []
    ya = {v["otra_id"] for v in _vinculos_de(s, c.id)}
    condiciones = []
    if _telefono(c):
        condiciones.append(Clienta.movil_normalizado == _telefono(c))
    if _email(c) and _email(c) not in emails_comunes(s):
        condiciones.append(func.lower(Clienta.email) == _email(c))
    if condiciones:
        for o in s.scalars(solo_activas(select(Clienta).where(Clienta.id != c.id, Clienta.unida_a_id.is_(None),
                                                              or_(*condiciones))).limit(10)):
            if o.id not in ya:
                sugeridas.append({"id": o.id, "nombre": o.etiqueta, "movil": o.movil,
                                  "ultima_visita": ultima_visita(s, o),
                                  "motivo": "mismo teléfono" if _telefono(o) == _telefono(c) else "mismo email",
                                  "parentesco": sugerir_parentesco(c, o)})
    return {"vinculos": _vinculos_de(s, c.id), "sugeridas": sugeridas,
            "tipos": [{"tipo": k, "texto": v[1]} for k, v in TIPOS.items()]}


@router.post("/clientas/{clienta_id}/vinculos", status_code=201, dependencies=[Depends(permiso("duplicados"))])
def crear_vinculo(clienta_id: int, datos: VinculoNuevo, s: Session = Depends(sesion),
                  q: Quien = Depends(quien)) -> dict:
    if datos.tipo not in TIPOS:
        raise HTTPException(400, "Tipo de vínculo no válido")
    if clienta_id == datos.otra_id:
        raise HTTPException(400, "No se puede vincular a un cliente consigo mismo")
    c, o = s.get(Clienta, clienta_id), s.get(Clienta, datos.otra_id)
    if c is None or o is None or c.unida_a_id or o.unida_a_id:
        raise HTTPException(404, "No existe la ficha")
    ya = s.scalar(select(VinculoClienta.id).where(
        or_((VinculoClienta.clienta_id == c.id) & (VinculoClienta.otra_id == o.id),
            (VinculoClienta.clienta_id == o.id) & (VinculoClienta.otra_id == c.id))))
    if ya:
        raise HTTPException(409, "Ya están vinculados: borra el vínculo para cambiarlo")
    v = VinculoClienta(clienta_id=c.id, otra_id=o.id, tipo=datos.tipo, nota=datos.nota.strip(), por=q.nombre)
    s.add(v)
    s.commit()
    return {"id": v.id}


@router.delete("/vinculos/{vinculo_id}", status_code=204, dependencies=[Depends(permiso("duplicados"))])
def borrar_vinculo(vinculo_id: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> None:
    v = s.get(VinculoClienta, vinculo_id)
    if v is None:
        raise HTTPException(404, "No existe")
    s.delete(v)
    s.commit()
