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
from .uva import nombre_interno
from .sync import normalizar_movil

log = logging.getLogger("selfie.nucleo.importar")
MAX_FILAS = 50_000


def _clave(texto: object) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in t).split())


# columna normalizada -> campo
COLUMNAS = {
    # El «Código» de la exportación de Koibox es el número de clienta que ve el equipo, NO el id de la API:
    # no se usa para cruzar (se cruza por móvil o email); se guarda para enseñarlo en Clientes.
    "codigo": "codigo", "codigo cliente": "codigo", "codigo de cliente": "codigo", "n cliente": "codigo",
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


def leer_tabla(nombre: str, datos: bytes, maximo: int = MAX_FILAS) -> list[list]:
    """Filas (la primera, la cabecera) de un .xlsx o un .csv."""
    if nombre.lower().endswith((".xlsx", ".xlsm")) or datos[:2] == b"PK":
        from openpyxl import load_workbook
        libro = load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
        hoja = libro.worksheets[0]
        filas = [list(f) for f, _ in zip(hoja.iter_rows(values_only=True), range(maximo + 1))]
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
    return [f for f, _ in zip(csv.reader(io.StringIO(texto), dialecto), range(maximo + 1))]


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
        if not c.codigo:
            poner("codigo", _txt(v.get("codigo")).removesuffix(".0")[:30])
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


# --- Historial de citas (exportación de la Agenda de Koibox) ----------------------
#
# Columnas de Koibox (vistas 2026-12-17): Código, Cliente, Teléfono, Empleado, Fecha (AAAA-MM-DD),
# Hora (HH:MM:SS), Título, Estado, Observaciones, Fecha último movimiento, Servicios (uno por línea,
# " -Nombre"), Recursos. No trae precio: los importes vendrán de la exportación de ventas.
#
# - Solo se importan citas de hace más de DIAS_COPIA días: las recientes y futuras ya las trae
#   la copia automática por la API (y así no se duplican).
# - Las citas importadas no llevan id de Koibox (origen «exportación»): la copia automática nunca
#   las marca como borradas ni las pisa.
# - No se duplican: se cruza por clienta, fecha, hora y profesional.

from datetime import time, timedelta  # noqa: E402

from .modelos import Cita, EstadoCita, Profesional, Recurso, Servicio  # noqa: E402

DIAS_COPIA = 31
MAX_FILAS_CITAS = 400_000
ORIGEN_EXPORTACION = "exportación Koibox"

COLUMNAS_CITAS = {
    "codigo": "codigo", "id": "codigo", "id cita": "codigo",
    "cliente": "cliente", "clienta": "cliente", "nombre cliente": "cliente",
    "telefono": "telefono", "movil": "telefono", "telefono movil": "telefono",
    "empleado": "empleado", "empleada": "empleado", "profesional": "empleado",
    "fecha": "fecha", "fecha cita": "fecha",
    "hora": "hora", "hora inicio": "hora", "inicio": "hora",
    "hora fin": "hora_fin", "fin": "hora_fin",
    "titulo": "titulo",
    "estado": "estado",
    "observaciones": "observaciones", "notas": "observaciones",
    "servicios": "servicios", "servicio": "servicios",
    "recursos": "recursos", "recurso": "recursos", "cabina": "recursos", "cabinas": "recursos",
}


def _hora(v) -> time | None:
    if isinstance(v, time):
        return v
    if isinstance(v, datetime):
        return v.time()
    t = _txt(v)
    for formato in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(t, formato).time()
        except ValueError:
            continue
    return None


def _servicios_de(texto) -> list[str]:
    nombres = []
    for linea in _txt(texto).replace("\r", "\n").split("\n"):
        n = linea.strip().lstrip("-•·").strip()
        if n:
            nombres.append(n)
    return nombres


def importar_citas(s: Session, filas: list[list], hoy: date | None = None) -> dict:
    hoy = hoy or date.today()
    limite = hoy - timedelta(days=DIAS_COPIA)
    # Cabecera: la fila (de las 10 primeras) que más columnas reconoce
    inicio, mapa = -1, {}
    for i, fila in enumerate(filas[:10]):
        m = {}
        for j, celda in enumerate(fila):
            campo = COLUMNAS_CITAS.get(_clave(celda))
            if campo and campo not in m.values():
                m[j] = campo
        if len(m) > len(mapa):
            inicio, mapa = i, m
    if not {"fecha", "cliente"} <= set(mapa.values()):
        raise ValueError("No reconozco las columnas: esto no parece la exportación de la Agenda de Koibox "
                         "(faltan Fecha o Cliente).")
    datos = filas[inicio + 1:]
    if len(datos) > MAX_FILAS_CITAS:
        raise ValueError(f"Demasiadas filas (máximo {MAX_FILAS_CITAS}). Expórtalo por años.")

    clientas = list(s.scalars(select(Clienta)))
    por_movil = {c.movil_normalizado: c for c in clientas if c.movil_normalizado}
    por_nombre: dict[str, Clienta] = {}
    for c in clientas:
        por_nombre.setdefault(_clave(c.nombre_completo), c)
    profesionales = {_clave(p.nombre): p for p in s.scalars(select(Profesional))}
    servicios = {_clave(x.nombre): x for x in s.scalars(select(Servicio))}
    estados = {_clave(e.nombre): e for e in s.scalars(select(EstadoCita))}
    recursos = {_clave(x.nombre): x for x in s.scalars(select(Recurso))}
    existentes = set(s.execute(select(Cita.clienta_id, Cita.fecha, Cita.hora_inicio, Cita.profesional_id)
                               .where(Cita.fecha < limite)).all())

    r = {"filas": len(datos), "importadas": 0, "ya_estaban": 0, "recientes_omitidas": 0, "omitidas": 0,
         "clientas_nuevas": 0, "servicios_sin_catalogo": 0, "profesionales_nuevas": 0, "recursos_nuevos": 0}
    sin_catalogo: set[str] = set()
    for fila in datos:
        v = {campo: fila[j] if j < len(fila) else None for j, campo in mapa.items()}
        fecha = _fecha(v.get("fecha"))
        nombre = _txt(v.get("cliente"))
        if fecha is None or not nombre:
            r["omitidas"] += 1
            continue
        if fecha >= limite:
            r["recientes_omitidas"] += 1
            continue
        # Clienta: por móvil; si no, por nombre completo; si no, nueva
        movil = _txt(v.get("telefono"))
        movil_n = normalizar_movil(movil) if movil else ""
        c = (por_movil.get(movil_n) if len(movil_n) >= 9 else None) or por_nombre.get(_clave(nombre))
        if c is None:
            partes = nombre.split()
            c = Clienta(nombre=partes[0][:120], apellido1=(partes[1] if len(partes) > 1 else "")[:120],
                        apellido2=" ".join(partes[2:])[:120], movil=movil[:30], movil_normalizado=movil_n[:20])
            s.add(c)
            s.flush()
            r["clientas_nuevas"] += 1
            if movil_n:
                por_movil[movil_n] = c
            por_nombre[_clave(nombre)] = c
        # Profesional y estado por nombre (se crean si no existen: antiguas empleadas)
        p = None
        empleado = _txt(v.get("empleado"))
        if empleado:
            p = profesionales.get(_clave(empleado))
            if p is None:
                p = Profesional(nombre=empleado[:120], activa=False)
                s.add(p)
                s.flush()
                profesionales[_clave(empleado)] = p
                r["profesionales_nuevas"] += 1
        e = None
        estado = _txt(v.get("estado"))
        if estado:
            e = estados.get(_clave(estado))
            if e is None:
                e = EstadoCita(nombre=estado[:80])
                s.add(e)
                s.flush()
                estados[_clave(estado)] = e
        hora = _hora(v.get("hora"))
        clave = (c.id, fecha, hora, p.id if p else None)
        if clave in existentes:
            r["ya_estaban"] += 1
            continue
        existentes.add(clave)
        nombres = _servicios_de(v.get("servicios"))
        encontrados = []
        for n in nombres:
            sv = servicios.get(_clave(n))
            if sv is None:
                sin_catalogo.add(n)
                r["servicios_sin_catalogo"] += 1
            elif sv not in encontrados:
                encontrados.append(sv)
        titulo = _txt(v.get("titulo")) or ", ".join(nombres)
        cita = Cita(fecha=fecha, hora_inicio=hora, hora_fin=_hora(v.get("hora_fin")), clienta_id=c.id,
                    profesional_id=p.id if p else None, estado_id=e.id if e else None, titulo=titulo[:300],
                    observaciones=_txt(v.get("observaciones")), origen=ORIGEN_EXPORTACION)
        cita.servicios = encontrados
        usados = []
        for n in _servicios_de(_txt(v.get("recursos")).replace(",", "\n")):
            rc = recursos.get(_clave(n))
            if rc is None:
                # Recurso antiguo o aún no copiado: se crea apagado; la copia de Koibox lo adopta por nombre
                rc = Recurso(nombre=n[:160], activo=False)
                s.add(rc)
                s.flush()
                recursos[_clave(n)] = rc
                r["recursos_nuevos"] += 1
            if rc not in usados:
                usados.append(rc)
        cita.recursos = usados
        s.add(cita)
        r["importadas"] += 1
        if r["importadas"] % 2000 == 0:
            s.flush()
    s.commit()
    r["servicios_sin_catalogo_distintos"] = len(sin_catalogo)
    log.info("Importación de citas: %s", r)
    return r


# --- Ventas (Caja → Buscar venta → Exportar ventas, hoja «General») ---------------
#
# Estructura vista en la exportación de Koibox (2026-12-17): por cada ticket, una fila por
# concepto (servicio o producto, con Empleado = quien lo hizo), luego una fila «Total Ticket»
# (Empleado = quien cobró, Forma de pago, Deuda) y una fila vacía. Los tickets «R-…» son
# rectificativas (devoluciones), con importes negativos.
# - Un ticket que ya está no se vuelve a importar.
# - Clienta por email; si no, por nombre completo; si no, se guarda solo el nombre.

from zoneinfo import ZoneInfo  # noqa: E402

from .modelos import LineaVenta, Venta  # noqa: E402

TZ_CENTRO = ZoneInfo("Europe/Madrid")
TOTAL_TICKET = "total ticket"

COLUMNAS_VENTAS = {
    "fecha venta": "fecha", "fecha": "fecha", "ticket": "ticket", "codigo de cliente": "codigo_cliente",
    "email": "email", "cliente": "cliente", "empleado": "empleado", "concepto": "concepto",
    "categoria": "categoria", "cantidad": "cantidad", "subtotal": "subtotal", "impuesto": "impuesto",
    "cuota": "cuota", "descuento": "descuento", "total": "total", "forma de pago": "forma_pago",
    "deuda": "deuda",
}


def _num(v) -> Decimal:
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    return (_dinero(v) or Decimal("0")).quantize(Decimal("0.01"))


def _momento(v) -> datetime | None:
    if isinstance(v, datetime):
        d = v
    else:
        t = _txt(v)
        d = None
        for formato in ("%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                d = datetime.strptime(t.split(".")[0], formato)
                break
            except ValueError:
                continue
        if d is None:
            return None
    return d.replace(tzinfo=TZ_CENTRO) if d.tzinfo is None else d


def importar_ventas(s: Session, filas: list[list]) -> dict:
    inicio, mapa = -1, {}
    for i, fila in enumerate(filas[:10]):
        m = {}
        for j, celda in enumerate(fila):
            campo = COLUMNAS_VENTAS.get(_clave(celda))
            if campo and campo not in m.values():
                m[j] = campo
        if len(m) > len(mapa):
            inicio, mapa = i, m
    if not {"ticket", "concepto", "total"} <= set(mapa.values()):
        raise ValueError("No reconozco las columnas: esto no parece la exportación de ventas de Koibox "
                         "(Caja → Buscar venta → Exportar ventas).")
    datos = filas[inicio + 1:]
    if len(datos) > MAX_FILAS_CITAS:
        raise ValueError("Demasiadas filas: expórtalo por años.")

    clientas = list(s.scalars(select(Clienta)))
    por_email = {c.email.lower(): c for c in clientas if c.email}
    por_nombre: dict[str, Clienta] = {}
    for c in clientas:
        por_nombre.setdefault(_clave(c.nombre_completo), c)
    profesionales = {_clave(p.nombre): p for p in s.scalars(select(Profesional))}
    servicios = {_clave(x.nombre): x for x in s.scalars(select(Servicio))}
    ya = set(s.scalars(select(Venta.ticket)))

    def profesional(nombre: str) -> Profesional | None:
        if not nombre:
            return None
        nombre = nombre_interno(nombre)
        p = profesionales.get(_clave(nombre))
        if p is None:
            p = Profesional(nombre=nombre[:120], activa=False)
            s.add(p)
            s.flush()
            profesionales[_clave(nombre)] = p
            r["profesionales_nuevas"] += 1
        return p

    r = {"tickets": 0, "importados": 0, "ya_estaban": 0, "lineas": 0, "devoluciones": 0,
         "sin_clienta": 0, "profesionales_nuevas": 0, "importe": 0.0, "desde": None, "hasta": None}
    lineas: list[dict] = []
    for fila in datos + [[]]:
        v = {campo: fila[j] if j < len(fila) else None for j, campo in mapa.items()}
        if not any(_txt(x) for x in v.values()):
            continue
        ticket = _txt(v.get("ticket"))
        if _clave(v.get("concepto")) != TOTAL_TICKET:
            if ticket:
                lineas.append(v)
            continue
        # Fila «Total Ticket»: cierra el ticket con sus líneas
        propias = [x for x in lineas if _txt(x.get("ticket")) == ticket]
        lineas = [x for x in lineas if _txt(x.get("ticket")) != ticket]
        r["tickets"] += 1
        if not ticket or ticket in ya:
            r["ya_estaban"] += 1
            continue
        fecha = _momento(v.get("fecha")) or (_momento(propias[0].get("fecha")) if propias else None)
        if fecha is None:
            continue
        email = _txt(v.get("email")).lower()
        nombre = _txt(v.get("cliente"))
        c = (por_email.get(email) if email else None) or (por_nombre.get(_clave(nombre)) if nombre else None)
        if c is None:
            r["sin_clienta"] += 1
        venta = Venta(ticket=ticket[:40], fecha=fecha, clienta_id=c.id if c else None, nombre_clienta=nombre[:200],
                      cobrada_por_id=(p.id if (p := profesional(_txt(v.get("empleado")))) else None),
                      forma_pago=_txt(v.get("forma_pago"))[:40], subtotal=_num(v.get("subtotal")),
                      impuestos=_num(v.get("cuota")), descuento=_num(v.get("descuento")),
                      total=_num(v.get("total")), deuda=_num(v.get("deuda")), origen="exportación Koibox")
        for x in propias:
            concepto = _txt(x.get("concepto"))
            pct = _txt(x.get("impuesto")).replace("%", "").replace(",", ".")
            hecha = profesional(_txt(x.get("empleado")))
            sv = servicios.get(_clave(concepto))
            venta.lineas.append(LineaVenta(
                concepto=concepto[:300], categoria=_txt(x.get("categoria"))[:120], servicio_id=sv.id if sv else None,
                realizada_por_id=hecha.id if hecha else None,
                cantidad=_num(x.get("cantidad")) if _txt(x.get("cantidad")) else Decimal("1"),
                subtotal=_num(x.get("subtotal")), impuesto_pct=Decimal(pct) if pct.replace(".", "").isdigit() else None,
                cuota=_num(x.get("cuota")), descuento=_num(x.get("descuento")), total=_num(x.get("total"))))
        s.add(venta)
        ya.add(ticket)
        r["importados"] += 1
        r["lineas"] += len(propias)
        r["importe"] += float(venta.total)
        if ticket.upper().startswith("R-"):
            r["devoluciones"] += 1
        dia = fecha.date().isoformat()
        r["desde"] = min(r["desde"] or dia, dia)
        r["hasta"] = max(r["hasta"] or dia, dia)
        if r["importados"] % 1000 == 0:
            s.flush()
    s.commit()
    r["importe"] = round(r["importe"], 2)
    log.info("Importación de ventas: %s", r)
    return r


# --- Plantillas vacías para cada importador ------------------------------------------

PLANTILLAS = {
    "clientas": {
        "columnas": ["Nombre", "Primer apellido", "Segundo apellido", "Móvil", "Fijo", "Email", "DNI",
                     "Fecha de nacimiento", "Observaciones"],
        "ayuda": ["Una fila por clienta. Hacen falta el nombre y el móvil o el email.",
                  "Móvil con o sin +34 y con o sin espacios. Fecha de nacimiento como 31/12/1990.",
                  "Si ya existe (mismo móvil o email), solo se rellenan los huecos.",
                  "Vale también el Excel de Koibox: Clientes → Exportar."],
    },
    "citas": {
        "columnas": ["Cliente", "Teléfono", "Empleado", "Fecha", "Hora", "Título", "Estado", "Observaciones",
                     "Servicios", "Recursos"],
        "ayuda": ["Una fila por cita. Fecha como 2024-05-31 y hora como 10:30.",
                  "Servicios: uno por línea dentro de la celda (Alt+Intro), con el nombre del catálogo.",
                  "Recursos (cabina o equipo): igual, uno por línea o separados por comas.",
                  "Solo se importan citas de hace más de un mes; las recientes llegan solas de Koibox.",
                  "Vale también el Excel de Koibox: Agenda → Exportar."],
    },
    "ventas": {
        "columnas": ["Fecha venta", "Ticket", "Email", "Cliente", "Empleado", "Concepto", "Categoría", "Cantidad",
                     "Subtotal", "Impuesto", "Cuota", "Descuento", "Total", "Forma de pago", "Deuda"],
        "ayuda": ["Por cada ticket: una fila por servicio o producto (Empleado = quien lo hizo) y después una fila",
                  "con Concepto «Total Ticket» (Empleado = quien cobró, Forma de pago y Total del ticket).",
                  "Las devoluciones llevan ticket «R-…» e importes negativos. Un ticket ya importado no se repite.",
                  "Vale también el Excel de Koibox: Caja → Buscar venta → Exportar ventas."],
    },
}


def plantilla_xlsx(tipo: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    p = PLANTILLAS[tipo]
    libro = Workbook()
    hoja = libro.active
    hoja.title = "General" if tipo == "ventas" else tipo.capitalize()
    hoja.append(p["columnas"])
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="A2546F")
    for i, nombre in enumerate(p["columnas"], 1):
        hoja.column_dimensions[hoja.cell(1, i).column_letter].width = max(14, len(nombre) + 4)
    hoja.freeze_panes = "A2"
    ayuda = libro.create_sheet("Cómo rellenarla")
    ayuda.column_dimensions["A"].width = 110
    for linea in ["Rellena la primera hoja a partir de la fila 2, sin cambiar los títulos.", *p["ayuda"]]:
        ayuda.append([linea])
    b = io.BytesIO()
    libro.save(b)
    return b.getvalue()
