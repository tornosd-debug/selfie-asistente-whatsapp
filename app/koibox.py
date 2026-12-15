"""Cliente mínimo de la API de Koibox (https://docs.koibox.cloud).

Solo usa lo que el asistente necesita: servicios, huecos libres, clientes y
crear citas. La API de Koibox no permite cancelar ni modificar citas: eso lo
hace recepción.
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


def _duracion_a_minutos(valor: str | None) -> int:
    # Koibox devuelve "HH:MM:SS" (o "HH:MM")
    if not valor:
        return 0
    partes = [int(p) for p in str(valor).split(":")]
    horas, minutos = partes[0], partes[1] if len(partes) > 1 else 0
    return horas * 60 + minutos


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
        """Servicios reservables online con precio > 0 (se excluyen los internos)."""
        if self._servicios is not None and time.time() - self._servicios_ts < self._cache_segundos:
            return self._servicios
        crudos = self._paginado("servicios/", {"is_disponible_online": "true"})
        servicios = []
        for s in crudos:
            precio = float(s.get("precio") or 0)
            duracion = _duracion_a_minutos(s.get("duracion"))
            if precio <= 0 or duracion <= 0:
                continue
            servicios.append(Servicio(
                id=int(s["id"]), nombre=str(s.get("nombre", "")).strip(), precio=precio,
                duracion_min=duracion, categoria=_nombre_categoria(s.get("categoria")),
            ))
        self._servicios, self._servicios_ts = servicios, time.time()
        return servicios

    def servicio(self, servicio_id: int) -> Servicio | None:
        return next((s for s in self.servicios() if s.id == servicio_id), None)

    # --- Agenda ---------------------------------------------------------
    def horas_disponibles(self, fecha: str, servicio_ids: list[int],
                          empleada_id: int | None = None) -> list[dict]:
        params: list[tuple[str, str]] = [("fecha", fecha), ("is_solapamiento", "true")]
        params += [("servicios", str(i)) for i in servicio_ids]
        if empleada_id:
            params.append(("user", str(empleada_id)))
        data = self._request("GET", "agenda/horas-disponibles/", params=params)
        return [{"user": int(h["user"]), "hora": str(h["hora"])[:5]} for h in data]

    def crear_cita(self, *, fecha: str, hora_inicio: str, servicio_ids: list[int],
                   empleada_id: int, cliente_id: int, titulo: str, observaciones: str = "") -> dict:
        duracion = sum((s.duracion_min for s in (self.servicio(i) for i in servicio_ids) if s), 0)
        if duracion <= 0:
            raise KoiboxError("Servicio desconocido o sin duración")
        inicio = datetime.strptime(f"{fecha} {hora_inicio}", "%Y-%m-%d %H:%M")
        fin = (inicio + timedelta(minutes=duracion)).strftime("%H:%M")
        cuerpo = {
            "fecha": fecha, "hora_inicio": hora_inicio, "hora_fin": fin, "titulo": titulo,
            "user": empleada_id, "cliente": cliente_id, "servicios": servicio_ids,
            "observaciones": observaciones,
        }
        return self._request("POST", "agenda/", json=cuerpo)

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

    def crear_cliente(self, nombre: str, movil: str, apellido: str = "") -> dict:
        cuerpo = {"nombre": nombre, "movil": _variantes_movil(movil)[0], "origen": "WhatsApp"}
        if apellido:
            cuerpo["apellido1"] = apellido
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
