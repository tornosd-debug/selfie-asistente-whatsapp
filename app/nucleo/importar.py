"""Importar la exportación de clientas de Koibox (Excel o CSV).

La API de Koibox prohíbe descargar todas las fichas de golpe, así que la copia automática
solo trae las clientas con citas recientes o próximas. Las demás vienen de la exportación
que el propietario descarga en Koibox y sube en la app (pestaña Equipo).

- Las columnas se reconocen por su nombre, con o sin tildes ni mayúsculas.
- Se cruza por id de Koibox si viene; si no, por móvil; si tampoco, por email.
- Una ficha ya leída de la API de Koibox no se pisa: solo se rellenan sus huecos.
- El DNI se guarda cifrado (sin NUCLEO_CLAVE_CIFRADO se descarta).
- La respuesta solo da cifras, nunca datos de clientas.
"""

from __future__ import annotations

import csv
import io
import logging
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from .cifrado import Cifrador
from .modelos import Clienta, ahora
from .sync import normalizar_movil

log = logging.getLogger("selfie.nucleo.importar")
MAX_FILAS = 50_000


def _clave(texto: object) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in t).split())


# columna normalizada -> campo
COLUMNAS = {
    # El «Código» de la exportación de Koibox es el número de clienta que ve el equipo, NO el id de la API:
    # no se usa para cruzar (se cruza por móvil o email).
    "id": "koibox_id", "id cliente": "koibox_id", "id koibox": "koibox_id",
    "nombre": "nombre", "nombre cliente": "nombre",
    "apellido1": "apellido1", "apellido 1": "apellido1", "primer apellido": "apellido1", "apellido": "apellido1",
    "apellido2": "apellido2", "apellido 2": "apellido2", "segundo apellido": "apellido2",
    "apellidos": "apellidos", "nombre completo": "nombre_completo", "cliente": "nombre_completo",
    "movil": "movil", "telefono movil": "movil", "tel movil": "movil", "celular": "movil", "whatsapp": "movil",
    "telefono": "telefono", "tel": "telefono", "telefono 1": "telefono",
    "fijo": "fijo", "telefono fijo": "fijo", "telefono 2": "fijo",
    "prefijo": "prefijo", "prefijo tel": "prefijo", "prefijo telefono": "prefijo",
    "email": "email", "e mail": "email", "correo": "email", "correo electronico": "email", "mail": "email",
    "dni": "dni", "nif": "dni", "dni nif": "dni", "nie": "dni", "documento": "dni",
    "fecha nacimiento": "fecha_nacimiento", "fecha de nacimiento": "fecha_nacimiento", "nacimiento": "fecha_nacimiento",
    "cumpleanos": "fecha_nacimiento",
    "notas": "notas", "observaciones": "notas", "comentarios": "notas", "nota": "notas",
    "fecha alta": "fecha_alta", "fecha de alta": "fecha_alta", "alta": "fecha_alta", "fecha creacion": "fecha_alta",
    "ultima cita": "fecha_ultima_cita", "fecha ultima cita": "fecha_ultima_cita", "ultima visita": "fecha_ultima_cita",
    "citas realizadas": "total_citas_realizadas", "total citas": "total_citas_realizadas", "n citas": "total_citas_realizadas",
    "importe ventas": "importe_ventas", "total ventas": "importe_ventas", "ventas": "importe_ventas",
    "total gastado": "importe_ventas", "facturado": "importe_ventas", "ingresos": "importe_ventas",
    "sms": "acepta_sms", "acepta sms": "acepta_sms", "notificaciones sms": "acepta_sms",
    "acepta email": "acepta_email", "notificaciones email": "acepta_email",
    "rgpd": "acepta_rgpd", "acepta rgpd": "acepta_rgpd", "lopd": "acepta_rgpd", "proteccion de datos": "acepta_rgpd",
}


def leer_tabla(nombre: str, datos: bytes) -> list[list]:
    """Filas (la primera, la cabecera) de un .xlsx o un .csv."""
    if nombre.lower().endswith((".xlsx", ".xlsm")) or datos[:2] == b"PK":
        from openpyxl import load_workbook
        libro = load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
        hoja = libro.worksheets[0]
        filas = [list(f) for f, _ in zip(hoja.iter_rows(values_only=True), range(MAX_FILAS + 1))]
        libro.close()
        return filas
    if nombre.lower().endswith(".xls"):
        raise ValueError("El formato .xls antiguo no se puede leer: en Excel, «Guardar como» .xlsx o CSV.")
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            texto = datos.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialecto = csv.Sniffer().sniff(texto[:5000], delimiters=";,\t|")
    except csv.Error:
        class dialecto(csv.excel):  # noqa: N801
            delimiter = ";" if texto[:2000].count(";") > texto[:2000].count(",") else ","
    return [f for f, _ in zip(csv.reader(io.StringIO(texto), dialecto), range(MAX_FILAS + 1))]


def _cabecera(filas: list[list]) -> tuple[int, dict[int, str], list[str]]:
    """Busca la cabecera en las 10 primeras filas: la que más columnas reconoce."""
    mejor = (-1, {}, [])
    for i, fila in enumerate(filas[:10]):
        mapa, desconocidas = {}, []
        for j, celda in enumerate(fila):
            campo = COLUMNAS.get(_clave(celda))
            if campo and campo not in mapa.values():
                mapa[j] = campo
            elif celda not in (None, ""):
                desconocidas.append(str(celda)[:40])
        if len(mapa) > len(mejor[1]):
            mejor = (i, mapa, desconocidas)
    return mejor


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _fecha(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = _txt(v)
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            continue
    return None


def _si(v) -> bool:
    return _clave(v) in ("si", "s", "1", "true", "x", "yes", "verdadero", "acepta", "aceptado")


def _entero(v) -> int | None:
    t = _txt(v).replace(".", "").replace(",", "")
    return int(t) if t.isdigit() else None


def _dinero(v) -> Decimal | None:
    t = _txt(v).replace("€", "").replace(" ", "")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return Decimal(t) if t else None
    except InvalidOperation:
        return None


def importar_clientas(s: Session, cifrador: Cifrador | None, filas: list[list]) -> dict:
    inicio, mapa, desconocidas = _cabecera(filas)
    campos = set(mapa.values())
    if not campos & {"nombre", "nombre_completo"} or not campos & {"movil", "telefono", "email", "koibox_id"}:
        raise ValueError("No reconozco las columnas: hacen falta al menos el nombre y el móvil o el email. Revisa que la primera fila sea la de los títulos.")
    datos = filas[inicio + 1:]
    if len(datos) > MAX_FILAS:
        raise ValueError(f"Demasiadas filas (máximo {MAX_FILAS}).")

    # Índices para cruzar sin una consulta por fila
    todas = list(s.scalars(select(Clienta)))
    por_id = {c.koibox_id: c for c in todas if c.koibox_id is not None}
    por_movil = {c.movil_normalizado: c for c in todas if c.movil_normalizado}
    por_email = {c.email.lower(): c for c in todas if c.email}
    r = {"filas": len(datos), "creadas": 0, "actualizadas": 0, "sin_cambios": 0, "omitidas": 0,
         "dni_cifrados": 0, "dni_descartados": 0, "columnas_usadas": sorted(campos),
         "columnas_ignoradas": desconocidas[:30]}

    for fila in datos:
        v = {campo: fila[j] if j < len(fila) else None for j, campo in mapa.items()}
        if not any(_txt(x) for x in v.values()):
            continue
        nombre, ap1, ap2 = _txt(v.get("nombre")), _txt(v.get("apellido1")), _txt(v.get("apellido2"))
        if v.get("apellidos") and not ap1:
            partes = _txt(v["apellidos"]).split(None, 1)
            ap1, ap2 = (partes + [""])[:2] if partes else ("", "")
        if not nombre and v.get("nombre_completo"):
            nombre = _txt(v["nombre_completo"])
        movil = _txt(v.get("movil")) or _txt(v.get("telefono"))
        prefijo = "".join(ch for ch in _txt(v.get("prefijo")) if ch.isdigit()) or "34"
        movil_n = normalizar_movil(movil, prefijo) if movil else ""
        email = _txt(v.get("email")).lower()
        kid = _entero(v.get("koibox_id"))
        if not nombre or not (kid or len(movil_n) >= 9 or "@" in email):
            r["omitidas"] += 1
            continue

        c = (por_id.get(kid) if kid else None) or (por_movil.get(movil_n) if movil_n else None) \
            or (por_email.get(email) if email else None)
        nueva = c is None
        if nueva:
            c = Clienta(koibox_id=kid)
            s.add(c)
        protegida = c.ficha_leida_en is not None  # ya leída de la API: solo se rellenan huecos
        cambios = 0

        def poner(campo, valor):
            nonlocal cambios
            if valor in (None, ""):
                return
            actual = getattr(c, campo)
            if protegida and actual not in (None, "", 0, False, Decimal("0")):
                return
            if actual != valor:
                setattr(c, campo, valor)
                cambios += 1

        if kid and c.koibox_id is None and kid not in por_id:
            c.koibox_id = kid
            cambios += 1
        poner("nombre", nombre[:120])
        poner("apellido1", ap1[:120])
        poner("apellido2", ap2[:120])
        poner("movil", movil[:30])
        poner("movil_normalizado", movil_n[:20])
        poner("fijo", _txt(v.get("fijo"))[:30])
        poner("email", email[:200])
        poner("fecha_nacimiento", _fecha(v.get("fecha_nacimiento")))
        poner("notas", _txt(v.get("notas")))
        poner("fecha_alta", _txt(v.get("fecha_alta"))[:40])
        poner("fecha_ultima_cita", _txt(v.get("fecha_ultima_cita"))[:40])
        poner("total_citas_realizadas", _entero(v.get("total_citas_realizadas")))
        poner("importe_ventas", _dinero(v.get("importe_ventas")))
        for campo in ("acepta_sms", "acepta_email", "acepta_rgpd"):
            if campo in v and not protegida:
                poner(campo, _si(v[campo]) or None)
        dni = _txt(v.get("dni")).upper()
        if dni and not c.dni_cifrado:
            if cifrador:
                c.dni_cifrado = cifrador.cifrar(dni)
                r["dni_cifrados"] += 1
                cambios += 1
            else:
                r["dni_descartados"] += 1

        if nueva:
            r["creadas"] += 1
            if kid:
                por_id[kid] = c
            if movil_n:
                por_movil[movil_n] = c
            if email:
                por_email[email] = c
        elif cambios:
            r["actualizadas"] += 1
        else:
            r["sin_cambios"] += 1
    s.commit()
    log.info("Importación de clientas: %s", {k: v for k, v in r.items() if k != "columnas_ignoradas"})
    return r
