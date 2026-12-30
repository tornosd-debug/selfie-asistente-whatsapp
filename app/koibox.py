"""Cliente mínimo de la API de Koibox (https://docs.koibox.cloud).

Solo usa lo que el asistente necesita: servicios (normales y combinados),
huecos libres, clientes, crear citas y (si está activado) cambiarlas o anularlas.

Los servicios combinados de Koibox (/api/servicios-combinados/) son otra entidad,
con sus propios ids. Para que el resto del código los trate igual, aquí se
exponen como Servicio con id NEGATIVO (-id del combinado) y categoría
"Servicios combinados"; al hablar con Koibox se separan otra vez.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx


class KoiboxError(Exception):
    pass


@dataclass
class Servicio:
    id: int
    nombre: str
    precio: float
    duracion_min: int
    categoria: str
    # Familia real (en modo OlivIA, `categoria` dice «combinados» a los servicios con espera para el asistente)
    familia: str = ""
    # Texto corto de qué trata el servicio (lo enseña /reservar/ en un desplegable)
    descripcion: str = ""


def _duracion_a_minutos(valor: str | None) -> int:
    # Koibox devuelve "HH:MM:SS" (o "HH:MM")
    if not valor:
        return 0
    partes = [int(p) for p in str(valor).split(":")]
    horas, minutos = partes[0], partes[1] if len(partes) > 1 else 0
    return horas * 60 + minutos


CATEGORIA_COMBINADOS = "Servicios combinados"


def _separar(ids: list[int]) -> tuple[list[int], list[int]]:
    """(ids de servicios normales, ids de Koibox de los combinados)."""
    return [i for i in ids if i > 0], [-i for i in ids if i < 0]


def _nombre_categoria(valor) -> str:
    if isinstance(valor, dict):
        return str(valor.get("nombre") or valor.get("text") or "")
    return ""


class KoiboxClient:
    def __init__(self, api_key: str, base_url: str = "https://api.koibox.cloud/api",
                 http: httpx.Client | None = None, cache_segundos: int = 3600):
        self._http = http or httpx.Client(timeout=20.0)
        self._base = base_url.rstrip("/")
        self._headers = {"X-Koibox-Key": api_key, "User-Agent": "selfie-asistente-whatsapp/1.0"}
        self._cache_segundos = cache_segundos
        self._servicios: list[Servicio] | None = None
        self._servicios_ts = 0.0

    # --- HTTP -----------------------------------------------------------
    def _request(self, method: str, path: str, **kwargs) -> object:
        url = f"{self._base}/{path.lstrip('/')}"
        for intento in range(3):
            resp = self._http.request(method, url, headers=self._headers, **kwargs)
            if resp.status_code == 429 and intento < 2:
                time.sleep(min(int(resp.headers.get("Retry-After", "2")), 10))
                continue
            if resp.status_code >= 400:
                raise KoiboxError(f"Koibox {method} {path} -> {resp.status_code}: {resp.text[:300]}")
            return resp.json()
        raise KoiboxError(f"Koibox {method} {path}: demasiadas peticiones")

    def _paginado(self, path: str, params: dict) -> list[dict]:
        resultados: list[dict] = []
        offset = 0
        while True:
            data = self._request("GET", path, params={**params, "limit": 50, "offset": offset})
            pagina = data.get("results", [])
            resultados.extend(pagina)
            if not data.get("next") or not pagina:
                return resultados
            offset += len(pagina)

    # --- Servicios ------------------------------------------------------
    def servicios(self) -> list[Servicio]:
        """Servicios reservables online con precio > 0 (se excluyen los internos),
        y después los servicios combinados activos y online (id negativo)."""
        if self._servicios is not None and time.time() - self._servicios_ts < self._cache_segundos:
            return self._servicios
        crudos = self._paginado("servicios/", {"is_disponible_online": "true"})
        servicios = []
        precios: dict[int, float] = {}
        for s in crudos:
            precio = float(s.get("precio") or 0)
            duracion = _duracion_a_minutos(s.get("duracion"))
            precios[int(s["id"])] = precio
            if precio <= 0 or duracion <= 0:
                continue
            servicios.append(Servicio(
                id=int(s["id"]), nombre=str(s.get("nombre", "")).strip(), precio=precio,
                duracion_min=duracion, categoria=_nombre_categoria(s.get("categoria")),
            ))
        servicios += self._combinados(precios)
        self._servicios, self._servicios_ts = servicios, time.time()
        return servicios

    def _combinados(self, precios: dict[int, float]) -> list[Servicio]:
        crudos = self._paginado("servicios-combinados/", {"is_active": "true", "is_online": "true"})
        combinados = []
        for c in crudos:
            items = [i for i in c.get("items") or [] if i.get("tipo") == "s" and i.get("servicio")]
            precio = sum(precios.get(int(i["servicio"]), 0) for i in items)
            duracion = _duracion_a_minutos(c.get("duracion_total"))
            if not items or duracion <= 0:
                continue
            combinados.append(Servicio(
                id=-int(c["id"]), nombre=str(c.get("descripcion", "")).strip(), precio=precio,
                duracion_min=duracion, categoria=CATEGORIA_COMBINADOS,
            ))
        return combinados

    def servicio(self, servicio_id: int) -> Servicio | None:
        return next((s for s in self.servicios() if s.id == servicio_id), None)

    # --- Agenda ---------------------------------------------------------
    def horas_disponibles(self, fecha: str, servicio_ids: list[int],
                          empleada_id: int | None = None) -> list[dict]:
        params: list[tuple[str, str]] = [("fecha", fecha), ("is_solapamiento", "true")]
        normales, combinados = _separar(servicio_ids)
        params += [("servicios", str(i)) for i in normales]
        params += [("servicios_combinados", str(i)) for i in combinados]
        if empleada_id:
            params.append(("user", str(empleada_id)))
        data = self._request("GET", "agenda/horas-disponibles/", params=params)
        return [{"user": int(h["user"]), "hora": str(h["hora"])[:5]} for h in data]

    def crear_cita(self, *, fecha: str, hora_inicio: str, servicio_ids: list[int],
                   empleada_id: int, cliente_id: int, titulo: str, observaciones: str = "",
                   profesional_pedida: bool = False) -> dict:
        duracion = sum((s.duracion_min for s in (self.servicio(i) for i in servicio_ids) if s), 0)
        if duracion <= 0:
            raise KoiboxError("Servicio desconocido o sin duración")
        normales, combinados = _separar(servicio_ids)
        cuerpo = {
            "fecha": fecha, "hora_inicio": hora_inicio, "titulo": titulo,
            "user": empleada_id, "cliente": cliente_id, "observaciones": observaciones,
        }
        if combinados:
            # El combinado (color, espera y lavado) va primero y los demás servicios (corte, peinado...)
            # después, para que queden tras el lavado. Koibox divide la cita por servicios y calcula
            # el final; no admite hora_fin.
            cuerpo["servicios_combinados"] = combinados
        if normales:
            cuerpo["servicios"] = normales
        if not combinados:
            inicio = datetime.strptime(f"{fecha} {hora_inicio}", "%Y-%m-%d %H:%M")
            cuerpo["hora_fin"] = (inicio + timedelta(minutes=duracion)).strftime("%H:%M")
        return self._request("POST", "agenda/", json=cuerpo)

    def actualizar_cita(self, cita_id: int, cambios: dict) -> dict:
        """PATCH /api/agenda/{id}/ (documentado en Koibox: "Actualizar una cita")."""
        cambios = {k: v for k, v in cambios.items() if k != "profesional_pedida"}  # dato solo de OlivIA
        return self._request("PATCH", f"agenda/{int(cita_id)}/", json=cambios)

    def citas_de_cliente(self, cliente_id: int, desde: str) -> list[dict]:
        return self._paginado("agenda/", {"cliente__id": cliente_id, "fecha__gte": desde})

    def citas_entre(self, desde: str, hasta: str) -> list[dict]:
        return self._paginado("agenda/", {"fecha__gte": desde, "fecha__lte": hasta})

    # --- Clientes -------------------------------------------------------
    def buscar_cliente_por_movil(self, movil: str) -> dict | None:
        for variante in _variantes_movil(movil):
            data = self._request("GET", "clientes/", params={"movil": variante, "limit": 1})
            if data.get("results"):
                return data["results"][0]
        return None

    def clientes_por_movil(self, movil: str, maximo: int = 10) -> list[dict]:
        """Todas las fichas con ese móvil (una familia puede compartir número)."""
        for variante in _variantes_movil(movil):
            data = self._request("GET", "clientes/", params={"movil": variante, "limit": maximo})
            if data.get("results"):
                return data["results"][:maximo]
        return []

    def actualizar_cliente(self, cliente_id: int, cambios: dict) -> dict:
        """PATCH /api/clientes/{id}/: solo los campos que se mandan."""
        return self._request("PATCH", f"clientes/{int(cliente_id)}/", json=cambios)

    def crear_cliente(self, *, telefono: str, nombre: str, apellido1: str = "", apellido2: str = "",
                      email: str = "", fecha_nacimiento: str = "", sexo: str = "",
                      origen: str = "WhatsApp") -> dict:
        cuerpo = {"nombre": nombre, "movil": _variantes_movil(telefono)[0], "origen": origen,
                  # Sin consentimiento de publicidad: la newsletter se activa solo si lo da
                  "is_suscrito_newsletter": False}
        for campo, valor in (("apellido1", apellido1), ("apellido2", apellido2), ("email", email),
                             ("fecha_nacimiento", fecha_nacimiento)):
            if valor:
                cuerpo[campo] = valor
        if sexo in ("h", "m"):
            cuerpo["sexo"] = sexo
            cuerpo["notas"] = "Sexo deducido por OlivIA a partir del nombre: corregidlo si no es así."
        return self._request("POST", "clientes/", json=cuerpo)


def _variantes_movil(movil: str) -> list[str]:
    """WhatsApp da '34600111222'; en Koibox suele estar guardado como '600111222'."""
    digitos = "".join(c for c in movil if c.isdigit())
    variantes = []
    if digitos.startswith("34") and len(digitos) == 11:
        variantes.append(digitos[2:])
    variantes.append(digitos)
    variantes.append("+" + digitos)
    return list(dict.fromkeys(variantes))
