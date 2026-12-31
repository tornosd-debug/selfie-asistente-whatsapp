"""API del núcleo (/api/v1). La usarán la app del equipo y, más adelante, la web.

Todo pide la cabecera `Authorization: Bearer <...>`: el pase de una usuaria del equipo
(ver equipo.py) o NUCLEO_API_TOKEN, que cuenta como administración. Los avisos de Koibox
llevan su propia clave secreta en la dirección. Es solo lectura,
salvo marcar conversaciones y tareas, que viven solo en el núcleo.
"""

from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .acceso import leer_pase
from .comunicacion import PRIORIDAD_CANAL, hermanas, pide_atencion, principal
from .modelos import (Cita, Clienta, Conversacion, Llamada, Mensaje, Profesional, Servicio, ServicioCombinado,
                      Sincronizacion, Tarea, Usuaria, Venta, ahora)
from .nucleo import Nucleo, clave_de, nucleo_global
from .permisos import AREAS, puede, ruta_permitida
from .sync import normalizar_movil

log = logging.getLogger("selfie.nucleo.api")
router = APIRouter(prefix="/api/v1", tags=["núcleo"])


def nucleo_actual() -> Nucleo:
    n = nucleo_global()
    if n is None:
        raise HTTPException(503, "El núcleo está apagado o no arrancó")
    return n


@dataclass
class Quien:
    usuaria_id: int | None  # None = NUCLEO_API_TOKEN (administración)
    nombre: str
    rol: str
    ve_salud: bool = False
    por_clave: bool = False  # entró con una clave API de acceso total


def quien(request: Request, authorization: str | None = Header(default=None), n: Nucleo = Depends(nucleo_actual)) -> Quien:
    if not n.api_token:
        raise HTTPException(503, "Falta NUCLEO_API_TOKEN en el servidor")
    dado = (authorization or "").removeprefix("Bearer ").strip()
    if hmac.compare_digest(dado.encode(), n.api_token.encode()):
        return Quien(None, "Administración", "admin", True)
    if dado.startswith("olt_"):
        from .claves_api import validar_total
        if validar_total(n, dado, request):
            return Quien(None, "Claude (API)", "admin", True, True)
        raise HTTPException(401, "Clave no válida o revocada")
    pase = leer_pase(n.api_token, dado) if dado else None
    if pase:
        with n.sesiones() as s:
            u = s.get(Usuaria, pase.usuaria_id)
            if u and u.activa:
                cambio = u.clave_cambiada_en
                if pase.emitido_ms > int(cambio.replace(tzinfo=cambio.tzinfo or ahora().tzinfo).timestamp() * 1000):
                    if not ruta_permitida(u.rol, request.url.path):
                        raise HTTPException(403, "Tu perfil no tiene acceso a esto")
                    return Quien(u.id, u.nombre, u.rol, u.ve_datos_salud)
    raise HTTPException(401, "Token no válido")


def solo_admin(q: Quien = Depends(quien)) -> Quien:
    if q.rol != "admin":
        raise HTTPException(403, "Solo administración")
    return q


def permiso(area: str):
    """Dependencia: deja pasar solo a los perfiles con esa área (la tabla está en permisos.py)."""
    if area not in AREAS:
        raise ValueError(f"Área desconocida: {area}")

    def _comprobar(q: Quien = Depends(quien)) -> Quien:
        if not puede(q.rol, area):
            raise HTTPException(403, "Tu perfil no tiene acceso a esto")
        return q
    _comprobar.__name__ = f"permiso_{area}"
    return _comprobar


def autorizado(_: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual)) -> Nucleo:
    return n


def sesion(n: Nucleo = Depends(autorizado)):
    with n.sesiones() as s:
        yield s


# --- Representación ------------------------------------------------------

def _hhmm(t) -> str | None:
    return t.strftime("%H:%M") if t else None


def _cita(c: Cita) -> dict:
    return {
        "id": c.id, "koibox_id": c.koibox_id, "fecha": c.fecha.isoformat(), "hora_inicio": _hhmm(c.hora_inicio),
        "hora_fin": _hhmm(c.hora_fin), "profesional": c.profesional.nombre if c.profesional else None,
        "profesional_id": c.profesional_id, "clienta_id": c.clienta_id,
        "clienta": c.clienta.nombre_completo if c.clienta else None,
        "clienta_movil": c.clienta.movil if c.clienta else "",
        "clienta_codigo": (c.clienta.codigo or "").strip() if c.clienta else "",
        "clienta_nueva": bool(c.clienta and c.clienta.es_nueva),
        "observaciones": c.observaciones or "", "notas": c.notas or "", "origen": c.origen or "",
        "estado": c.estado.nombre if c.estado else None, "titulo": c.titulo,
        "servicios": [s.nombre for s in c.servicios], "recursos": [r.nombre for r in c.recursos],
        # Color de la familia del primer servicio que la tenga (como la agenda de Koibox)
        "color": next((s.categoria.color for s in c.servicios if s.categoria and s.categoria.color), ""),
        "categoria_ids": sorted({s.categoria_id for s in c.servicios if s.categoria_id}),
        "recurso_ids": [r.id for r in c.recursos], "precio": float(c.precio) if c.precio is not None else None,
        "borrada_en_koibox": c.borrada_en_koibox, "bloqueo": bool(c.bloqueo), "serie": c.serie,
        "profesional_pedida": bool(c.profesional_pedida),
        "esperas": [[f"{a // 60:02d}:{a % 60:02d}", f"{b // 60:02d}:{b % 60:02d}"] for a, b in (c.esperas or [])],
    }


def _clienta(c: Clienta) -> dict:
    return {
        "id": c.id, "koibox_id": c.koibox_id, "nombre": c.nombre_completo, "codigo": (c.codigo or "").strip(), "etiqueta": c.etiqueta, "movil": c.movil, "email": c.email,
        "fecha_nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else None, "notas": c.notas,
        "acepta_sms": c.acepta_sms, "acepta_email": c.acepta_email, "activa": bool(c.activa) and not c.baja_manual,
        "baja_manual": bool(c.baja_manual),
        "total_citas_realizadas": c.total_citas_realizadas, "importe_ventas": float(c.importe_ventas or 0),
        "fecha_ultima_cita": c.fecha_ultima_cita or None, "ficha_completa": c.ficha_leida_en is not None,
        "nueva": c.es_nueva, "alta": c.alta.isoformat() if c.alta else None,
    }


def _mensaje(m: Mensaje, citado: Mensaje | None = None) -> dict:
    return {"id": m.id, "sentido": m.sentido, "autor": m.autor, "usuaria": m.usuaria, "texto": m.texto,
            "creado": m.creado.isoformat(), "estado": m.estado or "",
            "reaccion": m.reaccion or "", "destacado": bool(m.destacado), "editado": bool(m.editado),
            "con_wamid": bool(m.id_externo and m.id_externo.startswith("wamid.")),
            "citado": ({"id": citado.id, "texto": citado.texto[:300], "sentido": citado.sentido, "autor": citado.autor,
                        "usuaria": citado.usuaria} if citado is not None else None)}


def _tarea(t: Tarea) -> dict:
    return {"id": t.id, "tipo": t.tipo, "titulo": t.titulo, "clienta_id": t.clienta_id,
            "conversacion_id": t.conversacion_id, "responsable": t.responsable, "creada": t.creada.isoformat(),
            "hecha": t.hecha_en is not None}


# --- Estado y catálogo ---------------------------------------------------

@router.get("/estado")
def estado(s: Session = Depends(sesion), n: Nucleo = Depends(autorizado)) -> dict:
    cuentas = {nombre: s.scalar(select(func.count()).select_from(modelo)) for nombre, modelo in (
        ("profesionales", Profesional), ("servicios", Servicio), ("combinados", ServicioCombinado),
        ("clientas", Clienta), ("citas", Cita), ("conversaciones", Conversacion), ("mensajes", Mensaje))}
    ultimas = s.scalars(select(Sincronizacion).order_by(Sincronizacion.id.desc()).limit(10))
    return {
        "base_de_datos": n.engine.dialect.name, "copia_koibox_activa": n.sync_activo, "cuentas": cuentas,
        "ultimas_copias": [{"tipo": r.tipo, "inicio": r.inicio.isoformat(), "ok": r.ok, "elementos": r.elementos,
                            "peticiones": r.peticiones, "error": r.error or None} for r in ultimas],
    }


@router.get("/profesionales")
def profesionales(s: Session = Depends(sesion)) -> list[dict]:
    return [{"id": p.id, "koibox_id": p.koibox_id, "nombre": p.nombre, "color": p.color, "activa": p.activa,
             "foto": p.foto or ""}
            for p in s.scalars(select(Profesional).order_by(Profesional.orden.is_(None), Profesional.orden,
                                                           Profesional.nombre))]


@router.get("/servicios")
def servicios(online: bool | None = None, s: Session = Depends(sesion)) -> list[dict]:
    q = select(Servicio).options(selectinload(Servicio.categoria), selectinload(Servicio.profesionales),
                                 selectinload(Servicio.recursos)) \
        .where(Servicio.activo.is_(True)).order_by(Servicio.nombre)
    if online is not None:
        q = q.where(Servicio.online.is_(online))
    return [{"id": x.id, "koibox_id": x.koibox_id, "nombre": x.nombre, "precio": float(x.precio),
             "duracion_min": x.duracion_min, "categoria": x.categoria.nombre if x.categoria else None,
             "online": x.online, "profesionales": [p.nombre for p in x.profesionales],
             "recursos": [r.nombre for r in x.recursos],
             "contraindicaciones": x.contraindicaciones or []} for x in s.scalars(q)]


# --- Agenda y fichas -----------------------------------------------------

def _consulta_citas():
    return select(Cita).options(selectinload(Cita.profesional), selectinload(Cita.clienta),
                                selectinload(Cita.estado), selectinload(Cita.servicios).selectinload(Servicio.categoria),
                                selectinload(Cita.recursos))


@router.get("/citas")
def citas(desde: date, hasta: date | None = None, profesional_id: int | None = None,
          s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> list[dict]:
    hasta = hasta or desde
    if (hasta - desde).days > 62:
        raise HTTPException(400, "Como mucho dos meses por consulta")
    q = _consulta_citas().where(Cita.fecha >= desde, Cita.fecha <= hasta, Cita.borrada_en_koibox.is_(False)) \
        .order_by(Cita.fecha, Cita.hora_inicio)
    if profesional_id:
        q = q.where(Cita.profesional_id == profesional_id)
    filas = list(s.scalars(q))
    return _con_avisos(s, n, filas)


def _con_avisos(s: Session, n: Nucleo, filas: list[Cita]) -> list[dict]:
    """Cada cita con sus avisos: consentimientos sin firmar, contraindicaciones y cabinas o equipos
    con más citas a la vez de las que admiten."""
    from .consentimientos import avisos_para_citas
    from .recursos import recursos_pasados
    avisos = avisos_para_citas(s, n.cifrador, filas)
    for cid, nombres in recursos_pasados(s, {c.fecha for c in filas}).items():
        avisos.setdefault(cid, {"consentimientos_pendientes": [], "contraindicaciones": []})["recursos_ocupados"] = nombres
    return [{**_cita(c), "avisos": avisos.get(c.id)} for c in filas]


@router.get("/clientas")
def buscar_clientas(q: str = Query(min_length=2), no_activas: bool = False, s: Session = Depends(sesion)) -> list[dict]:
    """Las no activas no salen, salvo que se pida expresamente (no_activas=true)."""
    from .activas import solo_activas, solo_no_activas
    patron = f"%{q.strip()}%"
    condiciones = [Clienta.nombre.ilike(patron), Clienta.apellido1.ilike(patron), Clienta.apellido2.ilike(patron),
                   Clienta.email.ilike(patron)]
    numero = normalizar_movil(q)
    if len(numero) >= 6:
        condiciones.append(Clienta.movil_normalizado.contains(numero))
    consulta = select(Clienta).where(Clienta.unida_a_id.is_(None), or_(*condiciones))
    consulta = solo_no_activas(consulta) if no_activas else solo_activas(consulta)
    return [_clienta(c) for c in s.scalars(consulta.order_by(Clienta.nombre).limit(50))]


@router.get("/clientas/anonima")
def clienta_anonima(s: Session = Depends(sesion)) -> dict:
    """La ficha «Anónimo» para citas y ventas de quien no quiere crear ficha (la crea la primera vez)."""
    from .activas import obtener_anonima
    c = obtener_anonima(s)
    return {"id": c.id, "nombre_completo": c.nombre_completo, "nombre": c.nombre_completo}


@router.get("/clientas/{clienta_id}")
def ficha(clienta_id: int, s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    """La ficha que se ve al lado de la conversación: datos, citas, mensajes, llamadas y tareas."""
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    hoy = date.today()
    base = _consulta_citas().where(Cita.clienta_id == c.id, Cita.borrada_en_koibox.is_(False))
    proximas = s.scalars(base.where(Cita.fecha >= hoy).order_by(Cita.fecha, Cita.hora_inicio).limit(10))
    pasadas = s.scalars(base.where(Cita.fecha < hoy).order_by(Cita.fecha.desc(), Cita.hora_inicio.desc()).limit(10))
    convs = s.scalars(select(Conversacion).where(Conversacion.clienta_id == c.id)
                      .order_by(Conversacion.ultimo_mensaje_en.desc()))
    llamadas = s.scalars(select(Llamada).where(Llamada.clienta_id == c.id).order_by(Llamada.inicio.desc()).limit(10))
    tareas = s.scalars(select(Tarea).where(Tarea.clienta_id == c.id, Tarea.hecha_en.is_(None)))
    ventas = s.scalars(select(Venta).where(Venta.clienta_id == c.id).options(selectinload(Venta.lineas))
                       .order_by(Venta.fecha.desc()).limit(10))
    return {
        "clienta": _clienta(c), "proximas_citas": _con_avisos(s, n, list(proximas)),
        "ultimas_citas": [_cita(x) for x in pasadas],
        "conversaciones": [{"id": v.id, "canal": v.canal, "ultimo_mensaje_en": v.ultimo_mensaje_en.isoformat(),
                            "no_leidos": v.no_leidos} for v in convs],
        "llamadas": [{"inicio": l.inicio.isoformat(), "sentido": l.sentido, "estado": l.estado,
                      "duracion_seg": l.duracion_seg} for l in llamadas],
        "tareas_pendientes": [_tarea(t) for t in tareas],
        "ventas": [{"fecha": v.fecha.isoformat(), "ticket": v.ticket, "total": float(v.total),
                    "conceptos": [l.concepto for l in v.lineas]} for v in ventas],
    }


# --- Bandeja ------------------------------------------------------------

def pausa_de_olivia(n: Nucleo, v: Conversacion) -> str | None:
    """None si OlivIA contesta este chat; "equipo" o "asistente" si está en pausa; "?" si no se sabe
    (otro canal o sin asistente)."""
    leer = getattr(n, "estado_asistente", None)
    if v.canal not in ("whatsapp", "instagram") or leer is None:
        return "?"
    try:
        por, _ = leer(clave_de(v.canal, v.contacto))
    except Exception:  # noqa: BLE001
        log.exception("No se pudo leer el estado de OlivIA")
        return "?"
    return por


def olivia_atiende(n: Nucleo, v: Conversacion) -> bool:
    """True si OlivIA está contestando este chat (WhatsApp y sin pausa). Si no se puede saber, False."""
    return pausa_de_olivia(n, v) is None


@router.get("/bandeja", dependencies=[Depends(permiso("bandeja"))])
def bandeja(estado: str = "abierta", canal: str | None = None, s: Session = Depends(sesion),
            n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Conversaciones de todos los canales, la más reciente primero, y las tareas pendientes."""
    q = select(Conversacion).options(selectinload(Conversacion.clienta)) \
        .order_by(Conversacion.ultimo_mensaje_en.desc()).limit(100)
    if estado != "todas":
        q = q.where(Conversacion.estado == estado)
    if canal == "llamadas":  # conversaciones de números que han llamado (o a los que se ha llamado)
        q = q.where(Conversacion.canal.in_(("telefono", "whatsapp")),
                    Conversacion.contacto.in_(select(Llamada.telefono)))
    elif canal:
        q = q.where(Conversacion.canal == canal)
    salida = []
    vistas: set[int] = set()
    for v in list(s.scalars(q)):
        if v.id in vistas:
            continue
        grupo = hermanas(s, v)
        vistas.update(g.id for g in grupo)
        v = principal(grupo)
        ultimo = None
        for g in grupo:
            m = s.scalar(select(Mensaje).where(Mensaje.conversacion_id == g.id, Mensaje.borrado.is_(False))
                          .order_by(Mensaje.id.desc()).limit(1))
            if m is not None and (ultimo is None or m.creado > ultimo.creado):
                ultimo = m
        pausa = pausa_de_olivia(n, v)
        atiende = pausa is None
        # Rojo: OlivIA la pasó a recepción, se ha apartado y nadie del equipo ha contestado todavía
        pasadas = [g for g in grupo if g.pasada_al_equipo_en is not None and pausa_de_olivia(n, g) in ("asistente", "?")]
        no_leidos = sum(0 if pausa_de_olivia(n, g) is None else g.no_leidos for g in grupo)
        salida.append({
            "id": v.id, "canal": v.canal, "contacto": v.contacto,
            "hermanas": [{"id": g.id, "canal": g.canal, "contacto": g.contacto}
                         for g in sorted(grupo, key=lambda g: (PRIORIDAD_CANAL.get(g.canal, 9), g.id))],
            "nombre": v.clienta.etiqueta if v.clienta else (v.nombre_contacto or next((g.nombre_contacto for g in grupo if g.nombre_contacto), "")),
            "clienta_id": v.clienta_id, "clienta_confirmada": v.clienta_confirmada,
            "estado": "abierta" if any(g.estado == "abierta" for g in grupo) else "cerrada",
            "olivia_atiende": atiende,
            "pasada_al_equipo": bool(pasadas), "parpadea": any(pide_atencion(g) for g in pasadas),
            "asignada_a": v.asignada_a, "no_leidos": no_leidos,
            "ultimo_mensaje_en": max(g.ultimo_mensaje_en for g in grupo).isoformat(),
            "ultimo_mensaje": _mensaje(ultimo) if ultimo else None,
        })
    salida.sort(key=lambda x: x["ultimo_mensaje_en"], reverse=True)
    tareas = s.scalars(select(Tarea).where(Tarea.hecha_en.is_(None)).order_by(Tarea.creada))
    return {"conversaciones": salida, "tareas": [_tarea(t) for t in tareas]}


def _citados(s: Session, filas: list[Mensaje]) -> dict[int, Mensaje]:
    """Los mensajes a los que responden otros (la cita que se ve encima de la burbuja)."""
    ids = {m.citado_id for m in filas if m.citado_id}
    if not ids:
        return {}
    return {c.id: c for c in s.scalars(select(Mensaje).where(Mensaje.id.in_(ids)))}


@router.get("/conversaciones/{conversacion_id}/mensajes", dependencies=[Depends(permiso("bandeja"))])
def mensajes(conversacion_id: int, junto: bool = False, s: Session = Depends(sesion)) -> list[dict]:
    """Mensajes del chat. Con `junto`, los de todos los canales de la misma persona mezclados por hora."""
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    if not junto:
        filas = list(s.scalars(select(Mensaje).where(Mensaje.conversacion_id == conversacion_id,
                                                     Mensaje.borrado.is_(False)).order_by(Mensaje.id)))
        citados = _citados(s, filas)
        return [_mensaje(m, citados.get(m.citado_id)) for m in filas]
    canales = {g.id: g.canal for g in hermanas(s, v)}
    filas = list(s.scalars(select(Mensaje).where(Mensaje.conversacion_id.in_(canales), Mensaje.borrado.is_(False))
                           .order_by(Mensaje.creado, Mensaje.id)))
    citados = _citados(s, filas)
    salida, vistos = [], set()
    for m in filas:
        # El resumen de una llamada se guarda en el chat del teléfono y en el de WhatsApp: se enseña una vez
        clave = (m.texto, m.sentido, m.creado.replace(microsecond=0)) if m.texto.startswith("📞") else None
        if clave in vistos:
            continue
        if clave:
            vistos.add(clave)
        salida.append({**_mensaje(m, citados.get(m.citado_id)), "canal": canales[m.conversacion_id],
                       "conversacion_id": m.conversacion_id})
    return salida


@router.post("/conversaciones/{conversacion_id}/leida", dependencies=[Depends(permiso("bandeja"))])
def marcar_leida(conversacion_id: int, cerrar: bool = False, s: Session = Depends(sesion)) -> dict:
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    for g in hermanas(s, v):
        g.no_leidos = 0
        if g.pasada_al_equipo_en is not None:
            # La ha visto una compañera: deja de parpadear; si en 30 min nadie contesta, vuelve
            g.pasada_vista_en = ahora()
        if cerrar:
            g.estado = "cerrada"
            g.pasada_al_equipo_en = g.pasada_vista_en = None
    s.commit()
    return {"ok": True}


@router.post("/tareas/{tarea_id}/hecha", dependencies=[Depends(permiso("bandeja"))])
def tarea_hecha(tarea_id: int, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    t = s.get(Tarea, tarea_id)
    if t is None:
        raise HTTPException(404, "No existe")
    if t.hecha_en is None:
        t.hecha_en = ahora()
        t.responsable = q.nombre
        if t.conversacion_id:  # queda escrito en el chat quién la atendió
            s.add(Mensaje(conversacion_id=t.conversacion_id, sentido="saliente", autor="sistema", usuaria=q.nombre,
                          texto=f"✔ {t.titulo}: lo ha atendido {q.nombre}", creado=t.hecha_en))
    s.commit()
    return {"ok": True}


# --- Copia desde Koibox --------------------------------------------------

@router.post("/sync/{que}")
def sincronizar_ya(que: str, tareas: BackgroundTasks, n: Nucleo = Depends(autorizado),
                   _: Quien = Depends(solo_admin)) -> dict:
    """Lanza una copia a mano (solo lecturas en Koibox): catalogo, citas o todo."""
    if n.sync is None:
        raise HTTPException(503, "Falta KOIBOX_API_KEY")
    hoy = date.today()
    trabajos = {
        "catalogo": lambda: (n.sync.profesionales(), n.sync.catalogo()),
        "citas": lambda: n.sync.citas(hoy, hoy + timedelta(days=14)),
        "caja": lambda: n.sync.ventas_y_caja(hoy - timedelta(days=31), hoy),
        "horarios": lambda: n.sync.horarios(),
        "todo": n.sync.repaso_largo,
    }
    if que not in trabajos:
        raise HTTPException(400, "Usa catalogo, citas, caja, horarios o todo")
    tareas.add_task(trabajos[que])
    return {"ok": True, "lanzado": que}


RECURSOS_AVISO = {"cita": "cita", "cliente": "clienta", "servicio": "servicio"}


@router.post("/koibox/aviso/{secreto}/{recurso}")
async def aviso_koibox(secreto: str, recurso: str, request: Request, tareas: BackgroundTasks,
                       n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Webhook de Koibox. Una dirección por recurso (cita, cliente, servicio). Koibox no firma
    los avisos: solo se usa el id del cuerpo y se vuelve a leer de Koibox."""
    if not n.webhook_secreto or not hmac.compare_digest(secreto.encode(), n.webhook_secreto.encode()):
        raise HTTPException(404)
    if recurso not in RECURSOS_AVISO:
        raise HTTPException(404)
    try:
        koibox_id = int((await request.json()).get("id"))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Sin id") from None
    if n.sync is not None:
        tareas.add_task(_releer, n, RECURSOS_AVISO[recurso], koibox_id)
    return {"ok": True}


def _releer(n: Nucleo, recurso: str, koibox_id: int) -> None:
    try:
        n.sync.una(recurso, koibox_id)
    except Exception:  # noqa: BLE001 - el repaso periódico lo recogerá
        log.exception("No se pudo releer %s %s de Koibox", recurso, koibox_id)
