"""Copia de Koibox al núcleo, en modo SOLO LECTURA.

Reglas de Koibox (docs.koibox.cloud, "Responsible use" y AGENTS.md) que esto respeta:
- Solo endpoints documentados, y aquí solo GET: el núcleo nunca escribe en Koibox.
- Nada de descargas masivas: se piden ventanas de fechas, con pausas entre páginas.
- Páginas de 50 como máximo, siguiendo `next` hasta que sea null.
- Reintento solo en 429 (esperando Retry-After), 5xx y errores de red.

La API no deja pedir "lo cambiado desde ayer", así que la copia combina:
avisos de Koibox (webhooks, ver api.py), un repaso corto de las citas próximas
y un repaso largo cada noche (ver planificador.py).
"""

from __future__ import annotations

import logging
import re
import time as reloj
import unicodedata
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from .cifrado import Cifrador
from .fichas_producto import poner_ficha
from .unificar import unificar_combinados
from .uva import UVA, aplicar_uva, nombre_interno
from .modelos import (Bloqueo, Categoria, color_de_familia, Cita, Clienta, CorreoQuitado, EstadoCita, Horario, FaseServicio, PasoCombinado, Producto,
                      MovimientoCaja, Profesional, Recurso, Servicio, ServicioCombinado, Sincronizacion, Venta,
                      ahora)

log = logging.getLogger("selfie.nucleo.sync")

# Campos de la ficha de Koibox que solo se guardan cifrados (ver cifrado.py)
CAMPOS_PRIVADOS = ("informacion_clinica", "dni")
DIAS_SEMANA = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")


# Palabras que indican un posible dato de salud en las notas de una ficha.
# Se buscan sin tildes y en minúsculas; solo se cuentan, el texto no se guarda.
PALABRAS_SALUD = {
    "alergia": r"alergi|alergic",
    "embarazo o lactancia": r"embaraz|lactan|gestacion",
    "medicacion": r"medicac|medicament|pastilla|toma \w+ ?mg|antibiotic|anticoagul|sintrom|roacutan|isotretino",
    "contraindicacion": r"contraindic",
    "enfermedad o diagnostico": r"diabet|hipertens|tension alta|cancer|oncolog|quimio|epileps|tiroid|"
                                r"lupus|psoriasis|dermatitis|rosacea|herpes|vitiligo|enfermedad",
    "cirugia o implantes": r"cirugi|operad|operacion|marcapasos|protesis|implante|placa metal",
    "piel o reacciones": r"reaccion|irritac|quemadur|manchas? por|sensibilidad",
}


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


def _aplanar(valor) -> str:
    """Todo el texto de un campo que puede ser texto, lista u objeto."""
    if valor is None or isinstance(valor, bool):
        return ""
    if isinstance(valor, dict):
        return " ".join(_aplanar(v) for v in valor.values())
    if isinstance(valor, list):
        return " ".join(_aplanar(v) for v in valor)
    return str(valor).strip()


def _claves_con_dato(valor, prefijo: str = "") -> list[str]:
    """Nombres de los apartados con algo escrito (los nombres de campo, nunca su contenido)."""
    if not isinstance(valor, dict):
        return []
    claves = []
    for k, v in valor.items():
        nombre = f"{prefijo}{k}"
        if isinstance(v, dict):
            claves += _claves_con_dato(v, nombre + ".")
        elif _aplanar(v):
            claves.append(nombre)
    return claves


def revisar_texto(texto: str) -> list[str]:
    """Qué grupos de PALABRAS_SALUD aparecen en el texto."""
    limpio = _sin_tildes(texto)
    return [grupo for grupo, patron in PALABRAS_SALUD.items() if re.search(patron, limpio)]


class KoiboxLecturaError(Exception):
    pass


class LectorKoibox:
    """Cliente de Koibox que solo sabe leer (GET)."""

    def __init__(self, api_key: str, base_url: str = "https://api.koibox.cloud/api",
                 http: httpx.Client | None = None, pausa: float = 0.3):
        # Koibox puede redirigir (p. ej. a la ruta con "/" final o de http a https)
        self._http = http or httpx.Client(timeout=30.0, follow_redirects=True)
        self._base = base_url.rstrip("/")
        self._cabeceras = {"X-Koibox-Key": api_key, "User-Agent": "selfie-nucleo/1.0"}
        self._pausa = pausa
        self.peticiones = 0

    def get(self, ruta_o_url: str, params: dict | list | None = None) -> object:
        url = ruta_o_url if ruta_o_url.startswith("http") else f"{self._base}/{ruta_o_url.lstrip('/')}"
        for intento in range(5):
            self.peticiones += 1
            try:
                r = self._http.get(url, headers=self._cabeceras, params=params)
            except httpx.TransportError as e:
                if intento == 4:
                    raise KoiboxLecturaError(f"Koibox GET {url}: {type(e).__name__}") from e
                reloj.sleep(2 ** intento)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if intento == 4:
                    break
                espera = r.headers.get("Retry-After", "")
                reloj.sleep(min(int(espera), 60) if espera.isdigit() else 2 ** intento)
                continue
            if r.status_code >= 400:
                raise KoiboxLecturaError(f"Koibox GET {url} -> {r.status_code}: {r.text[:200]}")
            try:
                return r.json()
            except ValueError:
                raise KoiboxLecturaError(
                    f"Koibox GET {r.request.url} -> {r.status_code} sin JSON "
                    f"({r.headers.get('content-type', '?')}): {r.text[:120]!r}") from None
        raise KoiboxLecturaError(f"Koibox GET {url}: sin respuesta tras varios intentos")

    def lista(self, ruta: str, params: dict | None = None) -> list[dict]:
        """Recorre todas las páginas siguiendo `next`."""
        resultados: list[dict] = []
        datos = self.get(ruta, {**(params or {}), "limit": 50})
        while True:
            resultados.extend(datos.get("results", []))
            siguiente = datos.get("next")
            if not siguiente:
                return resultados
            if self._pausa:
                reloj.sleep(self._pausa)
            datos = self.get(siguiente)


# --- Conversión de datos de Koibox ----------------------------------------

def _id(valor) -> int | None:
    """Koibox da unas veces el id y otras un objeto ({"id"} o {"value", "text"})."""
    if isinstance(valor, dict):
        valor = valor.get("id", valor.get("value"))
    try:
        return int(valor) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _txt(valor) -> str:
    return "" if valor is None else str(valor).strip()


def _fecha(valor) -> date | None:
    try:
        return date.fromisoformat(str(valor)[:10]) if valor else None
    except ValueError:
        return None


def _hora(valor) -> time | None:
    try:
        return time.fromisoformat(str(valor)[:8]) if valor else None
    except ValueError:
        return None


def _minutos(valor) -> int:
    if not valor:
        return 0
    try:
        partes = [int(p) for p in str(valor).split(":")]
    except ValueError:
        return 0
    return partes[0] * 60 + (partes[1] if len(partes) > 1 else 0)


def _dinero(valor) -> Decimal | None:
    try:
        return Decimal(str(valor)).quantize(Decimal("0.01")) if valor not in (None, "") else None
    except InvalidOperation:
        return None


def normalizar_movil(movil: str | None, prefijo: str = "34") -> str:
    """'600 11 12 22', '+34600111222' o '0034600111222' -> '34600111222'."""
    digitos = "".join(c for c in str(movil or "") if c.isdigit())
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if len(digitos) == 9 and digitos[0] in "6789":
        digitos = prefijo + digitos
    return digitos


def _momento(valor) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00")) if valor else None
    except ValueError:
        return None


def tipo_movimiento(m: dict) -> str:
    """Tipo de un movimiento de caja de Koibox, según a qué va unido. Un abono de deuda va unido también a su
    venta, así que la deuda se mira antes; «Eliminada deuda…» no mueve dinero."""
    texto = _sin_tildes(_txt(m.get("descripcion"))).lower()
    if texto.startswith("eliminada deuda"):
        return "otro"
    if m.get("deuda") or m.get("tarjeta_regalo_pago_deuda") or "para deuda" in texto:
        return "deuda"
    for campo, tipo in (("venta", "venta"), ("ingreso", "ingreso"),
                        ("extraccion", "extraccion"), ("cuota", "cuota")):
        if m.get(campo):
            return tipo
    if "initial" in texto or "apertura" in texto or "caja inicial" in texto:
        return "apertura"
    return "otro"


def _por_koibox(sesion: Session, modelo, koibox_id: int | None):
    if koibox_id is None:
        return None
    return sesion.scalar(select(modelo).where(modelo.koibox_id == koibox_id))


def _obtener(sesion: Session, modelo, koibox_id: int, **valores):
    """Busca por koibox_id; si no está, lo crea. Actualiza los valores dados."""
    fila = _por_koibox(sesion, modelo, koibox_id)
    if fila is None:
        fila = modelo(koibox_id=koibox_id, **valores)
        sesion.add(fila)
        sesion.flush()
    else:
        for k, v in valores.items():
            setattr(fila, k, v)
    return fila


def _recurso(sesion: Session, ref) -> Recurso | None:
    """Recurso de Koibox ({"value", "text"}, {"id", "nombre"} o id). Si hay uno propio con el mismo
    nombre y sin koibox_id (creado al importar), se adopta en vez de duplicarlo."""
    kid = _id(ref)
    if kid is None:
        return None
    nombre = _txt(ref.get("nombre") or ref.get("text")) if isinstance(ref, dict) else ""
    fila = _por_koibox(sesion, Recurso, kid)
    if fila is None and nombre:
        fila = sesion.scalar(select(Recurso).where(Recurso.koibox_id.is_(None), Recurso.eliminado.is_(False),
                                                   func.lower(Recurso.nombre) == nombre.lower()).limit(1))
        if fila is not None:
            fila.koibox_id = kid
    if fila is None:
        fila = Recurso(koibox_id=kid, nombre=nombre or f"Recurso {kid}")
        sesion.add(fila)
        sesion.flush()
    elif nombre and not fila.gestion_local:
        fila.nombre = nombre  # si se renombró o borró en OlivIA, manda OlivIA
    return fila


def _recursos(sesion: Session, lista) -> list[Recurso]:
    vistos = {}
    for ref in lista or []:
        r = _recurso(sesion, ref)
        if r is not None:
            vistos[r.id] = r
    return list(vistos.values())


class Sincronizador:
    def __init__(self, lector: LectorKoibox, sesiones: sessionmaker[Session],
                 profesionales_conocidas: dict[str, str] | None = None, cifrador: Cifrador | None = None):
        self.lector = lector
        # Sin cifrador, la información clínica y el DNI no se copian
        self.cifrador = cifrador
        self.sesiones = sesiones
        # EMPLEADAS_JSON del asistente: {"16792": "Marga", ...}
        self.profesionales_conocidas = profesionales_conocidas or {}

    # --- Registro de cada copia -------------------------------------------
    def _registrar(self, tipo: str, trabajo: Callable[[Session], int]) -> int:
        antes = self.lector.peticiones
        with self.sesiones() as sesion:
            registro = Sincronizacion(tipo=tipo)
            sesion.add(registro)
            sesion.commit()
            try:
                n = trabajo(sesion)
                registro.ok, registro.elementos = True, n
                sesion.commit()
            except Exception as e:
                sesion.rollback()
                registro.error = f"{type(e).__name__}: {e}"[:1000]
                log.exception("Falló la copia de %s desde Koibox", tipo)
                raise
            finally:
                registro.fin = ahora()
                registro.peticiones = self.lector.peticiones - antes
                sesion.add(registro)
                sesion.commit()
            return n

    # --- Profesionales ----------------------------------------------------
    def _profesional(self, sesion: Session, valor) -> Profesional | None:
        kid = _id(valor)
        if kid is None:
            return None
        fila = _por_koibox(sesion, Profesional, kid)
        nombre = _txt(valor.get("text")) if isinstance(valor, dict) else ""
        nombre = nombre_interno(self.profesionales_conocidas.get(str(kid)) or nombre)
        if fila is None:
            fila = Profesional(koibox_id=kid, nombre=nombre or f"Profesional {kid}")
            sesion.add(fila)
            sesion.flush()
        elif nombre:
            fila.nombre = nombre
        if fila.nombre == UVA:
            fila.activa = False  # el antiguo «Mostrador»: nunca es una columna de la agenda
        if isinstance(valor, dict) and valor.get("color"):
            fila.color = _txt(valor["color"])
        return fila

    def profesionales(self) -> int:
        """Da de alta las profesionales de EMPLEADAS_JSON (Koibox no tiene endpoint de empleados)."""
        def trabajo(sesion: Session) -> int:
            for kid, nombre in self.profesionales_conocidas.items():
                self._profesional(sesion, {"value": kid, "text": nombre})
            return len(self.profesionales_conocidas)
        return self._registrar("profesionales", trabajo)

    # --- Catálogo ---------------------------------------------------------
    def guardar_servicio(self, sesion: Session, s: dict) -> Servicio:
        categoria = None
        cat = s.get("categoria")
        if isinstance(cat, dict) and _id(cat) is not None:
            categoria = _obtener(sesion, Categoria, _id(cat),
                                 nombre=_txt(cat.get("nombre") or cat.get("text")),
                                 activa=bool(cat.get("is_active", True)))
        elif _id(cat) is not None:
            categoria = _por_koibox(sesion, Categoria, _id(cat))
        if categoria is not None and not categoria.color:
            categoria.color = color_de_familia(categoria.nombre)
        existente = _por_koibox(sesion, Servicio, int(s["id"]))
        if existente is not None and existente.gestion_local:
            return existente  # editado en OlivIA: manda OlivIA, la copia de Koibox no lo toca
        fila = _obtener(
            sesion, Servicio, int(s["id"]), nombre=_txt(s.get("nombre")), detalle=_txt(s.get("detalle")),
            precio=_dinero(s.get("precio")) or Decimal("0"), duracion_min=_minutos(s.get("duracion")),
            categoria_id=categoria.id if categoria else None, activo=bool(s.get("is_active", True)),
            online=bool(s.get("is_disponible_online")), descuento_online=int(s.get("descuento_online") or 0),
        )
        usuarios = s.get("users")
        if isinstance(usuarios, list):
            fila.profesionales = [p for p in (self._profesional(sesion, u) for u in usuarios) if p]
        if isinstance(s.get("recursos"), list):
            # Los recursos propios (sin koibox_id) que se le pusieron en OlivIA se mantienen
            # Los recursos que se gestionan en OlivIA (propios, o de Koibox editados/borrados aquí) se mantienen tal cual
            locales = [r for r in fila.recursos if r.koibox_id is None or r.gestion_local]
            fila.recursos = [r for r in _recursos(sesion, s["recursos"]) if not r.gestion_local] + locales
        return fila

    def catalogo(self) -> int:
        """Servicios, combinados y recursos. Cada parte se registra aparte: si una falla, las otras siguen."""
        def servicios(sesion: Session) -> int:
            n = 0
            for s in self.lector.lista("servicios/"):
                self.guardar_servicio(sesion, s)
                n += 1
            return n

        def combinados(sesion: Session) -> int:
            n = 0
            for c in self.lector.lista("servicios-combinados/"):
                self._guardar_combinado(sesion, c)
                n += 1
            return n

        def recursos(sesion: Session) -> int:
            n = 0
            for r in self.lector.lista("recursos"):
                fila = _recurso(sesion, {"id": r["id"], "nombre": r.get("nombre")})
                if fila.gestion_local:  # editado o borrado en OlivIA: manda OlivIA
                    n += 1
                    continue
                fila.capacidad = int(r.get("capacidad") or 1)
                fila.color = _txt(r.get("color"))[:20]
                fila.activo = bool(r.get("is_active", True))
                if isinstance(r.get("servicios"), list):
                    de_koibox = [x for x in (_por_koibox(sesion, Servicio, _id(v)) for v in r["servicios"]) if x]
                    fila.servicios = list({x.id: x for x in de_koibox + [x for x in fila.servicios
                                                                         if x.koibox_id is None]}.values())
                n += 1
            return n

        def productos(sesion: Session) -> int:
            n = 0
            for p in self.lector.lista("productos/"):
                self.guardar_producto(sesion, p)
                n += 1
            return n

        def unificar(sesion: Session) -> int:
            return len(unificar_combinados(sesion)["convertidos"])

        partes = (("catalogo", servicios), ("combinados", combinados), ("unificar", unificar),
                  ("recursos", recursos), ("productos", productos))
        total, fallos = 0, []
        for tipo, trabajo in partes:
            try:
                total += self._registrar(tipo, trabajo)
            except Exception as e:  # noqa: BLE001 - queda en sincronizaciones
                fallos.append(e)
        if len(fallos) == len(partes):
            raise fallos[0]
        return total

    def guardar_producto(self, sesion: Session, p: dict) -> Producto:
        """Producto de Koibox (API o línea de venta de la copia JSON). Solo pisa lo que trae."""
        fila = _por_koibox(sesion, Producto, int(p["id"]))
        if fila is None:
            fila = Producto(koibox_id=int(p["id"]), nombre="")
            sesion.add(fila)
        elif fila.gestion_local:  # editado o con stock movido en OlivIA: manda OlivIA
            return fila
        fila.nombre = _txt(p.get("nombre"))[:200] or fila.nombre or f"Producto {p['id']}"
        for campo, clave, largo in (("referencia", "referencia", 80), ("codigo_barras", "barcode", 80),
                                    ("detalle", "detalle", 10000)):
            if clave in p:
                setattr(fila, campo, _txt(p.get(clave))[:largo])
        for campo, clave in (("categoria", "categoria"), ("proveedor", "proveedor")):
            v = p.get(clave)
            if isinstance(v, dict):
                setattr(fila, campo, _txt(v.get("nombre") or v.get("text"))[:160])
        if "precio" in p:
            fila.precio = _dinero(p.get("precio")) or Decimal("0")
        if "precio_coste" in p:
            fila.precio_coste = _dinero(p.get("precio_coste"))
        if isinstance(p.get("impuesto"), float):
            fila.iva = _dinero(p["impuesto"])  # en las ventas viene el % (21.0); en el catálogo, el id del impuesto
        if "is_active" in p:
            fila.activo = bool(p.get("is_active"))
        if "is_uso_interno" in p:
            fila.uso_interno = bool(p.get("is_uso_interno"))
        stock = p.get("stock")
        if isinstance(stock, dict):
            if stock.get("existencias") is not None:
                fila.existencias = int(stock["existencias"])
            if stock.get("stock_minimo") is not None:
                fila.stock_minimo = int(stock["stock_minimo"])
        poner_ficha(fila)  # ficha de venta del equipo, solo si aún no tiene
        return fila

    def _guardar_combinado(self, sesion: Session, c: dict) -> None:
        fila = _obtener(sesion, ServicioCombinado, int(c["id"]), nombre=_txt(c.get("descripcion")),
                        activo=bool(c.get("is_active", True)), online=bool(c.get("is_online")))
        pasos = []
        for item in sorted(c.get("items") or [], key=lambda i: i.get("sort") or 0):
            servicio = _por_koibox(sesion, Servicio, _id(item.get("servicio")))
            pasos.append(PasoCombinado(
                orden=int(item.get("sort") or 0), tipo="servicio" if item.get("tipo") == "s" else "espera",
                servicio_id=servicio.id if servicio else None,
                duracion_min=_minutos(item.get("duracion")) or None,
            ))
        fila.pasos = pasos
        sesion.flush()
        self._servicio_de_combinado(sesion, fila)

    @staticmethod
    def _servicio_de_combinado(sesion: Session, c: ServicioCombinado) -> Servicio:
        """El combinado de Koibox como un servicio de OlivIA con fases (trabajo y espera). Los datos que
        solo existen aquí (texto web, escandallo, profesionales, recursos) no se tocan. Importación de una sola
        dirección: OlivIA nunca escribe combinados en Koibox."""
        servicio = sesion.scalar(select(Servicio).where(Servicio.combinado_koibox_id == c.koibox_id))
        nuevo = servicio is None
        if nuevo:
            servicio = Servicio(combinado_koibox_id=c.koibox_id, nombre=c.nombre)
            sesion.add(servicio)
        elif servicio.gestion_local:
            return servicio  # editado en OlivIA: manda OlivIA
        servicio.nombre = c.nombre[:200]
        servicio.activo, servicio.online = c.activo, c.online
        fases, precio = [], Decimal("0")
        for p in c.pasos:
            base = sesion.get(Servicio, p.servicio_id) if p.servicio_id else None
            if p.tipo == "espera":
                fases.append(FaseServicio(orden=len(fases), tipo="espera", nombre="Espera",
                                          duracion_min=p.duracion_min or 0))
                continue
            if base is None:
                continue
            precio += base.precio or 0
            if servicio.categoria_id is None:
                servicio.categoria_id = base.categoria_id
            fases.append(FaseServicio(orden=len(fases), tipo="trabajo", nombre=base.nombre[:200],
                                      duracion_min=p.duracion_min or base.duracion_min or 0))
        servicio.fases = fases
        if nuevo:  # Koibox no da el precio del combinado: se parte de la suma y se corrige aquí
            servicio.precio = precio
        servicio.duracion_min = sum(f.duracion_min for f in fases)
        return servicio

    # --- Horarios y bloqueos --------------------------------------------
    def horarios(self, semanas: int = 6, hoy: date | None = None) -> int:
        hoy = hoy or date.today()

        def trabajo(sesion: Session) -> int:
            n = 0
            vistas = set()
            filtros = []
            for i in range(semanas):
                anio, semana, _ = (hoy + timedelta(weeks=i)).isocalendar()
                if (anio, semana) in vistas:
                    continue
                vistas.add((anio, semana))
                filtros.append({"year": str(anio), "week": f"{semana:02d}"})
            # El «Horario por defecto» de cada empleada (sin año ni semana): Koibox lo usa las semanas
            # que no tienen uno propio. Sin esto, quien solo tiene el de por defecto (Lucía) salía sin turno.
            filtros.append({"user__isnull": "false", "year__isnull": "true", "week__isnull": "true"})
            for filtro in filtros:
                for h in self.lector.lista("horarios/", filtro):
                    profesional = self._profesional(sesion, h.get("user"))
                    tramos = {d: [[_txt(t.get("hora_inicio"))[:5], _txt(t.get("hora_fin"))[:5]]
                                  for t in (h.get(d) or [])] for d in DIAS_SEMANA}
                    _obtener(sesion, Horario, int(h["id"]), profesional_id=profesional.id if profesional else None,
                             anio=_txt(h.get("year")), semana=_txt(h.get("week")), tramos=tramos)
                    n += 1
            return n
        return self._registrar("horarios", trabajo)

    def bloqueos(self, desde: date, hasta: date) -> int:
        def trabajo(sesion: Session) -> int:
            n = 0
            for b in self.lector.lista("bloqueos/", {"fecha__gte": desde.isoformat(), "fecha__lte": hasta.isoformat()}):
                profesional = self._profesional(sesion, b.get("user"))
                _obtener(sesion, Bloqueo, int(b["id"]), profesional_id=profesional.id if profesional else None,
                         fecha=_fecha(b.get("fecha")), hora_inicio=_hora(b.get("hora_inicio")),
                         hora_fin=_hora(b.get("hora_fin")), titulo=_txt(b.get("titulo")))
                n += 1
            return n
        return self._registrar("bloqueos", trabajo)

    # --- Clientas -------------------------------------------------------
    def guardar_clienta(self, sesion: Session, c: dict, completa: bool = True) -> Clienta:
        """`completa` = ficha de /api/clientes/; si no, los pocos datos que trae una cita."""
        kid = _id(c)
        fila = _por_koibox(sesion, Clienta, kid)
        if fila is None:
            fila = Clienta(koibox_id=kid)
            sesion.add(fila)
        if completa:
            fila.nombre, fila.apellido1 = _txt(c.get("nombre")), _txt(c.get("apellido1"))
            fila.apellido2 = _txt(c.get("apellido2"))
            fila.fecha_nacimiento = _fecha(c.get("fecha_nacimiento"))
            fila.acepta_sms = bool(c.get("is_agree_notificaciones_sms"))
            fila.acepta_email = bool(c.get("is_agree_notificaciones_email"))
            fila.acepta_rgpd = bool(c.get("is_agree_rgpd"))
            fila.activa = bool(c.get("is_active", True))
            fila.total_citas_realizadas = int(c.get("total_citas_realizadas") or 0)
            fila.importe_ventas = _dinero(c.get("importe_ventas")) or Decimal("0")
            fila.fecha_ultima_cita = _txt(c.get("fecha_ultima_cita_realizada"))
            fila.fecha_alta = _txt(c.get("fecha_alta"))
            fila.ficha_leida_en = ahora()
            if self.cifrador:
                clinica, dni = c.get("informacion_clinica"), _txt(c.get("dni"))
                fila.informacion_clinica_cifrada = self.cifrador.cifrar(clinica) if clinica else None
                fila.dni_cifrado = self.cifrador.cifrar(dni) if dni else None
                fila.privados_leidos_en = ahora()
        elif not fila.ficha_leida_en:
            # ClienteSimple trae el nombre completo en "text"
            fila.nombre = fila.nombre or _txt(c.get("text"))
        for campo in ("movil", "fijo", "email", "notas"):
            if c.get(campo) is not None:
                valor = _txt(c.get(campo))
                if campo == "email" and fila.id is not None and valor and sesion.scalar(
                        select(CorreoQuitado.id).where(CorreoQuitado.clienta_id == fila.id,
                                                       func.lower(CorreoQuitado.email) == valor.lower())):
                    continue  # correo quitado a mano por ser de otra clienta: Koibox no lo vuelve a poner
                setattr(fila, campo, valor)
        codigo = c.get("manual_code") or c.get("code")
        if codigo not in (None, ""):
            fila.codigo = _txt(codigo)[:30]
        if c.get("is_anonymous"):
            fila.es_anonima = True  # la ficha genérica «Anónimo» de Koibox: no es una clienta
        if fila.movil:
            prefijo = _txt(c.get("prefijo_tel")) or "34"
            fila.movil_normalizado = normalizar_movil(fila.movil, prefijo if prefijo.isdigit() else "34")
        sesion.flush()
        # Si ya había un chat de WhatsApp con ese número, queda unido a la ficha sin esperar a su próximo mensaje
        from .comunicacion import reenlazar_conversaciones
        reenlazar_conversaciones(sesion, fila)
        return fila

    def clientas_por_id(self, ids: Iterable[int]) -> int:
        """Lee la ficha completa de estas clientas, de 50 en 50."""
        ids = sorted(set(ids))

        def trabajo(sesion: Session) -> int:
            n = 0
            for i in range(0, len(ids), 50):
                grupo = ids[i:i + 50]
                for c in self.lector.lista("clientes/", {"id__in": ",".join(map(str, grupo))}):
                    self.guardar_clienta(sesion, c)
                    n += 1
            return n
        return self._registrar("clientas", trabajo) if ids else 0

    def completar_privados(self) -> int:
        """Con la clave puesta, vuelve a leer una vez las fichas que se copiaron sin
        la información clínica y el DNI (las de antes de activar el cifrado)."""
        if not self.cifrador:
            return 0
        with self.sesiones() as sesion:
            ids = list(sesion.scalars(select(Clienta.koibox_id).where(
                Clienta.ficha_leida_en.is_not(None), Clienta.privados_leidos_en.is_(None),
                Clienta.koibox_id.is_not(None))))
        return self.clientas_por_id(ids)

    def revisar_notas(self) -> dict | None:
        """Lee otra vez las fichas de las clientas ya copiadas y CUENTA cuántas tienen
        `informacion_clinica` o `notas` con palabras de salud. No guarda ningún texto:
        el resultado son cifras, en sincronizaciones.resumen (tipo "revision_notas")."""
        with self.sesiones() as sesion:
            ids = sorted(k for k in sesion.scalars(select(Clienta.koibox_id)) if k is not None)
        if not ids:
            return None  # aún no hay clientas copiadas
        resumen: dict = {"fichas": 0, "informacion_clinica": {}, "notas": {}}
        for campo in ("informacion_clinica", "notas"):
            resumen[campo] = {"con_texto": 0, "con_palabras_salud": 0,
                              "por_grupo": {g: 0 for g in PALABRAS_SALUD}}
        apartados: dict[str, int] = {}
        tipos: dict[str, int] = {}

        def trabajo(sesion: Session) -> int:
            for i in range(0, len(ids), 50):
                grupo = ids[i:i + 50]
                for c in self.lector.lista("clientes/", {"id__in": ",".join(map(str, grupo))}):
                    resumen["fichas"] += 1
                    clinica = c.get("informacion_clinica")
                    tipos[type(clinica).__name__] = tipos.get(type(clinica).__name__, 0) + 1
                    for clave in _claves_con_dato(clinica):
                        apartados[clave] = apartados.get(clave, 0) + 1
                    for campo, valor in (("informacion_clinica", clinica), ("notas", c.get("notas"))):
                        texto = _aplanar(valor)
                        if not texto:
                            continue
                        r = resumen[campo]
                        r["con_texto"] += 1
                        grupos = revisar_texto(texto)
                        if grupos:
                            r["con_palabras_salud"] += 1
                        for g in grupos:
                            r["por_grupo"][g] += 1
            resumen["informacion_clinica"]["tipo_de_campo"] = tipos
            resumen["informacion_clinica"]["apartados_rellenos"] = dict(
                sorted(apartados.items(), key=lambda x: -x[1])[:30])
            registro = sesion.scalars(select(Sincronizacion).where(Sincronizacion.tipo == "revision_notas")
                                      .order_by(Sincronizacion.id.desc()).limit(1)).first()
            registro.resumen = resumen
            return resumen["fichas"]
        self._registrar("revision_notas", trabajo)
        return resumen

    # --- Citas ----------------------------------------------------------
    def guardar_cita(self, sesion: Session, c: dict) -> Cita:
        profesional = self._profesional(sesion, c.get("user"))
        clienta = None
        if _id(c.get("cliente")) is not None:
            datos = c["cliente"] if isinstance(c.get("cliente"), dict) else {"id": c["cliente"]}
            clienta = self.guardar_clienta(sesion, datos, completa=False)
            if clienta.unida_a_id is not None:  # ficha unida a otra: lo nuevo va a la ficha principal
                from .duplicados import principal_de
                clienta = principal_de(sesion, clienta)
        estado = None
        e = c.get("estado")
        if _id(e) is not None:
            nombre = _txt(e.get("nombre") or e.get("text")) if isinstance(e, dict) else ""
            estado = _por_koibox(sesion, EstadoCita, _id(e))
            if estado is None:
                estado = EstadoCita(koibox_id=_id(e), nombre=nombre or f"Estado {_id(e)}")
                sesion.add(estado)
                sesion.flush()
            elif nombre:
                estado.nombre = nombre
        servicios = []
        for s in c.get("servicios") or []:
            if isinstance(s, dict):
                servicios.append(self.guardar_servicio(sesion, s) if s.get("id") and s.get("nombre")
                                 else _por_koibox(sesion, Servicio, _id(s)))
            else:
                servicios.append(_por_koibox(sesion, Servicio, _id(s)))
        previa = _por_koibox(sesion, Cita, int(c["id"]))
        origen_koibox = _txt(c.get("origen"))
        if previa is not None and previa.origen == "olivia":
            origen_koibox = "olivia"  # la mandó el puente OlivIA→Koibox: sigue siendo editable en OlivIA
        fila = _obtener(
            sesion, Cita, int(c["id"]), fecha=_fecha(c.get("fecha")), hora_inicio=_hora(c.get("hora_inicio")),
            hora_fin=_hora(c.get("hora_fin")), profesional_id=profesional.id if profesional else None,
            clienta_id=clienta.id if clienta else None, estado_id=estado.id if estado else None,
            titulo=_txt(c.get("titulo")), notas=_txt(c.get("notas")), observaciones=_txt(c.get("observaciones")),
            precio=_dinero(c.get("precio")), origen=origen_koibox, padre_koibox_id=_id(c.get("parent")),
            actualizada_koibox=_txt(c.get("updated")), borrada_en_koibox=False,
        )
        fila.servicios = list({s.id: s for s in servicios if s}.values())
        if isinstance(c.get("recursos"), list):
            fila.recursos = _recursos(sesion, c["recursos"]) + [r for r in fila.recursos if r.koibox_id is None]
        return fila

    def citas(self, desde: date, hasta: date, completar_clientas: bool = True) -> int:
        """Copia las citas entre dos fechas. Las que ya no están en Koibox se marcan como borradas."""
        nuevas_clientas: list[int] = []

        def trabajo(sesion: Session) -> int:
            vistas = set()
            for c in self.lector.lista("agenda/", {"fecha__gte": desde.isoformat(), "fecha__lte": hasta.isoformat()}):
                cita = self.guardar_cita(sesion, c)
                vistas.add(cita.koibox_id)
                if cita.clienta and not cita.clienta.ficha_leida_en:
                    nuevas_clientas.append(cita.clienta.koibox_id)
            for cita in sesion.scalars(select(Cita).where(Cita.fecha >= desde, Cita.fecha <= hasta,
                                                          Cita.koibox_id.is_not(None))):
                if cita.koibox_id not in vistas:
                    cita.borrada_en_koibox = True
            return len(vistas)

        n = self._registrar(f"citas {desde.isoformat()}..{hasta.isoformat()}", trabajo)
        if completar_clientas and nuevas_clientas:
            self.clientas_por_id(nuevas_clientas)
        return n

    # --- Un solo elemento (avisos de Koibox) ------------------------------
    def una(self, recurso: str, koibox_id: int) -> None:
        """Vuelve a leer de Koibox lo que avisó un webhook. No se fía del cuerpo del aviso,
        porque Koibox no firma los webhooks."""
        rutas = {"cita": f"agenda/{koibox_id}/", "clienta": f"clientes/{koibox_id}/",
                 "servicio": f"servicio/{koibox_id}"}
        if recurso not in rutas:
            raise ValueError(f"Recurso desconocido: {recurso}")

        def trabajo(sesion: Session) -> int:
            datos = self.lector.get(rutas[recurso])
            if recurso == "cita":
                cita = self.guardar_cita(sesion, datos)
                if cita.clienta and not cita.clienta.ficha_leida_en:
                    self.guardar_clienta(sesion, self.lector.get(f"clientes/{cita.clienta.koibox_id}/"))
            elif recurso == "clienta":
                self.guardar_clienta(sesion, datos)
            else:
                self.guardar_servicio(sesion, datos)
            return 1
        self._registrar(f"aviso {recurso}", trabajo)

    # --- Ventas y caja (solo lectura, pocos días: nunca descarga masiva) ---------------------
    def ventas_y_caja(self, desde: date, hasta: date) -> int:
        """Ventas y movimientos de caja de esos días, para la pantalla Caja. Una venta que ya estaba
        (por id de Koibox o por número de ticket) se actualiza; las de OlivIA no se tocan."""
        from .importar_json import ticket_de_koibox, venta_de_koibox  # importa este módulo

        rango = {"fecha__gte": f"{desde.isoformat()}T00:00:00", "fecha__lte": f"{hasta.isoformat()}T23:59:59"}

        def trabajo(sesion: Session) -> int:
            from .duplicados import mapa_koibox
            clientas = mapa_koibox(sesion)
            servicios = {x.koibox_id: x for x in sesion.scalars(select(Servicio).where(Servicio.koibox_id.is_not(None)))}
            n = 0
            for v in self.lector.lista("ventas/", rango):
                kid, ticket = _id(v.get("id")), ticket_de_koibox(v)
                if kid is None or not ticket:
                    continue
                nueva = venta_de_koibox(v, ticket, clientas, servicios,
                                        lambda valor: self._profesional(sesion, valor), "koibox_api")
                if nueva is None:
                    continue
                fila = sesion.scalar(select(Venta).where(Venta.koibox_id == kid)) or \
                    sesion.scalar(select(Venta).where(Venta.ticket == ticket, Venta.origen != "olivia"))
                if fila is not None and fila.koibox_id not in (None, kid):
                    nueva.ticket = f"{ticket}#{kid}"[:40]  # Koibox repitió el número en otra venta
                    fila = sesion.scalar(select(Venta).where(Venta.ticket == nueva.ticket))
                if fila is None:
                    sesion.add(nueva)
                else:
                    for campo in ("fecha", "clienta_id", "nombre_clienta", "cobrada_por_id", "forma_pago", "subtotal",
                                  "impuestos", "descuento", "total", "deuda", "observaciones"):
                        setattr(fila, campo, getattr(nueva, campo))
                    fila.koibox_id = kid
                    lineas = list(nueva.lineas)
                    nueva.lineas = []
                    if nueva in sesion:
                        sesion.expunge(nueva)
                    if fila.origen in ("", "koibox_api", "koibox_json"):
                        fila.origen = "koibox_api"
                        fila.lineas = lineas
                destino = fila if fila is not None else nueva
                if (destino.origen or "") != "olivia":
                    aplicar_uva(sesion, destino)  # UVA es del centro, no de la empleada que la cobró
                sesion.flush()
                n += 1
            ventas = dict(sesion.execute(select(Venta.koibox_id, Venta.id).where(Venta.koibox_id.is_not(None))).all())
            for m in self.lector.lista("movimientos-caja/", rango):
                kid = _id(m.get("id"))
                cuando = _momento(m.get("fecha")) or _momento(m.get("created"))
                if kid is None or cuando is None:
                    continue
                fila = _por_koibox(sesion, MovimientoCaja, kid) or MovimientoCaja(koibox_id=kid, origen="koibox")
                pago = m.get("forma_pago")
                quien = m.get("created_by")
                prof = self._profesional(sesion, quien) if isinstance(quien, dict) and quien.get("id") else None
                fila.fecha = cuando
                fila.tipo = tipo_movimiento(m)
                fila.descripcion = _txt(m.get("descripcion"))
                fila.importe = _dinero(m.get("importe")) or Decimal("0")
                fila.forma_pago = _txt(pago.get("text") or pago.get("nombre") if isinstance(pago, dict) else "")[:40]
                fila.venta_koibox_id = _id(m.get("venta"))
                fila.venta_id = ventas.get(fila.venta_koibox_id)
                fila.profesional_id = prof.id if prof else None
                fila.nombre_empleado = (prof.nombre if prof else _txt((quien or {}).get("text") if isinstance(quien, dict) else ""))[:120]
                sesion.add(fila)
                n += 1
            sesion.commit()
            return n
        return self._registrar("ventas y caja", trabajo)

    # --- Repasos --------------------------------------------------------
    def repaso_corto(self, hoy: date | None = None) -> int:
        hoy = hoy or date.today()
        n = self.citas(hoy, hoy + timedelta(days=14))
        try:
            n += self.ventas_y_caja(hoy, hoy)
        except Exception:  # noqa: BLE001 - ya registrado; las citas no dependen de la caja
            pass
        return n

    def repaso_largo(self, hoy: date | None = None) -> None:
        """Cada paso va aparte: un fallo queda en `sincronizaciones` y no impide los siguientes."""
        hoy = hoy or date.today()
        pasos = [self.profesionales, self.catalogo, lambda: self.horarios(hoy=hoy),
                 lambda: self.bloqueos(hoy, hoy + timedelta(days=120)),
                 lambda: self.ventas_y_caja(hoy - timedelta(days=7), hoy)]
        # Citas por tramos de 30 días, para que un fallo no obligue a repetirlo todo
        inicio = hoy - timedelta(days=30)
        while inicio <= hoy + timedelta(days=120):
            fin = min(inicio + timedelta(days=29), hoy + timedelta(days=120))
            pasos.append(lambda a=inicio, b=fin: self.citas(a, b))
            inicio = fin + timedelta(days=1)
        for paso in pasos:
            try:
                paso()
            except Exception:  # noqa: BLE001 - ya registrado
                pass
