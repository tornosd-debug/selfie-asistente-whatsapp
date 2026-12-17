"""Tablas del núcleo.

Las filas que vienen de Koibox guardan su id en `koibox_id`, para actualizarlas
sin duplicarlas. Cuando Koibox se dé de baja ese campo deja de usarse y nada
más cambia. De las clientas NO se copian el DNI ni la información clínica.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String,
                        Table, Text, Time, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Profesional(Base):
    __tablename__ = "profesionales"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(20), default="")
    activa: Mapped[bool] = mapped_column(Boolean, default=True)


class Categoria(Base):
    __tablename__ = "categorias"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(160))
    activa: Mapped[bool] = mapped_column(Boolean, default=True)


servicio_profesionales = Table(
    "servicio_profesionales", Base.metadata,
    Column("servicio_id", ForeignKey("servicios.id", ondelete="CASCADE"), primary_key=True),
    Column("profesional_id", ForeignKey("profesionales.id", ondelete="CASCADE"), primary_key=True),
)


class Servicio(Base):
    __tablename__ = "servicios"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    detalle: Mapped[str] = mapped_column(Text, default="")
    precio: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    duracion_min: Mapped[int] = mapped_column(Integer, default=0)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    descuento_online: Mapped[int] = mapped_column(Integer, default=0)

    categoria: Mapped[Categoria | None] = relationship()
    profesionales: Mapped[list[Profesional]] = relationship(secondary=servicio_profesionales)


class ServicioCombinado(Base):
    __tablename__ = "servicios_combinados"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    online: Mapped[bool] = mapped_column(Boolean, default=False)

    pasos: Mapped[list["PasoCombinado"]] = relationship(
        cascade="all, delete-orphan", order_by="PasoCombinado.orden")


class PasoCombinado(Base):
    """Un servicio del pack, o una espera entre servicios (tipo "espera")."""
    __tablename__ = "pasos_combinado"
    id: Mapped[int] = mapped_column(primary_key=True)
    combinado_id: Mapped[int] = mapped_column(ForeignKey("servicios_combinados.id", ondelete="CASCADE"))
    orden: Mapped[int] = mapped_column(Integer, default=0)
    tipo: Mapped[str] = mapped_column(String(10))  # "servicio" | "espera"
    servicio_id: Mapped[int | None] = mapped_column(ForeignKey("servicios.id"))
    duracion_min: Mapped[int | None] = mapped_column(Integer)


class Recurso(Base):
    """Cabinas y máquinas."""
    __tablename__ = "recursos"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(160))
    capacidad: Mapped[int] = mapped_column(Integer, default=1)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class Horario(Base):
    """Turnos de una profesional en una semana. `tramos` = {"lunes": [["09:00", "14:00"]], ...}."""
    __tablename__ = "horarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    anio: Mapped[str] = mapped_column(String(4), default="")
    semana: Mapped[str] = mapped_column(String(2), default="")
    tramos: Mapped[dict] = mapped_column(JSON, default=dict)


class Bloqueo(Base):
    __tablename__ = "bloqueos"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    fecha: Mapped[date] = mapped_column(Date, index=True)
    hora_inicio: Mapped[time | None] = mapped_column(Time)
    hora_fin: Mapped[time | None] = mapped_column(Time)
    titulo: Mapped[str] = mapped_column(String(200), default="")


class Clienta(Base):
    __tablename__ = "clientas"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(120), default="")
    apellido1: Mapped[str] = mapped_column(String(120), default="")
    apellido2: Mapped[str] = mapped_column(String(120), default="")
    movil: Mapped[str] = mapped_column(String(30), default="")
    # Solo dígitos y con prefijo de país (34600111222): así se cruza con WhatsApp y las llamadas
    movil_normalizado: Mapped[str] = mapped_column(String(20), default="", index=True)
    fijo: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    fecha_nacimiento: Mapped[date | None] = mapped_column(Date)
    notas: Mapped[str] = mapped_column(Text, default="")
    acepta_sms: Mapped[bool] = mapped_column(Boolean, default=False)
    acepta_email: Mapped[bool] = mapped_column(Boolean, default=False)
    acepta_rgpd: Mapped[bool] = mapped_column(Boolean, default=False)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    total_citas_realizadas: Mapped[int] = mapped_column(Integer, default=0)
    importe_ventas: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    fecha_ultima_cita: Mapped[str] = mapped_column(String(40), default="")
    fecha_alta: Mapped[str] = mapped_column(String(40), default="")
    # Cuándo se leyó la ficha completa de Koibox (None = solo los datos que trae una cita)
    ficha_leida_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Datos privados, cifrados (ver cifrado.py): nunca van a la IA ni a la API general
    informacion_clinica_cifrada: Mapped[str | None] = mapped_column(Text)
    dni_cifrado: Mapped[str | None] = mapped_column(Text)
    privados_leidos_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)

    @property
    def nombre_completo(self) -> str:
        return " ".join(p for p in (self.nombre, self.apellido1, self.apellido2) if p).strip()


class EstadoCita(Base):
    __tablename__ = "estados_cita"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(80))


cita_servicios = Table(
    "cita_servicios", Base.metadata,
    Column("cita_id", ForeignKey("citas.id", ondelete="CASCADE"), primary_key=True),
    Column("servicio_id", ForeignKey("servicios.id", ondelete="CASCADE"), primary_key=True),
)


class Cita(Base):
    __tablename__ = "citas"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    fecha: Mapped[date] = mapped_column(Date, index=True)
    hora_inicio: Mapped[time | None] = mapped_column(Time)
    hora_fin: Mapped[time | None] = mapped_column(Time)
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"), index=True)
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    estado_id: Mapped[int | None] = mapped_column(ForeignKey("estados_cita.id"))
    titulo: Mapped[str] = mapped_column(String(300), default="")
    notas: Mapped[str] = mapped_column(Text, default="")
    observaciones: Mapped[str] = mapped_column(Text, default="")
    precio: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    origen: Mapped[str] = mapped_column(String(60), default="")
    # Citas partidas de un servicio combinado: apuntan a la primera
    padre_koibox_id: Mapped[int | None] = mapped_column(Integer)
    actualizada_koibox: Mapped[str] = mapped_column(String(40), default="")
    # True si dejó de aparecer en Koibox (borrada allí)
    borrada_en_koibox: Mapped[bool] = mapped_column(Boolean, default=False)

    profesional: Mapped[Profesional | None] = relationship()
    clienta: Mapped[Clienta | None] = relationship()
    estado: Mapped[EstadoCita | None] = relationship()
    servicios: Mapped[list[Servicio]] = relationship(secondary=cita_servicios)


# --- Comunicación: el eje del programa ----------------------------------

CANALES = ("whatsapp", "instagram", "web", "telefono")


class Conversacion(Base):
    """Un hilo por contacto y canal (en teléfono, las llamadas de ese número)."""
    __tablename__ = "conversaciones"
    __table_args__ = (UniqueConstraint("canal", "contacto"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    canal: Mapped[str] = mapped_column(String(20))
    # Teléfono (34600111222), usuario de Instagram o id de la sesión de la web
    contacto: Mapped[str] = mapped_column(String(120))
    nombre_contacto: Mapped[str] = mapped_column(String(200), default="")
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    estado: Mapped[str] = mapped_column(String(20), default="abierta")  # abierta | cerrada
    asignada_a: Mapped[str] = mapped_column(String(80), default="")
    no_leidos: Mapped[int] = mapped_column(Integer, default=0)
    ultimo_mensaje_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)

    clienta: Mapped[Clienta | None] = relationship()


class Mensaje(Base):
    __tablename__ = "mensajes"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[int] = mapped_column(ForeignKey("conversaciones.id", ondelete="CASCADE"), index=True)
    sentido: Mapped[str] = mapped_column(String(10))  # entrante | saliente
    autor: Mapped[str] = mapped_column(String(20))  # clienta | asistente | equipo | sistema
    texto: Mapped[str] = mapped_column(Text, default="")
    # Id del mensaje en el canal (wamid de WhatsApp), para no guardarlo dos veces
    id_externo: Mapped[str | None] = mapped_column(String(200), unique=True)
    # Quién del equipo lo escribió desde la app (vacío si fue desde el móvil o el asistente)
    usuaria: Mapped[str] = mapped_column(String(80), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)


class Llamada(Base):
    """Llamadas que avisa la centralita (fase 2)."""
    __tablename__ = "llamadas"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[int | None] = mapped_column(ForeignKey("conversaciones.id", ondelete="SET NULL"))
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    telefono: Mapped[str] = mapped_column(String(30))
    sentido: Mapped[str] = mapped_column(String(10))  # entrante | saliente
    estado: Mapped[str] = mapped_column(String(20))  # atendida | perdida
    duracion_seg: Mapped[int] = mapped_column(Integer, default=0)
    atendida_por: Mapped[str] = mapped_column(String(80), default="")
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    id_externo: Mapped[str | None] = mapped_column(String(200), unique=True)


class Tarea(Base):
    """Cosas pendientes para el equipo: devolver una llamada, confirmar una cita..."""
    __tablename__ = "tareas"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(40))  # devolver_llamada | contestar | otra
    titulo: Mapped[str] = mapped_column(String(300))
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    conversacion_id: Mapped[int | None] = mapped_column(ForeignKey("conversaciones.id", ondelete="SET NULL"))
    llamada_id: Mapped[int | None] = mapped_column(ForeignKey("llamadas.id", ondelete="SET NULL"))
    responsable: Mapped[str] = mapped_column(String(80), default="")
    vence: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hecha_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class Sincronizacion(Base):
    """Registro de cada copia desde Koibox: qué, cuándo, cuántos y si falló."""
    __tablename__ = "sincronizaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(40), index=True)
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    fin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    elementos: Mapped[int] = mapped_column(Integer, default=0)
    peticiones: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    # Solo cifras (p. ej. la revisión de notas): nunca texto de las fichas
    resumen: Mapped[dict | None] = mapped_column(JSON)


# --- Equipo: quién entra en la app ----------------------------------------

ROLES = ("admin", "empleada")


class Usuaria(Base):
    """Una persona del equipo con acceso a la app. La clave se guarda con scrypt, nunca en claro."""
    __tablename__ = "usuarias"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario: Mapped[str] = mapped_column(String(60), unique=True)
    nombre: Mapped[str] = mapped_column(String(80))
    rol: Mapped[str] = mapped_column(String(20), default="empleada")
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    clave_hash: Mapped[str] = mapped_column(String(300))
    # Los accesos anteriores a esta fecha dejan de valer (cambio de clave o baja)
    clave_cambiada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    # Puede ver la información clínica y el DNI de las fichas (cada consulta queda registrada)
    ve_datos_salud: Mapped[bool] = mapped_column(Boolean, default=False)
    ultimo_acceso: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class AccesoDatos(Base):
    """Registro de quién consultó datos privados de una ficha (información clínica, DNI)."""
    __tablename__ = "accesos_datos"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuaria: Mapped[str] = mapped_column(String(80))
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    que: Mapped[str] = mapped_column(String(80))
    cuando: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
