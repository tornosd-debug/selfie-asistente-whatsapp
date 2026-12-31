"""Punto de entrada del núcleo: base de datos, copia de Koibox y registro de mensajes.

Si algo del núcleo falla, el asistente de WhatsApp sigue funcionando: todos los
registros desde el asistente pasan por `registrar_whatsapp`, que nunca lanza errores.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from functools import lru_cache

import httpx
from sqlalchemy import select

from .cifrado import Cifrador, cifrador_desde_entorno
from .sync import normalizar_movil
from .comunicacion import (clientas_por_telefono, confirmar_clienta, conversacion, marcar_pasada,
                           registrar_mensaje)
from .modelos import Mensaje
from .db import crear_engine, fabrica_sesiones, migrar, url_desde_entorno
from .sync import LectorKoibox, Sincronizador

log = logging.getLogger("selfie.nucleo")


def canal_de_clave(clave: str) -> tuple[str, str]:
    """El asistente identifica a cada persona con una clave: un teléfono (WhatsApp) o «ig:<id>» (Instagram)."""
    if clave.startswith("ig:"):
        return "instagram", clave[3:]
    return "whatsapp", clave


def clave_de(canal: str, contacto: str) -> str:
    return f"ig:{contacto}" if canal == "instagram" else contacto


def _si(nombre: str, defecto: str = "no") -> bool:
    return os.environ.get(nombre, defecto).strip().lower() in ("si", "sí", "1", "true")


class Nucleo:
    def _unificar_servicios(self) -> None:
        """Al arrancar: los «servicios combinados» ya copiados pasan a servicios normales con fases."""
        from .unificar import reparar_ocultados_de_mas, retirar_pestanas_de_10_min, unificar_combinados, unir_firmes
        try:
            with self.sesiones() as s:
                reparar_ocultados_de_mas(s)
                unificar_combinados(s)
                retirar_pestanas_de_10_min(s)
                unir_firmes(s)
                s.commit()
                from .uva import reasignar_uva
                reasignar_uva(s)
                s.commit()
        except Exception:  # noqa: BLE001 - no debe impedir el arranque
            logging.getLogger("selfie.nucleo").exception("No se pudieron unificar los servicios combinados")

    def __init__(self, url: str, *, koibox_api_key: str = "", koibox_base_url: str = "https://api.koibox.cloud/api",
                 profesionales: dict[str, str] | None = None, http: httpx.Client | None = None,
                 pausa: float = 0.3, api_token: str = "", webhook_secreto: str = "", sync_activo: bool = False,
                 cifrador: Cifrador | None = None):
        self.engine = crear_engine(url)
        migrar(self.engine)
        self.sesiones = fabrica_sesiones(self.engine)
        self._unificar_servicios()
        self.api_token = api_token
        self.webhook_secreto = webhook_secreto
        self.sync_activo = sync_activo and bool(koibox_api_key)
        self.sync: Sincronizador | None = None
        if koibox_api_key:
            lector = LectorKoibox(koibox_api_key, koibox_base_url, http=http, pausa=pausa)
            self.sync = Sincronizador(lector, self.sesiones, profesionales, cifrador)
        self.cifrador = cifrador
        # Los pone el servidor del asistente (main.py) cuando WhatsApp está configurado
        self.enviar_whatsapp: Callable[..., str | None] | None = None  # (telefono, texto[, wamid al que responde])
        self.reaccionar_whatsapp: Callable[[str, str, str], None] | None = None  # (telefono, wamid, emoji)
        self.reabrir_whatsapp: Callable[[str, str], str | None] | None = None
        self.enviar_instagram: Callable[[str, str], str | None] | None = None
        self.instagram = None  # cliente de Instagram (comentarios y estadísticas), lo pone main.py
        self.pausar_asistente: Callable[[str], None] | None = None
        # (quién pausó: "equipo" | "asistente" | None, hasta: epoch | None)
        self.estado_asistente: Callable[[str], tuple[str | None, float | None]] | None = None
        self.reanudar_asistente: Callable[[str], None] | None = None
        # Borra la memoria del asistente sobre un número (OlivIA empieza de cero con esa clienta)
        self.olvidar_asistente: Callable[[str], None] | None = None
        # «Modo OlivIA» (agenda_propia.py): el asistente trabaja con los ids de OlivIA, no con los de Koibox
        self.modo_olivia = False
        # Lo pone main.py: repaso de fichas abiertas en una llamada para confirmarlas por WhatsApp
        self.ciclo_fichas_por_llamada: Callable[[], int] | None = None
        self.enviar_pago_whatsapp: Callable[..., str | None] | None = None  # (telefono, nombre, concepto, importe, token_pago): plantilla del enlace de pago
        self.ciclo_avisos_cita: Callable[[], int] | None = None

    @classmethod
    def desde_entorno(cls) -> "Nucleo":
        return cls(
            url_desde_entorno(),
            koibox_api_key=os.environ.get("KOIBOX_API_KEY", "").strip(),
            koibox_base_url=os.environ.get("KOIBOX_BASE_URL", "https://api.koibox.cloud/api"),
            profesionales=json.loads(os.environ.get("EMPLEADAS_JSON", "{}") or "{}"),
            api_token=os.environ.get("NUCLEO_API_TOKEN", "").strip(),
            webhook_secreto=os.environ.get("KOIBOX_WEBHOOK_SECRETO", "").strip(),
            sync_activo=_si("SYNC_KOIBOX"),
            cifrador=cifrador_desde_entorno(),
        )

    def registrar_whatsapp(self, *, telefono: str, sentido: str, autor: str, texto: str,
                           id_externo: str | None = None, nombre: str = "") -> None:
        """Guarda un mensaje de WhatsApp (o de Instagram, si el id empieza por «ig:») en la bandeja.
        Nunca rompe el flujo del asistente."""
        canal, contacto = canal_de_clave(telefono)
        try:
            with self.sesiones() as sesion:
                registrar_mensaje(sesion, canal=canal, contacto=contacto, sentido=sentido, autor=autor,
                                  texto=texto, id_externo=id_externo, nombre=nombre)
                sesion.commit()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo guardar el mensaje de %s en el núcleo", canal)

    _ORDEN_ESTADO = {"": 0, "enviado": 1, "entregado": 2, "leido": 3}

    def actualizar_estado_mensaje(self, id_externo: str, estado: str) -> None:
        """Estado de entrega que avisa WhatsApp (sent/delivered/read/failed). Nunca baja de estado
        (los avisos pueden llegar desordenados). Nunca rompe el flujo."""
        nuevo = {"sent": "enviado", "delivered": "entregado", "read": "leido", "failed": "fallido"}.get(estado)
        if not nuevo or not id_externo:
            return
        try:
            with self.sesiones() as sesion:
                m = sesion.scalar(select(Mensaje).where(Mensaje.id_externo == id_externo))
                if m is None or m.sentido != "saliente":
                    return
                if nuevo == "fallido":
                    if m.estado in ("", "enviado"):
                        m.estado = nuevo
                elif self._ORDEN_ESTADO.get(nuevo, 0) > self._ORDEN_ESTADO.get(m.estado, 0) or m.estado == "fallido":
                    m.estado = nuevo
                sesion.commit()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo guardar el estado del mensaje")

    def mensaje_guardado(self, id_externo: str) -> bool:
        """¿Está ya en la bandeja este mensaje? (Instagram devuelve como «eco» también los que manda OlivIA.)"""
        try:
            with self.sesiones() as sesion:
                return sesion.scalar(select(Mensaje.id).where(Mensaje.id_externo == id_externo)) is not None
        except Exception:  # noqa: BLE001
            log.exception("No se pudo comprobar el mensaje en el núcleo")
            return False

    def marcar_pasada(self, telefono: str) -> None:
        """OlivIA pasó el chat al equipo. Nunca rompe el flujo del asistente."""
        try:
            canal, contacto = canal_de_clave(telefono)
            with self.sesiones() as s:
                marcar_pasada(s, contacto, canal=canal)
                s.commit()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo marcar el chat como pasado al equipo")

    # En modo OlivIA el «koibox_id» que ve el asistente es el id de la propia ficha o servicio
    def _id_clienta(self, c) -> int | None:
        return c.id if self.modo_olivia else c.koibox_id

    def _id_servicio(self, sv) -> int | None:
        return sv.id if self.modo_olivia else sv.koibox_id

    def _clienta(self, s, ident: int):
        from sqlalchemy import select

        from .modelos import Clienta
        if self.modo_olivia:
            return s.get(Clienta, ident)
        return s.scalar(select(Clienta).where(Clienta.koibox_id == ident))

    def horas_sin_recurso(self, fecha: str, servicio_ids: list[int], horas: list[str], duracion_min: int) -> set[str]:
        """Horas que OlivIA no debe dar porque la cabina o el equipo del servicio ya está lleno."""
        if self.modo_olivia:  # la agenda propia ya comprueba cabinas y equipos al dar los huecos
            return set()
        from datetime import date as _date

        from .recursos import horas_sin_recurso
        with self.sesiones() as s:
            return horas_sin_recurso(s, _date.fromisoformat(fecha), servicio_ids, horas, duracion_min)

    def ultimos_servicios(self, cliente_koibox_id: int) -> dict | None:
        """Servicios de la última visita de esa clienta (todas sus citas de ese día, sin anuladas ni
        perdidas), para que OlivIA le ofrezca repetirlos. Ids de Koibox."""
        import re
        from datetime import date as _date

        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        from .modelos import Cita, Clienta
        no_cuenta = re.compile(r"anulad|perdid|eliminad", re.I)
        with self.sesiones() as s:
            clienta = self._clienta(s, cliente_koibox_id)
            if clienta is None:
                return None
            citas = s.scalars(select(Cita).options(selectinload(Cita.servicios), selectinload(Cita.estado))
                              .where(Cita.clienta_id == clienta.id, Cita.fecha < _date.today(),
                                     Cita.borrada_en_koibox.is_(False))
                              .order_by(Cita.fecha.desc(), Cita.hora_inicio).limit(30)).all()
            validas = [c for c in citas if not (c.estado and no_cuenta.search(c.estado.nombre or ""))
                       and any(self._id_servicio(sv) for sv in c.servicios)]
            if not validas:
                return None
            dia = validas[0].fecha
            servicios, vistos = [], set()
            for c in validas:
                if c.fecha != dia:
                    break
                for sv in c.servicios:
                    sid = self._id_servicio(sv)
                    if sid and sid not in vistos:
                        vistos.add(sid)
                        servicios.append({"id": sid, "nombre": sv.nombre})
            prof = next((c.profesional_id for c in validas if c.fecha == dia and c.profesional_id), None)
            nombre = None
            if prof:
                from .modelos import Profesional
                p = s.get(Profesional, prof)
                nombre = p.nombre if p is not None and p.activa else None
            res = {"fecha": dia.isoformat(), "servicios": servicios}
            if nombre:
                res["profesional"] = {"id": self._id_profesional(prof, s), "nombre": nombre}
            return res

    def _id_profesional(self, profesional_id: int, s) -> int | None:
        """Id con el que el asistente conoce a la profesional (el de Koibox, o el propio en modo OlivIA)."""
        if self.modo_olivia:
            return profesional_id
        from .modelos import Profesional
        p = s.get(Profesional, profesional_id)
        return p.koibox_id if p is not None else None

    def alta_clienta(self, datos_koibox: dict) -> bool:
        """Una clienta recién creada en Koibox (por OlivIA) entra ya en la copia y su chat de WhatsApp
        se une a la ficha, sin esperar a la próxima sincronización. Nunca rompe el flujo del asistente."""
        if self.modo_olivia:  # la ficha ya se creó en OlivIA y el chat se unió al crearla
            return bool(datos_koibox.get("id"))
        if self.sync is None or not datos_koibox.get("id"):
            return False
        try:
            with self.sesiones() as s:
                self.sync.guardar_clienta(s, datos_koibox, completa=True)
                s.commit()
            return True
        except Exception:  # noqa: BLE001
            log.exception("No se pudo guardar la clienta nueva en el núcleo")
            return False

    # --- Número compartido por varias fichas (lo usa OlivIA) ------------------
    def fichas_de_telefono(self, telefono: str) -> dict:
        """{"elegida": koibox_id | None, "fichas": [{"koibox_id", "nombre"}]} de ese WhatsApp.
        Solo fichas que existen en Koibox: el asistente reserva allí."""
        canal, contacto = canal_de_clave(telefono)  # «ig:<id>» es Instagram: nunca crear un chat de WhatsApp con ese id
        with self.sesiones() as s:
            conv = conversacion(s, canal, contacto)
            clientas = ([c for c in clientas_por_telefono(s, telefono) if self._id_clienta(c)]
                        if canal == "whatsapp" else [])
            # La ficha que el equipo unió a mano en el Chat cuenta aunque su móvil sea otro
            if conv.clienta and self._id_clienta(conv.clienta) and conv.clienta not in clientas:
                clientas.insert(0, conv.clienta)
            fichas = [{"koibox_id": self._id_clienta(c), "nombre": " ".join(x for x in (c.nombre, c.apellido1) if x),
                       "nombre_pila": (c.nombre or "").strip(),
                       "nombre_completo": " ".join(x.strip() for x in (c.nombre, c.apellido1, c.apellido2)
                                                   if x and x.strip())}
                      for c in clientas]
            elegida = self._id_clienta(conv.clienta) if conv.clienta_confirmada and conv.clienta else None
            s.commit()
        return {"elegida": elegida, "fichas": fichas}

    def datos_que_faltan(self, koibox_id: int) -> dict | None:
        """Qué le falta a una ficha: {"nacimiento", "apellido2", "ficha_igual"} (bools) o None si no existe.
        `ficha_igual`: hay otra ficha activa con el mismo nombre y primer apellido (no se devuelve nada de ella)."""
        from sqlalchemy import func, select

        from .modelos import Clienta
        with self.sesiones() as s:
            c = self._clienta(s, koibox_id)
            if c is None:
                return None
            igual = False
            if (c.nombre or "").strip() and (c.apellido1 or "").strip():
                igual = s.scalar(select(Clienta.id).where(
                    Clienta.id != c.id, Clienta.activa.is_(True), Clienta.baja_manual.is_(False),
                    func.lower(func.trim(Clienta.nombre)) == c.nombre.strip().lower(),
                    func.lower(func.trim(Clienta.apellido1)) == c.apellido1.strip().lower()).limit(1)) is not None
            return {"nacimiento": c.fecha_nacimiento is None, "apellido2": not (c.apellido2 or "").strip(),
                    "ficha_igual": igual}

    def completar_ficha(self, koibox_id: int, *, apellido2: str = "", fecha_nacimiento=None) -> bool:
        """Guarda en la copia local lo que la clienta ha dicho (solo rellena huecos, nunca pisa)."""
        from sqlalchemy import select

        from .modelos import Clienta
        with self.sesiones() as s:
            c = self._clienta(s, koibox_id)
            if c is None:
                return False
            if apellido2 and not (c.apellido2 or "").strip():
                c.apellido2 = apellido2[:120]
            if fecha_nacimiento and c.fecha_nacimiento is None:
                c.fecha_nacimiento = fecha_nacimiento
            s.commit()
        return True

    def corregir_ficha(self, koibox_id: int, cambios: dict) -> bool:
        """La clienta corrige sus propios datos (confirmación de ficha creada por teléfono): aquí SÍ se pisa."""
        from datetime import date

        with self.sesiones() as s:
            c = self._clienta(s, koibox_id)
            if c is None:
                return False
            for campo in ("nombre", "apellido1", "apellido2", "email"):
                if cambios.get(campo):
                    setattr(c, campo, str(cambios[campo]).strip()[:200])
            if cambios.get("fecha_nacimiento"):
                c.fecha_nacimiento = date.fromisoformat(str(cambios["fecha_nacimiento"])[:10])
            s.commit()
        return True

    def vincular_instagram_por_movil(self, clave: str, movil: str) -> bool:
        """Una persona de Instagram dice cuál es su móvil: si ese número está en UNA sola ficha, el chat queda
        unido a ella (sin marcarla como confirmada: el móvil no está verificado). Siempre deja un aviso en el
        chat para el equipo. Devuelve True si quedó unido."""
        canal, contacto = canal_de_clave(clave)
        numero = normalizar_movil(movil)
        if canal != "instagram" or len(numero) < 9:
            return False
        with self.sesiones() as s:
            conv = conversacion(s, canal, contacto)
            if conv.clienta_confirmada:
                return conv.clienta_id is not None  # el equipo ya la unió a mano: no se toca
            fichas = clientas_por_telefono(s, numero, maximo=2)
            if len(fichas) == 1:
                conv.clienta_id = fichas[0].id
                aviso = (f"Dice que su móvil es +{numero} y OlivIA la ha unido a la ficha {fichas[0].etiqueta}. "
                         "El móvil no está verificado: confírmalo antes de dar datos de la ficha.")
            elif fichas:
                aviso = f"Dice que su móvil es +{numero}, que está en varias fichas: elige la suya con el buscador de la derecha."
            else:
                aviso = f"Dice que su móvil es +{numero}, que no está en ninguna ficha (¿clienta nueva?)."
            registrar_mensaje(s, canal=canal, contacto=contacto, sentido="saliente", autor="sistema", texto=aviso)
            s.commit()
            return len(fichas) == 1

    def elegir_ficha(self, telefono: str, koibox_id: int) -> bool:
        """La clienta ha dicho quién es: la conversación queda unida a esa ficha."""
        canal, contacto = canal_de_clave(telefono)
        with self.sesiones() as s:
            conv = conversacion(s, canal, contacto)
            ficha = next((c for c in clientas_por_telefono(s, telefono) if self._id_clienta(c) == koibox_id), None) \
                if canal == "whatsapp" else None
            if ficha is None:
                return False
            confirmar_clienta(s, conv, ficha)
            s.commit()
        return True


@lru_cache
def nucleo_global() -> Nucleo | None:
    """El núcleo del servidor, o None si está apagado (NUCLEO=no) o no pudo arrancar."""
    if not _si("NUCLEO", "si"):
        return None
    try:
        return Nucleo.desde_entorno()
    except Exception:  # noqa: BLE001
        log.exception("El núcleo no pudo arrancar; el asistente sigue sin él")
        return None
