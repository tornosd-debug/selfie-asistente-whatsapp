"""Tablas del núcleo.

Las filas que vienen de Koibox guardan su id en `koibox_id`, para actualizarlas
sin duplicarlas. Cuando Koibox se dé de baja ese campo deja de usarse y nada
más cambia. De las clientas NO se copian el DNI ni la información clínica.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal

from sqlalchemy import (JSON, event, false, true, Boolean, Column, Date, DateTime, ForeignKey, Integer, LargeBinary, Numeric, String,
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
    # Foto del perfil (imagen pequeña como data URL); la pone ella misma o administración
    foto: Mapped[str | None] = mapped_column(Text)
    # Posición de su columna en la agenda (la misma en todos los ordenadores); vacía = al final, por nombre
    orden: Mapped[int | None] = mapped_column(Integer)


# Colores de cada familia tal como están en Koibox (Configuración → Categorías, vistos el 18-dic-2026).
# Se ponen solo si la familia aún no tiene color en OlivIA; luego se cambian en Catálogo.
COLORES_FAMILIA = {
    "faciales": "#d4a8fa",
    "corporales": "#ff5423",
    "cera mujer": "#6acbf0",
    "cera hombre": "#6acbf0",
    "laser mujer": "#f9952f",
    "laser hombre": "#f9952f",
    "manos": "#eed5f1",
    "pies": "#eed5f1",
    "mirada & hilo": "#26ffea",
    "color peluquería": "#dad866",
    "s. técnicos peluquería": "#dad866",
    "tratamientos peluquería": "#dad866",
    "bronceado": "#ecde48",
    "-": "#afadf0",
}


def color_de_familia(nombre: str) -> str:
    return COLORES_FAMILIA.get((nombre or "").strip().lower(), "")


class Categoria(Base):
    __tablename__ = "categorias"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(160))
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    # Color de la familia en la agenda (#rrggbb). Koibox no lo da por API: se pone en OlivIA
    color: Mapped[str] = mapped_column(String(20), default="")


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
    # Propio del programa (no viene de Koibox): claves de CONDICIONES_SALUD que lo contraindican
    contraindicaciones: Mapped[list | None] = mapped_column(JSON)
    # Texto que se enseña en la web al reservar (propio de OlivIA; Koibox no lo da)
    texto_web: Mapped[str] = mapped_column(Text, default="")
    # Servicio con fases que en Koibox es un «servicio combinado»: id de ese combinado, para escribir la cita allí
    combinado_koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    # Editado en OlivIA: desde entonces manda OlivIA y la copia de Koibox ya no lo pisa
    gestion_local: Mapped[bool] = mapped_column(Boolean, default=False)

    categoria: Mapped[Categoria | None] = relationship()
    profesionales: Mapped[list[Profesional]] = relationship(secondary=servicio_profesionales)
    recursos: Mapped[list["Recurso"]] = relationship(secondary="servicio_recursos", back_populates="servicios")
    fases: Mapped[list["FaseServicio"]] = relationship(
        cascade="all, delete-orphan", order_by="FaseServicio.orden")
    escandallo: Mapped[list["EscandalloServicio"]] = relationship(cascade="all, delete-orphan")


class FaseServicio(Base):
    """Tramo de un servicio: «trabajo» (la profesional está con la clienta) o «espera» (la clienta espera y
    la profesional queda libre para otra). Un servicio sin fases es un único tramo de trabajo."""
    __tablename__ = "fases_servicio"
    id: Mapped[int] = mapped_column(primary_key=True)
    servicio_id: Mapped[int] = mapped_column(ForeignKey("servicios.id", ondelete="CASCADE"), index=True)
    orden: Mapped[int] = mapped_column(Integer, default=0)
    tipo: Mapped[str] = mapped_column(String(10), default="trabajo")  # "trabajo" | "espera"
    nombre: Mapped[str] = mapped_column(String(200), default="")
    duracion_min: Mapped[int] = mapped_column(Integer, default=0)


class EscandalloServicio(Base):
    """Producto que gasta un servicio y en qué cantidad (la cantidad es en las unidades del producto)."""
    __tablename__ = "escandallo_servicio"
    id: Mapped[int] = mapped_column(primary_key=True)
    servicio_id: Mapped[int] = mapped_column(ForeignKey("servicios.id", ondelete="CASCADE"), index=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"))
    cantidad: Mapped[Decimal] = mapped_column(Numeric(10, 3), default=1)
    # Cantidad puesta por OlivIA como estimación (no medida): david la revisa y, al tocarla, deja de ser estimada
    estimado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    producto: Mapped["Producto"] = relationship()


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


servicio_recursos = Table(
    "servicio_recursos", Base.metadata,
    Column("servicio_id", ForeignKey("servicios.id", ondelete="CASCADE"), primary_key=True),
    Column("recurso_id", ForeignKey("recursos.id", ondelete="CASCADE"), primary_key=True),
)


class Recurso(Base):
    """Cabinas y equipos (láser, radiofrecuencia…). Como en Koibox: cada servicio lleva los recursos
    que necesita y cada cita ocupa los suyos; `capacidad` = citas a la vez que admite."""
    __tablename__ = "recursos"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(160))
    capacidad: Mapped[int] = mapped_column(Integer, default=1)
    color: Mapped[str] = mapped_column(String(20), default="")
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Un recurso de Koibox que se ha editado o borrado en OlivIA: la copia de Koibox ya no lo renombra
    # ni le cambia los servicios, y si se borró no lo vuelve a crear.
    gestion_local: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    eliminado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    servicios: Mapped[list["Servicio"]] = relationship(secondary=servicio_recursos, back_populates="recursos")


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


class Ausencia(Base):
    """Días enteros en que una profesional no está (vacaciones, asuntos propios, baja…): `desde` y `hasta`
    incluidos. Quita sus huecos en la agenda, en WhatsApp y en /reservar/. No toca el registro de jornada
    (art. 34.9 ET): ese lo confirma cada trabajadora."""
    __tablename__ = "ausencias"
    id: Mapped[int] = mapped_column(primary_key=True)
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id"), index=True)
    desde: Mapped[date] = mapped_column(Date, index=True)
    hasta: Mapped[date] = mapped_column(Date, index=True)
    tipo: Mapped[str] = mapped_column(String(20), default="vacaciones")  # vacaciones | asuntos | baja | otro
    nota: Mapped[str] = mapped_column(String(200), default="")


class PerfilPersonal(Base):
    """Ficha laboral de una trabajadora: derecho anual de vacaciones y asuntos propios (en claro, para poder contar
    los días) y sus datos personales (NIF, teléfono, contrato…), que van cifrados con NUCLEO_CLAVE_CIFRADO."""
    __tablename__ = "perfiles_personal"
    id: Mapped[int] = mapped_column(primary_key=True)
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id"), unique=True)
    dias_vacaciones: Mapped[int] = mapped_column(Integer, default=30)  # días naturales al año (30 por ley)
    dias_asuntos: Mapped[int] = mapped_column(Integer, default=0)
    datos_cifrados: Mapped[str | None] = mapped_column(Text)
    # Debe fichar su jornada al abrir la app (registro de jornada, art. 34.9 ET); la propietaria puede quitárselo
    registra_jornada: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class Fichaje(Base):
    """Un tramo de jornada de una trabajadora (entrada y salida). Un día partido tiene dos tramos. Nunca se borra
    (el registro se conserva 4 años, art. 34.9 ET): una corrección o una anulación queda en `FichajeCambio`.
    La hora la confirma ella: `propuesta_*` es lo que se le propuso y `registrada_*` el instante real del servidor."""
    __tablename__ = "fichajes"
    id: Mapped[int] = mapped_column(primary_key=True)
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id"), index=True)
    fecha: Mapped[date] = mapped_column(Date, index=True)
    entrada: Mapped[time] = mapped_column(Time)
    salida: Mapped[time | None] = mapped_column(Time)
    propuesta_entrada: Mapped[time | None] = mapped_column(Time)
    registrada_entrada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    registrada_salida: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    origen: Mapped[str] = mapped_column(String(10), default="app")  # app | cobro | manual (la añadió administración)
    anulado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class FichajeCambio(Base):
    """Historial de un fichaje: quién lo creó, cerró, corrigió o anuló, cuándo, qué había antes y por qué."""
    __tablename__ = "fichaje_cambios"
    id: Mapped[int] = mapped_column(primary_key=True)
    fichaje_id: Mapped[int] = mapped_column(ForeignKey("fichajes.id"), index=True)
    cuando: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    quien: Mapped[str] = mapped_column(String(80))
    accion: Mapped[str] = mapped_column(String(12))  # entrada | salida | corregir | anular | crear
    antes: Mapped[dict | None] = mapped_column(JSON)
    despues: Mapped[dict | None] = mapped_column(JSON)
    motivo: Mapped[str] = mapped_column(String(300), default="")


class DocumentoPersonal(Base):
    """Documento escaneado de una trabajadora (parte de baja, justificante, contrato, nómina…). Datos de salud
    incluidos: el archivo se guarda cifrado y solo lo abren administración y la propia trabajadora."""
    __tablename__ = "documentos_personal"
    id: Mapped[int] = mapped_column(primary_key=True)
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(20), default="otro")  # baja | alta | justificante | nomina | contrato | otro
    titulo: Mapped[str] = mapped_column(String(200), default="")
    fecha: Mapped[date | None] = mapped_column(Date)
    ausencia_id: Mapped[int | None] = mapped_column(ForeignKey("ausencias.id", ondelete="SET NULL"))
    mes: Mapped[str | None] = mapped_column(String(7))  # «2026-09»: a qué mes pertenece (nóminas)
    nombre_archivo: Mapped[str] = mapped_column(String(200), default="")
    tipo_mime: Mapped[str] = mapped_column(String(80), default="")
    bytes_originales: Mapped[int] = mapped_column(Integer, default=0)
    datos_cifrados: Mapped[bytes] = mapped_column(LargeBinary)
    subido_por: Mapped[str] = mapped_column(String(80), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class NominaMes(Base):
    """Lo que cuesta una trabajadora un mes (según su nómina) y si ya puede ver su informe mensual. Las cifras
    de producción salen de las ventas; esto es lo único que se escribe a mano."""
    __tablename__ = "nominas_mes"
    __table_args__ = (UniqueConstraint("profesional_id", "mes"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id"), index=True)
    mes: Mapped[str] = mapped_column(String(7))
    bruto: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    ss_empresa: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    gastos_centro: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)  # su parte de los gastos del centro
    comision: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    jornada_horas: Mapped[int] = mapped_column(Integer, default=40)
    objetivo_centro: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # gatillo mensual: si el centro no llega, no cobra nadie
    objetivo_individual: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    publicado: Mapped[bool] = mapped_column(Boolean, default=False)  # ella ve el informe cuando administración lo publica


class AccesoPersonal(Base):
    """Quién vio o tocó el perfil y los documentos de una trabajadora."""
    __tablename__ = "accesos_personal"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuaria: Mapped[str] = mapped_column(String(80))
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id"), index=True)
    que: Mapped[str] = mapped_column(String(120))
    cuando: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)


class HorarioPlantilla(Base):
    """Un horario semanal guardado con nombre («Mañanas», «Partido L-V») para aplicarlo cuando se quiera.
    `tramos` = {"lunes": [["09:00", "14:00"]], ...}, igual que Horario."""
    __tablename__ = "horario_plantillas"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(80), unique=True)
    tramos: Mapped[dict] = mapped_column(JSON, default=dict)


DIAS_CLIENTA_NUEVA = 92  # «menos de 3 meses»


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
    # Número de clienta que ve el equipo en Koibox («Código»; manual_code si lo pusieron a mano). No es el id de la API.
    codigo: Mapped[str] = mapped_column(String(30), default="", index=True)
    email: Mapped[str] = mapped_column(String(200), default="")
    fecha_nacimiento: Mapped[date | None] = mapped_column(Date)
    notas: Mapped[str] = mapped_column(Text, default="")
    acepta_sms: Mapped[bool] = mapped_column(Boolean, default=False)
    acepta_email: Mapped[bool] = mapped_column(Boolean, default=False)
    acepta_rgpd: Mapped[bool] = mapped_column(Boolean, default=False)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    # Marcada a mano como no activa: la sincronización con Koibox no la toca (activa sí se pisa)
    baja_manual: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Ficha «Anónimo»: para quien pide cita sin crear ficha. No tiene código y no cuenta como clienta (ver activas.py)
    es_anonima: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Descuento de bienvenida: solo quien se da de alta por la web de reservas. Se gasta una vez (ver bienvenida.py)
    bienvenida_pct: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bienvenida_usada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
    # Casillas de salud (claves de CONDICIONES_SALUD), cifradas como lista JSON
    condiciones_cifradas: Mapped[str | None] = mapped_column(Text)
    condiciones_actualizadas: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Ficha unida a otra (duplicado): sigue guardada con sus datos originales, pero oculta (ver duplicados.py)
    unida_a_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    unida_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)

    @property
    def nombre_completo(self) -> str:
        return " ".join(p for p in (self.nombre, self.apellido1, self.apellido2) if p).strip()

    @property
    def etiqueta(self) -> str:
        """Nombre para mostrar al equipo: el código de clienta siempre delante («1234 · Ana Pérez»)."""
        n = self.nombre_completo
        return f"{self.codigo.strip()} · {n}" if (self.codigo or "").strip() else n

    @property
    def alta(self) -> date | None:
        """Día en que se dio de alta en el centro (fecha_alta de Koibox, «AAAA-MM-DD…» o «DD/MM/AAAA»)."""
        t = (self.fecha_alta or "").strip()
        try:
            if len(t) >= 10 and t[4] == "-":
                return date.fromisoformat(t[:10])
            if len(t) >= 10 and t[2] == "/":
                return date(int(t[6:10]), int(t[3:5]), int(t[0:2]))
        except ValueError:
            return None
        return None

    @property
    def es_nueva(self) -> bool:
        """Clienta nueva (david 18-dic-2026): se dio de alta hace menos de 3 meses."""
        alta = self.alta
        return alta is not None and (date.today() - alta).days < DIAS_CLIENTA_NUEVA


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

cita_recursos = Table(
    "cita_recursos", Base.metadata,
    Column("cita_id", ForeignKey("citas.id", ondelete="CASCADE"), primary_key=True),
    Column("recurso_id", ForeignKey("recursos.id", ondelete="CASCADE"), primary_key=True),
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
    # Tramos de espera (minutos del día [inicio, fin]) de los servicios con fases: la profesional queda libre
    esperas: Mapped[list | None] = mapped_column(JSON)
    actualizada_koibox: Mapped[str] = mapped_column(String(40), default="")
    # True si dejó de aparecer en Koibox (borrada allí)
    borrada_en_koibox: Mapped[bool] = mapped_column(Boolean, default=False)
    # «Bloquear franja» (comida, médico…): ocupa a la empleada sin ser una cita de clienta. `serie` une las
    # repeticiones de un mismo bloqueo (cada día, semana…) para poder quitarlas todas a la vez.
    bloqueo: Mapped[bool] = mapped_column(Boolean, default=False)
    serie: Mapped[str | None] = mapped_column(String(40))
    # La clienta pidió expresamente esta profesional (regla de david): lleva distintivo y no se mueve
    profesional_pedida: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    profesional: Mapped[Profesional | None] = relationship()
    clienta: Mapped[Clienta | None] = relationship()
    estado: Mapped[EstadoCita | None] = relationship()
    servicios: Mapped[list[Servicio]] = relationship(secondary=cita_servicios)
    recursos: Mapped[list[Recurso]] = relationship(secondary=cita_recursos)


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
    # True si la eligió el equipo o la propia clienta (número compartido por varias fichas):
    # entonces el enlace automático por teléfono ya no la cambia
    clienta_confirmada: Mapped[bool] = mapped_column(Boolean, default=False)
    # Cuándo OlivIA la pasó al equipo. Parpadea hasta que una compañera la abre; si en 30 min nadie
    # contesta, vuelve a parpadear. Se borra al contestar el equipo o cerrarla.
    pasada_al_equipo_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pasada_vista_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
    # Estado de entrega que avisa WhatsApp en los salientes: enviado | entregado | leido | fallido (vacío si no consta)
    estado: Mapped[str] = mapped_column(String(12), default="", server_default="")
    # Menú de cada mensaje en el Chat (mig. 0088): reacción del equipo, destacado, editado y borrado solo en OlivIA,
    # y el mensaje al que responde (id de OlivIA; el wamid va por id_externo)
    reaccion: Mapped[str] = mapped_column(String(16), default="", server_default="")
    destacado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    editado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    borrado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    citado_id: Mapped[int | None] = mapped_column(Integer)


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
    # Grabación y resumen (centralita): id de la grabación en Zadarma, texto de la llamada y su resumen
    grabacion_id: Mapped[str] = mapped_column(String(200), default="")
    proceso: Mapped[str] = mapped_column(String(20), default="")  # "" | pedida | listo | error | sin
    intentos: Mapped[int] = mapped_column(Integer, default=0)
    transcripcion: Mapped[str] = mapped_column(Text, default="")
    resumen: Mapped[str] = mapped_column(Text, default="")
    clienta: Mapped[Clienta | None] = relationship()


class AjustesLlamadas(Base):
    """Una sola fila (id 1): cómo se atienden las llamadas (Configuración › Llamadas)."""
    __tablename__ = "ajustes_llamadas"
    id: Mapped[int] = mapped_column(primary_key=True)
    ia_activa: Mapped[bool] = mapped_column(Boolean, default=True)  # la voz de OlivIA contesta si el centro no lo hace
    tonos_antes_ia: Mapped[int] = mapped_column(Integer, default=4)  # señales que suenan en el centro antes de pasar a OlivIA


class LlamadaVip(Base):
    """Teléfonos que suenan siempre en el centro y nunca los atiende la voz de OlivIA (proveedores, familia...)."""
    __tablename__ = "llamadas_vip"
    id: Mapped[int] = mapped_column(primary_key=True)
    telefono: Mapped[str] = mapped_column(String(30), unique=True)
    nombre: Mapped[str] = mapped_column(String(120), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class AvisoEmpleada(Base):
    """Configuración › Tareas: tarea diaria o producto estrella que le salta a la empleada al abrir su perfil."""
    __tablename__ = "avisos_empleada"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(10))  # tarea | estrella
    titulo: Mapped[str] = mapped_column(String(200))
    detalle: Mapped[str] = mapped_column(Text, default="")
    profesionales: Mapped[list] = mapped_column(JSON, default=list)  # ids; vacío = todas
    dias_semana: Mapped[list] = mapped_column(JSON, default=list)  # 0 = lunes ... 6 = domingo; vacío = todos
    desde: Mapped[date | None] = mapped_column(Date)
    hasta: Mapped[date | None] = mapped_column(Date)
    # Repetir como en Horarios: contando desde la semana de `desde`, N semanas seguidas o solo las semanas nº elegidas
    semanas: Mapped[int | None] = mapped_column(Integer)
    numeros_semana: Mapped[list] = mapped_column(JSON, default=list)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class AvisoHecho(Base):
    """Una tarea marcada como hecha por una empleada un día concreto."""
    __tablename__ = "avisos_hechos"
    __table_args__ = (UniqueConstraint("aviso_id", "profesional_id", "fecha"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    aviso_id: Mapped[int] = mapped_column(ForeignKey("avisos_empleada.id", ondelete="CASCADE"), index=True)
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesionales.id", ondelete="CASCADE"))
    fecha: Mapped[date] = mapped_column(Date)
    hecha_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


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

ROLES = ("admin", "encargada", "recepcion", "empleada", "fiscal", "marketing")  # qué puede cada una: permisos.py


class Usuaria(Base):
    """Una persona del equipo con acceso a la app. La clave se guarda con scrypt, nunca en claro."""
    __tablename__ = "usuarias"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario: Mapped[str] = mapped_column(String(60), unique=True)
    nombre: Mapped[str] = mapped_column(String(80))
    rol: Mapped[str] = mapped_column(String(20), default="empleada")
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    clave_hash: Mapped[str] = mapped_column(String(300))
    # Móvil (34 + 9 cifras) al que se manda por SMS el código para crear o recuperar la clave
    movil: Mapped[str] = mapped_column(String(20), default="")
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


# --- Salud y consentimientos --------------------------------------------------

# Casillas de salud de la ficha. Las listas de contraindicaciones de cada servicio
# las decide el centro; estas son solo las opciones.
CONDICIONES_SALUD = {
    "embarazo": "Embarazo o lactancia",
    "marcapasos": "Marcapasos o implantes metálicos",
    "fotosensibilizantes": "Isotretinoína (Roacutan) u otros medicamentos fotosensibilizantes",
    "anticoagulantes": "Anticoagulantes",
    "epilepsia": "Epilepsia",
    "diabetes": "Diabetes",
    "cancer": "Cáncer en tratamiento",
    "herpes": "Herpes activo",
    "alergias": "Alergias a cosméticos, látex o anestésicos",
    "bronceado": "Sol o bronceado en las últimas 2 semanas",
    "lesiones": "Heridas, infecciones o lesiones en la zona",
}

servicio_consentimientos = Table(
    "servicio_consentimientos", Base.metadata,
    Column("servicio_id", ForeignKey("servicios.id", ondelete="CASCADE"), primary_key=True),
    Column("plantilla_id", ForeignKey("plantillas_consentimiento.id", ondelete="CASCADE"), primary_key=True),
)


plantilla_recursos = Table(
    "plantilla_recursos", Base.metadata,
    Column("recurso_id", ForeignKey("recursos.id", ondelete="CASCADE"), primary_key=True),
    Column("plantilla_id", ForeignKey("plantillas_consentimiento.id", ondelete="CASCADE"), primary_key=True),
)


class PlantillaConsentimiento(Base):
    """Un consentimiento (p. ej. «Láser diodo»). Su texto va por versiones: cambiarlo pide firmar otra vez."""
    __tablename__ = "plantillas_consentimiento"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120), unique=True)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    # Si al firmar se le pregunta a la clienta por las casillas de salud
    pide_cuestionario: Mapped[bool] = mapped_column(Boolean, default=True)
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    servicios: Mapped[list[Servicio]] = relationship(secondary=servicio_consentimientos)
    # Equipos (láser, IPL…): el consentimiento cubre también todos los servicios que usan ese equipo
    recursos: Mapped[list["Recurso"]] = relationship(secondary=plantilla_recursos)
    versiones: Mapped[list["VersionConsentimiento"]] = relationship(
        back_populates="plantilla", order_by="VersionConsentimiento.numero")

    @property
    def servicios_cubiertos(self) -> list[Servicio]:
        """Servicios asignados a mano más los de cada equipo asignado (siempre al día con el equipo)."""
        vistos: dict[int, Servicio] = {sv.id: sv for sv in self.servicios}
        for r in self.recursos:
            for sv in r.servicios:
                vistos.setdefault(sv.id, sv)
        return list(vistos.values())

    @property
    def vigente(self) -> "VersionConsentimiento | None":
        return self.versiones[-1] if self.versiones else None


class VersionConsentimiento(Base):
    __tablename__ = "versiones_consentimiento"
    __table_args__ = (UniqueConstraint("plantilla_id", "numero"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    plantilla_id: Mapped[int] = mapped_column(ForeignKey("plantillas_consentimiento.id", ondelete="CASCADE"))
    numero: Mapped[int] = mapped_column(Integer)
    texto: Mapped[str] = mapped_column(Text)
    # Casillas que ve la clienta al firmar: [{"texto": ..., "obligatoria": true|false}]. Sin ellas, una sola de «he leído».
    casillas: Mapped[list | None] = mapped_column(JSON)
    creada_por: Mapped[str] = mapped_column(String(80), default="")
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    plantilla: Mapped[PlantillaConsentimiento] = relationship(back_populates="versiones")


class SolicitudFirma(Base):
    """Enlace de un solo uso para que una clienta firme una versión concreta."""
    __tablename__ = "solicitudes_firma"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("versiones_consentimiento.id", ondelete="CASCADE"))
    metodo: Mapped[str] = mapped_column(String(20), default="enlace")  # enlace | tablet
    creada_por: Mapped[str] = mapped_column(String(80), default="")
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    caduca: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    usada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    clienta: Mapped[Clienta] = relationship()
    version: Mapped[VersionConsentimiento] = relationship()


class FirmaConsentimiento(Base):
    """Una firma. No se edita ni se borra: si cambia el texto, se firma una versión nueva."""
    __tablename__ = "firmas_consentimiento"
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("versiones_consentimiento.id"))
    nombre_firmante: Mapped[str] = mapped_column(String(200))
    firma_png: Mapped[str] = mapped_column(Text)  # data:image/png;base64,...
    metodo: Mapped[str] = mapped_column(String(20))
    recogida_por: Mapped[str] = mapped_column(String(80), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    navegador: Mapped[str] = mapped_column(String(300), default="")
    # Huella SHA-256 de texto + firma + fecha + firmante: prueba de que nada cambió después
    huella: Mapped[str] = mapped_column(String(64))
    # Casillas marcadas, por posición en VersionConsentimiento.casillas
    casillas_marcadas: Mapped[list | None] = mapped_column(JSON)
    firmada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    # Firma por enlace: móvil de la ficha al que se mandó el código por SMS y hora en que lo escribió bien
    sms_movil: Mapped[str] = mapped_column(String(20), default="")
    sms_verificado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    clienta: Mapped[Clienta] = relationship()
    version: Mapped[VersionConsentimiento] = relationship()


# --- Ventas (tickets de caja) ------------------------------------------------------
# Por ahora vienen de la exportación de ventas de Koibox; con la caja propia (fase 4)
# se crearán aquí mismo. Cada línea guarda quién hizo el servicio (producción) y el
# ticket quién lo cobró (venta).

class Venta(Base):
    __tablename__ = "ventas"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket: Mapped[str] = mapped_column(String(40), unique=True)  # «R-…» = rectificativa (devolución)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    nombre_clienta: Mapped[str] = mapped_column(String(200), default="")
    cobrada_por_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    forma_pago: Mapped[str] = mapped_column(String(40), default="")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    impuestos: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    descuento: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    deuda: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    origen: Mapped[str] = mapped_column(String(40), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    # Id de la venta en Koibox (copia de cada 15 min y JSON): para actualizarla sin duplicarla
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    observaciones: Mapped[str] = mapped_column(Text, default="")

    clienta: Mapped[Clienta | None] = relationship()
    cobrada_por: Mapped[Profesional | None] = relationship()
    lineas: Mapped[list["LineaVenta"]] = relationship(back_populates="venta", cascade="all, delete-orphan",
                                                      order_by="LineaVenta.id")


# --- Caja ---------------------------------------------------------------------------
# Como la pantalla Caja de Koibox: movimientos del día (ventas, abonos de deudas, ingresos, extracciones,
# apertura) y el arqueo/cierre. Los de Koibox llegan con la copia de cada 15 min (solo lectura); los apuntados
# en OlivIA (origen «olivia») son un registro interno que no cambia nada en Koibox ni suma en sus totales.

TIPOS_MOVIMIENTO = ("apertura", "venta", "deuda", "ingreso", "extraccion", "cuota", "otro")


class MovimientoCaja(Base):
    __tablename__ = "movimientos_caja"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    tipo: Mapped[str] = mapped_column(String(20), default="otro")
    descripcion: Mapped[str] = mapped_column(Text, default="")
    importe: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    forma_pago: Mapped[str] = mapped_column(String(40), default="")
    venta_koibox_id: Mapped[int | None] = mapped_column(Integer, index=True)
    venta_id: Mapped[int | None] = mapped_column(ForeignKey("ventas.id", ondelete="SET NULL"), index=True)
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    nombre_empleado: Mapped[str] = mapped_column(String(120), default="")
    origen: Mapped[str] = mapped_column(String(20), default="koibox")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    venta: Mapped["Venta | None"] = relationship()
    profesional: Mapped[Profesional | None] = relationship()


class CierreCaja(Base):
    """Arqueo/cierre hecho en OlivIA (registro interno; el cierre de Koibox sigue haciéndose allí)."""
    __tablename__ = "cierres_caja"
    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[date] = mapped_column(Date, unique=True)
    efectivo_teorico: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    efectivo_real: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    tarjeta_teorica: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    tarjeta_real: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    siguiente_jornada: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    # Caja inicial escrita a mano (la API de Koibox no da la apertura); vacía = la del cierre anterior
    caja_inicial: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    recuento: Mapped[dict] = mapped_column(JSON, default=dict)  # {"0.01": 3, "50": 2, ...}
    # Efectivo retirado de la caja al cerrar (al banco, a la caja fuerte...). efectivo_real = billetes + monedas + retirada
    retirada: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    observaciones: Mapped[str] = mapped_column(Text, default="")
    hecho_por: Mapped[str] = mapped_column(String(120), default="")
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)

    @property
    def descuadre(self) -> Decimal:
        return (self.efectivo_real or 0) - (self.efectivo_teorico or 0)


class MovimientoReserva(Base):
    """Caja 2 (reserva): apoyo de la caja del día. Guarda el cambio (monedas y billetes que sobran o faltan en la
    caja 1) y los sobres de retirada del arqueo hasta que se llevan al banco. Registro interno de OlivIA.
    tipo: cambio_entra (de caja 1 a caja 2), cambio_sale (de caja 2 a caja 1), sobre (retirada de un cierre) o
    extraccion (salida de la caja 2: pago varios o adelanto a una trabajadora; sale del cambio o de un sobre)."""
    __tablename__ = "movimientos_reserva"
    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[date] = mapped_column(Date, index=True)
    tipo: Mapped[str] = mapped_column(String(20), index=True)
    importe: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    recuento: Mapped[dict] = mapped_column(JSON, default=dict)  # {"0.5": 10, "20": 1}; vacío si solo se anotó el importe
    descripcion: Mapped[str] = mapped_column(Text, default="")
    cierre_fecha: Mapped[date | None] = mapped_column(Date, unique=True)  # sobre que viene del cierre de ese día
    llevado_banco: Mapped[date | None] = mapped_column(Date)  # día que el sobre se llevó al banco
    # Extracciones: motivo (pago | adelanto), de qué sobre sale (vacío = del cambio suelto) y, si es un adelanto, a quién
    # y en qué nómina (mes «2026-12») se descuenta
    motivo: Mapped[str] = mapped_column(String(20), default="")
    sobre_id: Mapped[int | None] = mapped_column(Integer, index=True)
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"), index=True)
    mes_descuento: Mapped[str | None] = mapped_column(String(7))
    descontado: Mapped[bool] = mapped_column(Boolean, default=False)
    llevado_por: Mapped[str] = mapped_column(String(120), default="")
    hecho_por: Mapped[str] = mapped_column(String(120), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class GastoNegocio(Base):
    """Gastos del mes del negocio para el beneficio real de Caja (solo administración): fijos (alquiler, luz...),
    personal (nóminas + S.S.) y marketing. Se reparten entre los días que abre el centro."""
    __tablename__ = "gastos_negocio"
    id: Mapped[int] = mapped_column(primary_key=True)
    concepto: Mapped[str] = mapped_column(String(120))
    # Misma lista de categorías que usará la fase de gastos (facturas y extracto del banco): cuando haya gastos
    # reales de un mes, sustituyen a estas cifras mensuales puestas a mano, categoría a categoría.
    categoria: Mapped[str] = mapped_column(String(40), default="otros")
    tipo: Mapped[str] = mapped_column(String(20), default="fijo")  # fijo | personal | marketing (sale de la categoría)
    importe_mensual: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    orden: Mapped[int] = mapped_column(Integer, default=0)


class DiaEspecial(Base):
    """Calendario del centro para la previsión y el reparto de gastos: festivos (cerrado) y medias jornadas
    (24 y 31 de diciembre, días de Feria o Semana Santa que se abre). `fecha` = un día concreto; `mes_dia`
    («12-24») = todos los años. Copia inicial de Configuración › Festivos de Koibox (su API no los da)."""
    __tablename__ = "dias_especiales"
    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[date | None] = mapped_column(Date, index=True)
    mes_dia: Mapped[str] = mapped_column(String(5), default="")
    tipo: Mapped[str] = mapped_column(String(10), default="festivo")  # festivo | media
    nombre: Mapped[str] = mapped_column(String(120), default="")
    # Horario del centro ese día («HH:MM»; vacío = sin límite por ese lado). Solo para tipo «media»: el 24-dic se
    # cierra a las 15:00. Recorta los turnos de todo el equipo en huecos, agenda y respuestas de OlivIA.
    hora_apertura: Mapped[str] = mapped_column(String(5), default="", server_default="")
    hora_cierre: Mapped[str] = mapped_column(String(5), default="", server_default="")


class AjustesBeneficio(Base):
    """Una sola fila (id 1): % de producto y de comisiones sobre lo cobrado sin IVA, días que se abre
    (0 = lunes) y, si se quiere, el mes normal escrito a mano."""
    __tablename__ = "ajustes_beneficio"
    id: Mapped[int] = mapped_column(primary_key=True)
    pct_producto: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    pct_comisiones: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    dias_abiertos: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5])
    mes_normal: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)


class LineaVenta(Base):
    __tablename__ = "lineas_venta"
    id: Mapped[int] = mapped_column(primary_key=True)
    venta_id: Mapped[int] = mapped_column(ForeignKey("ventas.id", ondelete="CASCADE"), index=True)
    concepto: Mapped[str] = mapped_column(String(300))
    categoria: Mapped[str] = mapped_column(String(120), default="")
    servicio_id: Mapped[int | None] = mapped_column(ForeignKey("servicios.id"), index=True)
    realizada_por_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"), index=True)
    cantidad: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=1)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    impuesto_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    cuota: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    descuento: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    # Qué se vendió, como Koibox lo da: servicio, producto, bono, pack, tarjeta_regalo... (vacío en lo antiguo)
    tipo: Mapped[str] = mapped_column(String(30), default="")
    item_koibox_id: Mapped[int | None] = mapped_column(Integer)  # id en Koibox del servicio, bono, pack...
    precio_catalogo: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))

    venta: Mapped[Venta] = relationship(back_populates="lineas")
    servicio: Mapped[Servicio | None] = relationship()
    realizada_por: Mapped[Profesional | None] = relationship()


# --- Productos y stock ----------------------------------------------------
# Como en Koibox: catálogo de productos con coste, IVA, proveedor y existencias. Mientras Koibox siga
# vendiendo, los productos que vienen de allí (con koibox_id) traen sus existencias de allí; los propios
# de OlivIA llevan su stock aquí, con cada entrada, salida o recuento apuntado en movimientos_stock.

class Producto(Base):
    __tablename__ = "productos"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    referencia: Mapped[str] = mapped_column(String(80), default="")
    codigo_barras: Mapped[str] = mapped_column(String(80), default="", index=True)
    categoria: Mapped[str] = mapped_column(String(160), default="")
    proveedor: Mapped[str] = mapped_column(String(160), default="")
    detalle: Mapped[str] = mapped_column(Text, default="")
    precio: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    precio_coste: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    iva: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Producto de cabina (se gasta en servicios, no se vende)
    uso_interno: Mapped[bool] = mapped_column(Boolean, default=False)
    existencias: Mapped[int | None] = mapped_column(Integer)
    stock_minimo: Mapped[int | None] = mapped_column(Integer)
    # Envase con varias unidades (caja de 10 ampollas): «existencias» cuenta envases cerrados y las unidades de los
    # envases abiertos van en unidades_sueltas, de donde se va restando al gastarlas
    unidades_por_envase: Mapped[int | None] = mapped_column(Integer)
    unidades_sueltas: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Ficha de venta para el equipo: marca, para qué sirve y argumentos (uno por línea). `ficha_revisar` = texto sin
    # confirmar en fuentes fiables, que alguien debe revisar antes de fiarse
    ficha_marca: Mapped[str] = mapped_column(String(80), default="", server_default="")
    para_que: Mapped[str] = mapped_column(Text, default="", server_default="")
    argumentos: Mapped[str] = mapped_column(Text, default="", server_default="")
    ficha_revisar: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Editado o con stock movido en OlivIA (p. ej. por una factura): manda OlivIA y la copia de Koibox no lo pisa
    gestion_local: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Coste estimado (no real) por envase: solo se usa mientras no haya coste de Koibox, propio o de facturas.
    # Columna aparte para que la copia de Koibox nunca lo pise ni se confunda con un dato real
    coste_estimado: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)


class MovimientoStock(Base):
    __tablename__ = "movimientos_stock"
    id: Mapped[int] = mapped_column(primary_key=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id", ondelete="CASCADE"), index=True)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    # "entrada" (pedido recibido), "salida" (venta, gasto en cabina, rotura) o "recuento" (inventario);
    # "apertura" (envase abierto: cantidad = envases) y "unidades" (unidades sueltas gastadas)
    tipo: Mapped[str] = mapped_column(String(20))
    # Entrada/salida: unidades que suman o restan. Recuento: unidades contadas
    cantidad: Mapped[int] = mapped_column(Integer)
    existencias_despues: Mapped[int] = mapped_column(Integer)
    # Productos con unidades: unidades sueltas que quedan tras el movimiento
    sueltas_despues: Mapped[int | None] = mapped_column(Integer)
    nota: Mapped[str] = mapped_column(String(300), default="")
    usuaria: Mapped[str] = mapped_column(String(120), default="")


# --- Facturas de proveedores ----------------------------------------------
# Foto o PDF de una factura: la IA lee proveedor, número, fecha y líneas, una persona las revisa y, al confirmar,
# entran como stock y actualizan el coste del producto. Control interno, no contabilidad oficial.

class FacturaProveedor(Base):
    __tablename__ = "facturas_proveedor"
    id: Mapped[int] = mapped_column(primary_key=True)
    estado: Mapped[str] = mapped_column(String(12), default="borrador", index=True)  # borrador | confirmada
    proveedor: Mapped[str] = mapped_column(String(160), default="")
    numero: Mapped[str] = mapped_column(String(80), default="")
    cif: Mapped[str] = mapped_column(String(20), default="")  # CIF/NIF del proveedor, para la hoja de la gestoría
    fecha: Mapped[date | None] = mapped_column(Date)
    categoria: Mapped[str] = mapped_column(String(40), default="producto")
    base: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    iva_importe: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    avisos: Mapped[list] = mapped_column(JSON, default=list)
    nota: Mapped[str] = mapped_column(String(500), default="")
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    creada_por: Mapped[str] = mapped_column(String(120), default="")
    confirmada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Pagada en efectivo de la caja: la extracción de caja enlazada (no cuenta dos veces como gasto ni espera cargo en el banco)
    pago_caja_id: Mapped[int | None] = mapped_column(ForeignKey("movimientos_caja.id", ondelete="SET NULL"))
    # Pagada en efectivo desde un sobre de la caja 2 (extracción «pago» de movimientos_reserva): la salida por defecto
    pago_reserva_id: Mapped[int | None] = mapped_column(Integer)
    lineas: Mapped[list[LineaFactura]] = relationship(cascade="all, delete-orphan", order_by="LineaFactura.orden")
    archivos: Mapped[list[ArchivoFactura]] = relationship(cascade="all, delete-orphan", order_by="ArchivoFactura.id")


class LineaFactura(Base):
    __tablename__ = "lineas_factura"
    id: Mapped[int] = mapped_column(primary_key=True)
    factura_id: Mapped[int] = mapped_column(ForeignKey("facturas_proveedor.id", ondelete="CASCADE"), index=True)
    orden: Mapped[int] = mapped_column(Integer, default=0)
    descripcion: Mapped[str] = mapped_column(String(300), default="")
    referencia: Mapped[str] = mapped_column(String(80), default="")
    unidades: Mapped[Decimal] = mapped_column(Numeric(10, 3), default=1)
    coste_unitario: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))  # sin IVA y con el descuento aplicado
    iva: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    importe: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))  # neto de la línea, sin IVA
    # "stock" (suma al producto elegido), "crear" (producto nuevo) o "ignorar" (no toca el inventario)
    accion: Mapped[str] = mapped_column(String(10), default="stock")
    producto_id: Mapped[int | None] = mapped_column(ForeignKey("productos.id", ondelete="SET NULL"))
    dudosa: Mapped[bool] = mapped_column(Boolean, default=False)
    # Nuevo precio de venta propuesto cuando sube el coste (mismo % de subida); solo se aplica si se marca
    precio_venta: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    aplicar_precio: Mapped[bool] = mapped_column(Boolean, default=False)


class ArchivoFactura(Base):
    __tablename__ = "archivos_factura"
    id: Mapped[int] = mapped_column(primary_key=True)
    factura_id: Mapped[int] = mapped_column(ForeignKey("facturas_proveedor.id", ondelete="CASCADE"), index=True)
    nombre: Mapped[str] = mapped_column(String(200), default="")
    tipo_mime: Mapped[str] = mapped_column(String(80), default="")
    datos: Mapped[bytes] = mapped_column(LargeBinary)


class MovimientoBanco(Base):
    """Un movimiento del extracto del banco (importado desde Excel/CSV). `estado`: pendiente (un cargo que aún no tiene
    factura), emparejado (unido a una factura), sin_factura (no la necesita: nóminas, impuestos…) o no_aplica (ingresos)."""
    __tablename__ = "movimientos_banco"
    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[date] = mapped_column(Date, index=True)
    fecha_valor: Mapped[date | None] = mapped_column(Date)
    concepto: Mapped[str] = mapped_column(String(500), default="")
    contraparte: Mapped[str] = mapped_column(String(200), default="")
    importe: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    saldo: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    huella: Mapped[str] = mapped_column(String(64), unique=True)  # evita duplicar al volver a subir un extracto solapado
    clase: Mapped[str] = mapped_column(String(20), default="proveedor")
    estado: Mapped[str] = mapped_column(String(12), default="pendiente", index=True)
    factura_id: Mapped[int | None] = mapped_column(ForeignKey("facturas_proveedor.id", ondelete="SET NULL"), index=True)
    automatico: Mapped[bool] = mapped_column(Boolean, default=False)  # lo emparejó OlivIA sola
    categoria: Mapped[str] = mapped_column(String(40), default="")
    nota: Mapped[str] = mapped_column(String(300), default="")
    importado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class ReglaBanco(Base):
    """«Este cobro no necesita factura»: se recuerda por contraparte para las próximas veces."""
    __tablename__ = "reglas_banco"
    id: Mapped[int] = mapped_column(primary_key=True)
    contraparte: Mapped[str] = mapped_column(String(200), unique=True)  # normalizada
    categoria: Mapped[str] = mapped_column(String(40), default="otros")
    nota: Mapped[str] = mapped_column(String(300), default="")


# --- Bonos vendidos -------------------------------------------------------
# Un bono vendido a una clienta: cuántas sesiones de cada servicio lleva gastadas y cuántas le quedan.
# Vienen de Koibox (ficha de la clienta o copia JSON de ventas) mientras se siga cobrando allí.

class BonoVendido(Base):
    __tablename__ = "bonos_vendidos"
    id: Mapped[int] = mapped_column(primary_key=True)
    koibox_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(200), default="")
    fecha: Mapped[date | None] = mapped_column(Date)
    caducidad: Mapped[date | None] = mapped_column(Date, index=True)
    limite_sesiones: Mapped[int | None] = mapped_column(Integer)
    consumido: Mapped[bool] = mapped_column(Boolean, default=False)
    venta_koibox_id: Mapped[int | None] = mapped_column(Integer)
    # Fecha de la información (para no pisar un dato más nuevo con uno más viejo)
    datos_de: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)

    clienta: Mapped[Clienta | None] = relationship()
    servicios: Mapped[list["BonoVendidoServicio"]] = relationship(
        cascade="all, delete-orphan", order_by="BonoVendidoServicio.id")


class BonoVendidoServicio(Base):
    __tablename__ = "bonos_vendidos_servicios"
    id: Mapped[int] = mapped_column(primary_key=True)
    bono_id: Mapped[int] = mapped_column(ForeignKey("bonos_vendidos.id", ondelete="CASCADE"), index=True)
    servicio_id: Mapped[int | None] = mapped_column(ForeignKey("servicios.id"))
    nombre: Mapped[str] = mapped_column(String(200), default="")
    consumidas: Mapped[int] = mapped_column(Integer, default=0)
    restantes: Mapped[int | None] = mapped_column(Integer)

    servicio: Mapped[Servicio | None] = relationship()


class BonoSesion(Base):
    """Una sesión de bono gastada desde OlivIA (historial de «Ver sesiones»). Lo anterior a OlivIA solo existe como
    total (consumidas) porque Koibox no da el detalle."""
    __tablename__ = "bonos_sesiones"
    id: Mapped[int] = mapped_column(primary_key=True)
    bono_id: Mapped[int] = mapped_column(ForeignKey("bonos_vendidos.id", ondelete="CASCADE"), index=True)
    servicio_id: Mapped[int | None] = mapped_column(ForeignKey("servicios.id"))
    servicio_nombre: Mapped[str] = mapped_column(String(200), default="")
    cantidad: Mapped[int] = mapped_column(Integer, default=1)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    venta_id: Mapped[int | None] = mapped_column(ForeignKey("ventas.id", ondelete="SET NULL"))
    por: Mapped[str] = mapped_column(String(120), default="")
    deshecha: Mapped[bool] = mapped_column(Boolean, default=False)


# --- Agenda: lista de espera, alarmas y notas (como las pestañas de la agenda de Koibox) -------------

class EsperaAgenda(Base):
    """Clienta que quiere hueco y no lo hay: se apunta y se la llama cuando se libere."""
    __tablename__ = "lista_espera"
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(200), default="")
    telefono: Mapped[str] = mapped_column(String(30), default="")
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id"))
    servicios: Mapped[str] = mapped_column(String(300), default="")
    fecha: Mapped[date | None] = mapped_column(Date, index=True)
    # mañana, mediodía, tarde o vacío (cualquiera)
    franja: Mapped[str] = mapped_column(String(20), default="")
    duracion_min: Mapped[int | None] = mapped_column(Integer)
    notas: Mapped[str] = mapped_column(Text, default="")
    atendida: Mapped[bool] = mapped_column(Boolean, default=False)
    creada_por: Mapped[str] = mapped_column(String(120), default="")
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    clienta: Mapped[Clienta | None] = relationship()
    profesional: Mapped[Profesional | None] = relationship()


class AlarmaAgenda(Base):
    """Aviso para un día y hora (llamar a una clienta, pedido, revisión de máquina...)."""
    __tablename__ = "alarmas_agenda"
    id: Mapped[int] = mapped_column(primary_key=True)
    titulo: Mapped[str] = mapped_column(String(200))
    detalle: Mapped[str] = mapped_column(Text, default="")
    fecha: Mapped[date] = mapped_column(Date, index=True)
    hora: Mapped[time | None] = mapped_column(Time)
    # no, dia, semana, mes
    repetir: Mapped[str] = mapped_column(String(10), default="no")
    # Para quién: nombres separados por comas; vacío = todo el equipo
    para: Mapped[str] = mapped_column(String(300), default="")
    confirmada: Mapped[bool] = mapped_column(Boolean, default=False)
    creada_por: Mapped[str] = mapped_column(String(120), default="")
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class NotaAgenda(Base):
    __tablename__ = "notas_agenda"
    id: Mapped[int] = mapped_column(primary_key=True)
    titulo: Mapped[str] = mapped_column(String(200))
    observaciones: Mapped[str] = mapped_column(Text, default="")
    propietaria: Mapped[str] = mapped_column(String(120), default="")
    usuaria_id: Mapped[int | None] = mapped_column(Integer)
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


# --- Marketing -------------------------------------------------------------------
# Pestaña Marketing: ajustes (enlace de reseñas de Google y textos), reseñas pedidas y tarjetas regalo.

class AjustesMarketing(Base):
    """Una sola fila (id 1)."""
    __tablename__ = "ajustes_marketing"
    id: Mapped[int] = mapped_column(primary_key=True)
    enlace_resenas: Mapped[str] = mapped_column(String(500), default="")
    texto_resena: Mapped[str] = mapped_column(Text, default="")
    texto_cumple: Mapped[str] = mapped_column(Text, default="")
    # Calendario de fondos de temporada: JSON con las fechas que el equipo ha cambiado (ver nucleo/temporadas.py).
    calendario_fondos: Mapped[str] = mapped_column(Text, default="")
    # App de clientas: programa de puntos y amigas (ver nucleo/fidelidad.py)
    fid_activa: Mapped[bool] = mapped_column(Boolean, default=False)
    fid_desde: Mapped[date | None] = mapped_column(Date)
    fid_puntos_por_euro: Mapped[int] = mapped_column(Integer, default=1)
    fid_puntos_premio: Mapped[int] = mapped_column(Integer, default=100)
    fid_premio_euros: Mapped[int] = mapped_column(Integer, default=10)
    fid_puntos_amiga: Mapped[int] = mapped_column(Integer, default=50)


class MovimientoPuntos(Base):
    """Puntos que no salen de las ventas: canjes (negativos) y premios por invitar a una amiga."""
    __tablename__ = "movimientos_puntos"
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id"), index=True)
    puntos: Mapped[int] = mapped_column(Integer)
    motivo: Mapped[str] = mapped_column(String(20))  # canje | amiga | ajuste
    ref_clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"))  # la amiga invitada / quien invitó
    nota: Mapped[str] = mapped_column(String(300), default="")
    usuario: Mapped[str] = mapped_column(String(80), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class ReglaInstagram(Base):
    """Palabra clave de comentarios de Instagram («LÁSER») y lo que se contesta, editable desde Marketing."""
    __tablename__ = "reglas_instagram"
    id: Mapped[int] = mapped_column(primary_key=True)
    palabra: Mapped[str] = mapped_column(String(40), unique=True)
    respuesta_publica: Mapped[str] = mapped_column(Text, default="")
    mensaje_privado: Mapped[str] = mapped_column(Text, default="")
    activa: Mapped[bool] = mapped_column(Boolean, default=True)


class ComentarioInstagram(Base):
    """Comentarios que llegaron por el webhook (uno por id, para no contestar dos veces)."""
    __tablename__ = "comentarios_instagram"
    id: Mapped[int] = mapped_column(primary_key=True)
    comentario_id: Mapped[str] = mapped_column(String(100), unique=True)
    igsid: Mapped[str] = mapped_column(String(60), default="")
    usuario: Mapped[str] = mapped_column(String(100), default="")
    texto: Mapped[str] = mapped_column(Text, default="")
    regla_id: Mapped[int | None] = mapped_column(ForeignKey("reglas_instagram.id", ondelete="SET NULL"))
    palabra: Mapped[str] = mapped_column(String(40), default="")
    estado: Mapped[str] = mapped_column(String(20), default="sin_regla")  # respondido | parcial | error | sin_regla
    detalle: Mapped[str] = mapped_column(Text, default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)


class ResenaPedida(Base):
    """A quién se le pidió reseña por WhatsApp (para no pedírsela otra vez en unos meses)."""
    __tablename__ = "resenas_pedidas"
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    cita_id: Mapped[int | None] = mapped_column(ForeignKey("citas.id", ondelete="SET NULL"))
    pedida_por: Mapped[str] = mapped_column(String(120), default="")
    pedida_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)


class TarjetaRegalo(Base):
    """Tarjeta regalo con código y saldo. El cobro sigue en Koibox (Nueva venta › Tarjetas regalo) hasta la fase 4;
    aquí se lleva el código, para quién es, lo que le queda y cada canje."""
    __tablename__ = "tarjetas_regalo"
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(20), unique=True)
    importe: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    saldo: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    # Si regala un servicio en vez de dinero (texto libre: «Limpieza facial»)
    servicio: Mapped[str] = mapped_column(String(200), default="")
    de: Mapped[str] = mapped_column(String(200), default="")
    para: Mapped[str] = mapped_column(String(200), default="")
    movil_para: Mapped[str] = mapped_column(String(30), default="")
    mensaje: Mapped[str] = mapped_column(Text, default="")
    caduca: Mapped[date | None] = mapped_column(Date)
    anulada: Mapped[bool] = mapped_column(Boolean, default=False)
    creada_por: Mapped[str] = mapped_column(String(120), default="")
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    # Pedidas por la web: servicios elegidos (JSON), quién la paga, su pago y su vídeo personalizado
    servicios: Mapped[str] = mapped_column(Text, default="")
    pagador_nombre: Mapped[str] = mapped_column(String(200), default="")
    pagador_movil: Mapped[str] = mapped_column(String(30), default="")
    pagador_email: Mapped[str] = mapped_column(String(200), default="")
    pago_token: Mapped[str] = mapped_column(String(40), default="", index=True)
    estado_pago: Mapped[str] = mapped_column(String(12), default="")  # "" (hecha en el centro) | pendiente | pagada
    # Mientras sea None la tarjeta está en la cuenta de quien la paga; el centro la asigna a la clienta que la recibe
    asignada_clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id", ondelete="SET NULL"))
    video: Mapped[bytes | None] = mapped_column(LargeBinary)
    video_enviado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    movimientos: Mapped[list["MovimientoTarjetaRegalo"]] = relationship(
        back_populates="tarjeta", cascade="all, delete-orphan", order_by="MovimientoTarjetaRegalo.id")


class MovimientoTarjetaRegalo(Base):
    __tablename__ = "movimientos_tarjeta_regalo"
    id: Mapped[int] = mapped_column(primary_key=True)
    tarjeta_id: Mapped[int] = mapped_column(ForeignKey("tarjetas_regalo.id", ondelete="CASCADE"), index=True)
    tipo: Mapped[str] = mapped_column(String(20))  # alta | canje | anulacion
    importe: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    nota: Mapped[str] = mapped_column(String(300), default="")
    por: Mapped[str] = mapped_column(String(120), default="")
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    tarjeta: Mapped[TarjetaRegalo] = relationship(back_populates="movimientos")


class UnionClienta(Base):
    """Una unión de fichas duplicadas. `detalle` (JSON) guarda lo necesario para deshacerla."""
    __tablename__ = "uniones_clientas"
    id: Mapped[int] = mapped_column(primary_key=True)
    principal_id: Mapped[int] = mapped_column(ForeignKey("clientas.id"), index=True)
    absorbida_id: Mapped[int] = mapped_column(ForeignKey("clientas.id"), index=True)
    por: Mapped[str] = mapped_column(String(120), default="")
    motivo: Mapped[str] = mapped_column(String(300), default="")
    detalle: Mapped[str] = mapped_column(Text, default="{}")
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    deshecha_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ParejaRevisada(Base):
    """Par de fichas que el equipo ya miró y NO son la misma persona (no vuelve a proponerse). a_id < b_id."""
    __tablename__ = "parejas_revisadas"
    __table_args__ = (UniqueConstraint("a_id", "b_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    a_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    b_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    por: Mapped[str] = mapped_column(String(120), default="")
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class CorreoQuitado(Base):
    """Correo que se quitó de una ficha por estar puesto por error (el de otra clienta). Guarda el original para
    deshacer y evita que la sincronización con Koibox lo vuelva a poner."""
    __tablename__ = "correos_quitados"
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(200))
    motivo: Mapped[str] = mapped_column(String(300), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class VinculoClienta(Base):
    """«`clienta` es <tipo> de `otra`». El inverso (hijo/a ↔ madre/padre) se calcula al leer."""
    __tablename__ = "vinculos_clientas"
    __table_args__ = (UniqueConstraint("clienta_id", "otra_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    otra_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), index=True)
    tipo: Mapped[str] = mapped_column(String(20))
    nota: Mapped[str] = mapped_column(String(300), default="")
    por: Mapped[str] = mapped_column(String(120), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


# --- Tickets propios (factura simplificada) y registro de eventos del sistema de facturación ---------
# Requisitos del RD 1007/2023 (sistemas informáticos de facturación): registros que no se pueden modificar ni
# borrar, encadenados con una huella SHA-256, y un registro de eventos también encadenado. Ver app/nucleo/tickets.py.

class AjustesTickets(Base):
    """Una sola fila (id 1). `activo` es el interruptor de emisión de tickets propios (apagado hasta el corte con Koibox)."""
    __tablename__ = "ajustes_tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=False)
    nif: Mapped[str] = mapped_column(String(20), default="")
    razon_social: Mapped[str] = mapped_column(String(200), default="")
    nombre_comercial: Mapped[str] = mapped_column(String(120), default="Selfie Beauty")
    domicilio: Mapped[str] = mapped_column(String(300), default="")
    serie_ticket: Mapped[str] = mapped_column(String(6), default="T")
    serie_rectificativa: Mapped[str] = mapped_column(String(6), default="R")
    pie: Mapped[str] = mapped_column(String(300), default="")
    con_qr: Mapped[bool] = mapped_column(Boolean, default=False)
    activado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AjustesHoja(Base):
    """Una sola fila (id 1): clave de la cuenta de servicio de Google (JSON cifrado) para la hoja de la gestoría."""
    __tablename__ = "ajustes_hoja"
    id: Mapped[int] = mapped_column(primary_key=True)
    credenciales: Mapped[str] = mapped_column(Text, default="")
    subida_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContadorTicket(Base):
    """Último número de cada serie (y una fila «_cadena» que serializa la cadena de huellas)."""
    __tablename__ = "contadores_ticket"
    serie: Mapped[str] = mapped_column(String(10), primary_key=True)
    ultimo: Mapped[int] = mapped_column(Integer, default=0)


class TicketPropio(Base):
    """Registro de facturación de un ticket (F2, factura simplificada) o de su rectificativa (R5). Inalterable:
    no se actualiza ni se borra nunca (lo impiden el ORM y, en la base de datos, un disparador)."""
    __tablename__ = "tickets_propios"
    id: Mapped[int] = mapped_column(primary_key=True)
    serie: Mapped[str] = mapped_column(String(10))
    numero: Mapped[int] = mapped_column(Integer)
    numero_serie: Mapped[str] = mapped_column(String(30), unique=True)  # «T-000123»
    tipo: Mapped[str] = mapped_column(String(4))  # F2 | R5
    fecha: Mapped[date] = mapped_column(Date, index=True)  # fecha de expedición
    fecha_hora: Mapped[str] = mapped_column(String(40))  # momento de generación con huso: «2026-12-19T15:25:26+01:00»
    venta_id: Mapped[int | None] = mapped_column(ForeignKey("ventas.id", ondelete="RESTRICT"), index=True)
    rectifica_id: Mapped[int | None] = mapped_column(ForeignKey("tickets_propios.id", ondelete="RESTRICT"), index=True)
    motivo: Mapped[str] = mapped_column(String(300), default="")
    importe_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    cuota_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    desglose: Mapped[list] = mapped_column(JSON, default=list)  # [{iva, base, cuota}]
    lineas: Mapped[list] = mapped_column(JSON, default=list)
    pagos: Mapped[list] = mapped_column(JSON, default=list)
    emisor: Mapped[dict] = mapped_column(JSON, default=dict)  # {nif, razon_social, domicilio}
    emitido_por: Mapped[str] = mapped_column(String(120), default="")
    huella_anterior: Mapped[str] = mapped_column(String(64), default="")
    huella: Mapped[str] = mapped_column(String(64))
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    __table_args__ = (UniqueConstraint("serie", "numero", name="uq_ticket_serie_numero"),)


class EventoSif(Base):
    """Registro de eventos del sistema de facturación (activación, cambios de datos, cierres, verificaciones...).
    Inalterable y encadenado como los tickets."""
    __tablename__ = "eventos_sif"
    id: Mapped[int] = mapped_column(primary_key=True)
    fecha_hora: Mapped[str] = mapped_column(String(40))
    tipo: Mapped[str] = mapped_column(String(40), index=True)
    detalle: Mapped[str] = mapped_column(Text, default="")
    usuaria: Mapped[str] = mapped_column(String(120), default="")
    huella_anterior: Mapped[str] = mapped_column(String(64), default="")
    huella: Mapped[str] = mapped_column(String(64))
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


def _inalterable(mapper, conexion, objeto):
    raise ValueError("Los registros de facturación no se pueden modificar ni borrar")


for _modelo in (TicketPropio, EventoSif):
    event.listen(_modelo, "before_update", _inalterable)
    event.listen(_modelo, "before_delete", _inalterable)


# --- Histórico de Flowww (programa anterior a Koibox, 2022-2023) ----------------------------------
# Se guarda aparte de las ventas de Koibox: son otro periodo y otro origen, y no se suman a ellas sin
# comprobar fechas. Los datos originales se conservan tal cual vinieron.

class FlowwwClienta(Base):
    """Ficha de Flowww y su enlace (si se pudo hacer con seguridad) con una ficha de OlivIA."""
    __tablename__ = "flowww_clientas"
    id_flowww: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    nombre: Mapped[str] = mapped_column(String(120), default="")
    apellido1: Mapped[str] = mapped_column(String(120), default="")
    apellido2: Mapped[str] = mapped_column(String(120), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    movil_normalizado: Mapped[str] = mapped_column(String(20), default="", index=True)
    fecha_nacimiento: Mapped[date | None] = mapped_column(Date)
    fecha_alta: Mapped[date | None] = mapped_column(Date)
    facturacion_total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    notas: Mapped[str] = mapped_column(Text, default="")
    en_listado: Mapped[bool] = mapped_column(Boolean, default=False)
    # vinculada | dudosa | sin_vincular
    estado: Mapped[str] = mapped_column(String(20), default="sin_vincular", index=True)
    motivo: Mapped[str] = mapped_column(String(200), default="")
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"), index=True)
    candidata_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id"))
    # Decisión tomada por una persona del equipo: una nueva importación no la toca
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    revisada_por: Mapped[str] = mapped_column(String(120), default="")
    revisada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FlowwwLinea(Base):
    """Una línea de ticket de Flowww (un ticket tiene varias: no cuentan como ventas distintas)."""
    __tablename__ = "flowww_lineas"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket: Mapped[str] = mapped_column(String(30), index=True)
    fecha: Mapped[date | None] = mapped_column(Date, index=True)
    hora: Mapped[time | None] = mapped_column(Time)
    id_flowww: Mapped[int | None] = mapped_column(Integer, index=True)
    familia: Mapped[str] = mapped_column(String(400), default="")
    producto: Mapped[str] = mapped_column(String(500), default="")
    tipo: Mapped[str] = mapped_column(String(40), default="")
    unidades: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    base: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    iva: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    vendedor: Mapped[str] = mapped_column(String(60), default="")
    profesional: Mapped[str] = mapped_column(String(60), default="")
    vendedor_original: Mapped[str] = mapped_column(String(80), default="")
    profesional_original: Mapped[str] = mapped_column(String(80), default="")
    sesion: Mapped[int | None] = mapped_column(Integer)
    rectificada: Mapped[bool] = mapped_column(Boolean, default=False)


class FlowwwPago(Base):
    __tablename__ = "flowww_pagos"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket: Mapped[str] = mapped_column(String(30), index=True)
    fecha: Mapped[date | None] = mapped_column(Date, index=True)
    id_flowww: Mapped[int | None] = mapped_column(Integer, index=True)
    forma_pago: Mapped[str] = mapped_column(String(60), default="")
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)


class FacturacionMensual(Base):
    """Serie histórica mensual (FACTURACIONES ANUALES.xls), IVA incluido. `fiscal`: no se usa para la serie de ventas."""
    __tablename__ = "facturacion_mensual"
    __table_args__ = (UniqueConstraint("anio", "mes", "fiscal"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    anio: Mapped[int] = mapped_column(Integer, index=True)
    mes: Mapped[int] = mapped_column(Integer)
    importe: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    fiscal: Mapped[bool] = mapped_column(Boolean, default=False)
    nota: Mapped[str] = mapped_column(String(200), default="")


class FacturacionFamilia(Base):
    __tablename__ = "facturacion_familia"
    id: Mapped[int] = mapped_column(primary_key=True)
    anio: Mapped[int] = mapped_column(Integer, index=True)
    familia: Mapped[str] = mapped_column(String(40))
    importe: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))


# --- Buzón de documentos -----------------------------------------------------------
# Carpeta única donde se sueltan facturas, nóminas, partes de baja… La IA decide qué son, cada uno sigue su camino
# (factura → borrador de inventario/gastos, nómina o baja → perfil cifrado) y el original queda archivado por trimestre.

class DocumentoBuzon(Base):
    __tablename__ = "buzon_documentos"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre_original: Mapped[str] = mapped_column(String(200), default="")
    nombre_final: Mapped[str] = mapped_column(String(200), default="")  # renombrado: «2026-12-03 Proveedor F-118.pdf»
    ruta: Mapped[str] = mapped_column(String(160), default="", index=True)  # «2026/T4/Facturas de proveedores»
    huella: Mapped[str] = mapped_column(String(64), index=True)  # SHA-256 del archivo: evita subirlo dos veces
    tipo_mime: Mapped[str] = mapped_column(String(80), default="")
    bytes_originales: Mapped[int] = mapped_column(Integer, default=0)
    datos: Mapped[bytes] = mapped_column(LargeBinary)
    cifrado: Mapped[bool] = mapped_column(Boolean, default=False)
    tipo: Mapped[str] = mapped_column(String(20), default="otro", index=True)
    estado: Mapped[str] = mapped_column(String(12), default="revisar", index=True)  # hecho | revisar | error
    nota: Mapped[str] = mapped_column(String(500), default="")
    fecha_doc: Mapped[date | None] = mapped_column(Date)
    emisor: Mapped[str] = mapped_column(String(160), default="")
    profesional_id: Mapped[int | None] = mapped_column(ForeignKey("profesionales.id", ondelete="SET NULL"))
    extra: Mapped[dict] = mapped_column(JSON, default=dict)  # lo leído por la IA: número, mes de la nómina, fechas de la baja…
    ref_tipo: Mapped[str] = mapped_column(String(20), default="")  # factura | personal
    ref_id: Mapped[int | None] = mapped_column(Integer)
    subido_por: Mapped[str] = mapped_column(String(80), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class DropboxConexion(Base):
    """Cuenta de Dropbox conectada al Buzón. rol «entrada»: carpeta que OlivIA vigila (llegan los documentos);
    rol «salida»: carpeta donde OlivIA deja los documentos ya renombrados y archivados. Puede haber varias de cada.
    El refresh token va cifrado."""
    __tablename__ = "dropbox_conexion"
    id: Mapped[int] = mapped_column(primary_key=True)
    rol: Mapped[str] = mapped_column(String(10), default="salida")
    contenido: Mapped[str] = mapped_column(String(12), default="escaneadas")  # solo salida: escaneadas | laboral | otras
    refresh_token: Mapped[str] = mapped_column(Text, default="")
    cuenta: Mapped[str] = mapped_column(String(160), default="")
    carpeta: Mapped[str] = mapped_column(String(300), default="")
    estado_oauth: Mapped[str] = mapped_column(String(60), default="")
    estado_oauth_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conectada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_error: Mapped[str] = mapped_column(String(300), default="")


class DropboxEnvio(Base):
    """Documento del Buzón ya copiado a una cuenta de salida."""
    __tablename__ = "dropbox_envios"
    id: Mapped[int] = mapped_column(primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("buzon_documentos.id", ondelete="CASCADE"), index=True)
    conexion_id: Mapped[int] = mapped_column(ForeignKey("dropbox_conexion.id", ondelete="CASCADE"), index=True)
    enviado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class PagoRedsys(Base):
    """Enlace de pago del TPV virtual (Redsys): señal, bono, tarjeta regalo… El estado lo fija la notificación firmada del banco."""
    __tablename__ = "pagos_redsys"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)
    pedido: Mapped[str] = mapped_column(String(12), unique=True)  # Ds_Merchant_Order
    importe_cent: Mapped[int] = mapped_column(Integer)
    concepto: Mapped[str] = mapped_column(String(120), default="")
    tipo: Mapped[str] = mapped_column(String(20), default="otro")  # senal | bono | tarjeta_regalo | otro
    clienta_id: Mapped[int | None] = mapped_column(ForeignKey("clientas.id", ondelete="SET NULL"), index=True)
    estado: Mapped[str] = mapped_column(String(12), default="pendiente")  # pendiente | pagado | denegado | anulado
    entorno: Mapped[str] = mapped_column(String(10), default="pruebas")
    autorizacion: Mapped[str] = mapped_column(String(20), default="")
    codigo_respuesta: Mapped[str] = mapped_column(String(10), default="")
    creado_por: Mapped[str] = mapped_column(String(80), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    pagado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    condiciones_version: Mapped[str] = mapped_column(String(20), default="")
    condiciones_aceptadas: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    excepcion: Mapped[str] = mapped_column(String(20), default="")  # devolver | conservar_credito
    excepcion_motivo: Mapped[str] = mapped_column(String(300), default="")
    excepcion_por: Mapped[str] = mapped_column(String(80), default="")
    excepcion_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promo_codigo: Mapped[str] = mapped_column(String(30), default="")
    promo_descuento_precio_cent: Mapped[int] = mapped_column(Integer, default=0)  # rebaja sobre el precio del tratamiento (para Caja)
    # Señal de una cita concreta (nucleo.senal_cita): cita que se confirma al pagar y, si hay retención, hora en que el hueco se libera
    cita_id: Mapped[int | None] = mapped_column(Integer, index=True)
    libera_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    enviado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # cuándo se mandó el enlace por WhatsApp




class FlowwwEquivalencia(Base):
    """A qué servicio de OlivIA corresponde cada servicio de Flowww. `metodo`: exacto | similar (propuesta, pide
    confirmación) | manual (decidida por una persona; una nueva importación no la toca) | ninguno."""
    __tablename__ = "flowww_equivalencias"
    __table_args__ = (UniqueConstraint("producto", "familia"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    producto: Mapped[str] = mapped_column(String(500))
    familia: Mapped[str] = mapped_column(String(400), default="")
    servicio_id: Mapped[int | None] = mapped_column(ForeignKey("servicios.id"))
    metodo: Mapped[str] = mapped_column(String(12), default="ninguno", index=True)
    confirmada: Mapped[bool] = mapped_column(Boolean, default=False)
    por: Mapped[str] = mapped_column(String(120), default="")


# --- Proveedores ----------------------------------------------------------------------
# Dos tipos (david 2026-12-20): «inventario» (compras de producto: sus facturas suman las líneas al stock) y «gastos»
# (luz, teléfono, gestoría…: solo gasto). Los dos cuentan como gasto. El tipo clasifica sus facturas solo, en el Buzón y
# en el escáner; se aprende de lo que se confirma y se puede cambiar en Catálogo › Productos › Escanear factura › Proveedores.

class Proveedor(Base):
    __tablename__ = "proveedores"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(160))
    clave: Mapped[str] = mapped_column(String(160), unique=True)  # nombre en minúsculas y sin espacios de más
    tipo: Mapped[str] = mapped_column(String(12), default="inventario")  # inventario | gastos
    categoria: Mapped[str] = mapped_column(String(40), default="producto")  # categoría de gasto (fija «producto» en inventario)
    cif: Mapped[str] = mapped_column(String(20), default="")  # se aprende de las facturas confirmadas
    frecuencia: Mapped[str] = mapped_column(String(8), default="estable")  # estable (compra recurrente) | paso (compra puntual)
    # Nombres con que este proveedor aparece en el extracto del banco (claves sin números, como las reglas del banco)
    alias: Mapped[list] = mapped_column(JSON, default=list)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class Campana(Base):
    """Una campaña de marketing del calendario: la propone OlivIA (fechas comerciales, festivos e histórico de
    ventas) o la crea el equipo. De ella salen los anuncios (feed, story, cartel, banner web y vídeo)."""
    __tablename__ = "campanas"
    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(60), unique=True)  # «madre-2027»: evita proponerla dos veces
    tipo: Mapped[str] = mapped_column(String(20), default="fecha")  # fecha | empuje | manual
    titulo: Mapped[str] = mapped_column(String(160))
    evento: Mapped[date | None] = mapped_column(Date)  # el día señalado (Día de la Madre...)
    inicio: Mapped[date] = mapped_column(Date, index=True)
    fin: Mapped[date] = mapped_column(Date)
    foco: Mapped[str] = mapped_column(String(160), default="")  # servicio o categoría que se anuncia
    foto: Mapped[str] = mapped_column(String(40), default="")  # clave de foto del centro (estetica-facial...)
    gancho: Mapped[str] = mapped_column(String(160), default="")  # titular del anuncio
    texto: Mapped[str] = mapped_column(Text, default="")  # texto del post / mensaje
    oferta: Mapped[str] = mapped_column(String(120), default="")  # «2.ª sesión −20 %»: la decide el equipo
    motivo: Mapped[str] = mapped_column(Text, default="")  # por qué se propone (histórico, festivo)
    datos: Mapped[dict] = mapped_column(JSON, default=dict)
    estado: Mapped[str] = mapped_column(String(12), default="propuesta")  # propuesta | aprobada | descartada
    web: Mapped[bool] = mapped_column(Boolean, default=False)  # banner en la web mientras dura
    foto_propia: Mapped[bytes | None] = mapped_column(LargeBinary)  # foto subida por el equipo (JPEG ≤ 1600 px)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class AjustesContactos(Base):
    """Una sola fila (id 1): conexión con Google Contactos. Cliente OAuth y refresh token, cifrados."""
    __tablename__ = "ajustes_contactos"
    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_oauth: Mapped[str] = mapped_column(Text, default="")  # JSON {client_id, client_secret} cifrado
    refresh_token: Mapped[str] = mapped_column(Text, default="")  # cifrado
    cuenta: Mapped[str] = mapped_column(String(160), default="")
    grupo: Mapped[str] = mapped_column(String(80), default="")  # resourceName del grupo «Clientas OlivIA»
    estado_oauth: Mapped[str] = mapped_column(String(60), default="")
    estado_oauth_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conectada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_error: Mapped[str] = mapped_column(String(300), default="")
    ultima_pasada: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContactoGoogle(Base):
    """Contacto de Google creado por OlivIA para una clienta (solo se toca lo que está aquí)."""
    __tablename__ = "contactos_google"
    id: Mapped[int] = mapped_column(primary_key=True)
    clienta_id: Mapped[int] = mapped_column(ForeignKey("clientas.id", ondelete="CASCADE"), unique=True)
    recurso: Mapped[str] = mapped_column(String(80), default="")  # people/c123…
    etag: Mapped[str] = mapped_column(String(80), default="")
    huella: Mapped[str] = mapped_column(String(64), default="")


# --- Clave API para conectar programas externos (como la de Koibox) ------------------------------------------------

class ClaveApi(Base):
    """Una sola clave activa a la vez. Solo se guarda su huella (SHA-256): la clave en claro se enseña al crearla."""
    __tablename__ = "claves_api"
    id: Mapped[int] = mapped_column(primary_key=True)
    huella: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefijo: Mapped[str] = mapped_column(String(16))  # primeros caracteres, para reconocerla
    ambito: Mapped[str] = mapped_column(String(10), default="externo", server_default="externo")  # externo | total
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    creada_por: Mapped[str] = mapped_column(String(80), default="")
    revocada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_uso: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    usos: Mapped[int] = mapped_column(Integer, default=0)


class UsoClaveApi(Base):
    """Registro de cada petición hecha con la clave."""
    __tablename__ = "usos_clave_api"
    id: Mapped[int] = mapped_column(primary_key=True)
    clave_id: Mapped[int] = mapped_column(ForeignKey("claves_api.id", ondelete="CASCADE"), index=True)
    cuando: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    metodo: Mapped[str] = mapped_column(String(8))
    ruta: Mapped[str] = mapped_column(String(200))
    estado: Mapped[int] = mapped_column(Integer)
    ip: Mapped[str] = mapped_column(String(64), default="")


class Traduccion(Base):
    """Traducción de un texto de la web o de las reservas (la clave es el texto en español, normalizado). Ver traducciones.py."""
    __tablename__ = "traducciones"
    __table_args__ = (UniqueConstraint("ambito", "idioma", "clave_hash"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ambito: Mapped[str] = mapped_column(String(16), index=True)   # «web» o «reservas»
    idioma: Mapped[str] = mapped_column(String(4))                # «en» o «fr»
    clave_hash: Mapped[str] = mapped_column(String(40))           # sha1 de la clave (para la restricción única)
    clave: Mapped[str] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text, default="")
    editado: Mapped[bool] = mapped_column(Boolean, default=False)  # corregido a mano: no se vuelve a traducir solo
    actualizada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class CodigoPromo(Base):
    """Código promocional: % o importe fijo sobre el precio del tratamiento. Se canjea en la página de pago (/pagar)."""
    __tablename__ = "codigos_promo"
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(30), unique=True)  # siempre en mayúsculas
    tipo: Mapped[str] = mapped_column(String(3), default="pct")  # pct | eur
    valor: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    caduca: Mapped[date | None] = mapped_column(Date)
    max_usos: Mapped[int | None] = mapped_column(Integer)
    usos: Mapped[int] = mapped_column(Integer, default=0)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    nota: Mapped[str] = mapped_column(String(120), default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
