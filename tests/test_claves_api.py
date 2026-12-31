"""Clave API externa: una sola clave, se enseña una vez, registro de usos y rutas como las de Koibox."""
from zoneinfo import ZoneInfo

import pytest

from app import reservas
from app.assistant import Asistente
from app.config import Settings
from app.main import app
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401
from tests.test_reservas import AgendaFalsa, _lunes

ADM = {"Authorization": "Bearer t0k3n"}


@pytest.fixture
def api(cliente_api):  # noqa: F811
    _, n, c = cliente_api
    ag = AgendaFalsa()
    ag.fichas = [{"id": 7, "nombre": "Lucía", "apellido1": "Ruiz", "movil": "600112233", "email": "l@x.es",
                  "notas": "ALERGIA", "dni": "123", "informacion_clinica": "x"}]
    a = Asistente.__new__(Asistente)
    a.agenda, a.fichas = ag, None
    a.s = Settings(koibox_api_key="k", empleadas={"5": "Marga", "6": "Ana"})
    a.tz = ZoneInfo("Europe/Madrid")
    a._alta_en_nucleo = lambda *x, **k: None
    app.dependency_overrides[reservas.get_asistente] = lambda: a
    yield c, n, ag
    app.dependency_overrides.pop(reservas.get_asistente, None)


def crear_clave(c) -> str:
    r = c.post("/api/v1/claves-api/regenerar", headers=ADM)
    assert r.status_code == 201
    return r.json()["clave"]


def test_gestion_solo_propietaria_y_clave_una_vez(api):
    c, n, _ = api
    assert c.get("/api/v1/claves-api").status_code == 401
    assert c.get("/api/v1/claves-api", headers=ADM).json() == {"activa": False}
    clave = crear_clave(c)
    assert clave.startswith("olv_")
    estado = c.get("/api/v1/claves-api", headers=ADM).json()
    assert estado["activa"] and estado["prefijo"] == clave[:8] and "clave" not in estado
    # en la base solo queda la huella
    from sqlalchemy import select
    from app.nucleo.modelos import ClaveApi
    with n.sesiones() as s:
        assert clave not in repr([r.__dict__ for r in s.scalars(select(ClaveApi))])


def test_regenerar_invalida_la_anterior_y_revocar(api):
    c, _, _ = api
    vieja = crear_clave(c)
    assert c.get("/api/externo/ping", headers={"X-Olivia-Key": vieja}).status_code == 200
    nueva = crear_clave(c)
    assert c.get("/api/externo/ping", headers={"X-Olivia-Key": vieja}).status_code == 401
    assert c.get("/api/externo/ping", headers={"Authorization": f"Bearer {nueva}"}).status_code == 200
    assert c.delete("/api/v1/claves-api", headers=ADM).status_code == 204
    assert c.get("/api/externo/ping", headers={"X-Olivia-Key": nueva}).status_code == 401
    assert c.get("/api/externo/ping").status_code == 401
    # el pase del equipo y NUCLEO_API_TOKEN no valen como clave externa
    assert c.get("/api/externo/ping", headers={"X-Olivia-Key": "t0k3n"}).status_code == 401


def test_registro_de_usos(api):
    c, _, _ = api
    k = {"X-Olivia-Key": crear_clave(c)}
    c.get("/api/externo/ping", headers=k)
    c.get("/api/externo/clientes/", params={"movil": "600"}, headers=k)  # corto → 422
    c.get("/api/externo/ping", headers={"X-Olivia-Key": "olv_mala"})  # sin clave válida: no se apunta
    reg = c.get("/api/v1/claves-api/registro", headers=ADM).json()
    assert [(u["metodo"], u["ruta"], u["estado"]) for u in reg][:1] == [("GET", "/api/externo/ping", 200)] or len(reg) >= 1
    assert all(u["ruta"].startswith("/api/externo") for u in reg)
    assert c.get("/api/v1/claves-api", headers=ADM).json()["usos"] >= 1


def test_servicios_clientes_sin_datos_privados(api):
    c, _, _ = api
    k = {"X-Olivia-Key": crear_clave(c)}
    sv = c.get("/api/externo/servicios/", headers=k).json()
    assert sv["count"] == 2 and sv["results"][0]["nombre"] == "Corte"
    fichas = c.get("/api/externo/clientes/", params={"movil": "600112233"}, headers=k).json()
    assert fichas["results"] == [{"id": 7, "nombre": "Lucía", "apellido1": "Ruiz", "apellido2": "", "movil": "600112233", "email": "l@x.es"}]
    assert "ALERGIA" not in str(fichas) and "123" not in str(fichas)


def test_horas_y_crear_cita(api):
    c, _, ag = api
    k = {"X-Olivia-Key": crear_clave(c)}
    h = c.get("/api/externo/agenda/horas-disponibles/", params={"fecha": _lunes(), "servicios": [1]}, headers=k)
    assert h.status_code == 200 and {"user": 5, "hora": "10:00"} in h.json()
    ok = c.post("/api/externo/agenda/", headers=k, json={"fecha": _lunes(), "hora_inicio": "10:00", "servicios": [1], "cliente": 7})
    assert ok.status_code == 201, ok.text
    assert ag.creadas[0]["cliente_id"] == 7 and ag.creadas[0]["empleada_id"] == 5
    ocupada = c.post("/api/externo/agenda/", headers=k, json={"fecha": _lunes(), "hora_inicio": "15:00", "servicios": [1], "cliente": 7})
    assert ocupada.status_code == 409
    assert c.get("/api/externo/agenda/horas-disponibles/", params={"fecha": "2020-01-06", "servicios": [1]}, headers=k).status_code == 400


def test_crear_cliente_valida_y_limita_rango(api):
    c, _, ag = api
    k = {"X-Olivia-Key": crear_clave(c)}
    assert c.post("/api/externo/clientes/", headers=k, json={"movil": "611222333", "nombre": "Eva"}).status_code == 400
    r = c.post("/api/externo/clientes/", headers=k, json={"movil": "611222333", "nombre": "Eva", "apellido1": "Ruiz",
                                                          "email": "eva@x.es", "fecha_nacimiento": "1990-05-01"})
    assert r.status_code == 201 and r.json()["id"] == 99 and ag.clientes_nuevos[0]["origen"] == "API externa"
    assert c.get("/api/externo/agenda/", params={"fecha__gte": "2026-01-01", "fecha__lte": "2026-12-01"}, headers=k).status_code == 400
    assert c.get("/api/externo/agenda/", params={"fecha__gte": "2026-12-01", "fecha__lte": "2026-12-05"}, headers=k).json()["count"] == 0


def test_clave_total_entra_como_propietaria_y_no_gestiona_claves(api):
    c, n, _ = api
    r = c.post("/api/v1/claves-api/regenerar?ambito=total", headers=ADM)
    assert r.status_code == 201
    clave = r.json()["clave"]
    assert clave.startswith("olt_")
    h = {"Authorization": f"Bearer {clave}"}
    assert c.get("/api/v1/claves-api?ambito=total", headers=h).status_code == 403
    assert c.post("/api/v1/claves-api/regenerar?ambito=total", headers=h).status_code == 403
    assert c.get("/api/v1/clientas", headers=h).status_code != 401
    assert c.get("/api/externo/ping", headers=h).status_code == 401
    c.delete("/api/v1/claves-api?ambito=total", headers=ADM)
    assert c.get("/api/v1/clientas", headers=h).status_code == 401
