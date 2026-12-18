"""Orden de las columnas de empleadas en la agenda (igual para todo el centro)."""

from app.nucleo.modelos import Profesional
from tests.test_equipo import crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures

ADMIN = {"Authorization": "Bearer t0k3n"}


def _nombres(c):
    return [p["nombre"] for p in c.get("/api/v1/profesionales", headers=ADMIN).json()]


def test_orden_de_columnas(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        ps = [Profesional(nombre=x) for x in ("Carmen", "Laura", "Maite", "Marga")]
        s.add_all(ps)
        s.commit()
        ids = {p.nombre: p.id for p in ps}
    assert _nombres(c) == ["Carmen", "Laura", "Maite", "Marga"]
    r = c.put("/api/v1/profesionales/orden", headers=ADMIN, json={"ids": [ids["Maite"], ids["Marga"]]})
    assert r.status_code == 200, r.text
    # Las que no se ordenaron van detrás, por nombre
    assert _nombres(c) == ["Maite", "Marga", "Carmen", "Laura"]
    c.put("/api/v1/profesionales/orden", headers=ADMIN, json={"ids": [ids["Laura"], ids["Carmen"], ids["Maite"], ids["Marga"]]})
    assert _nombres(c) == ["Laura", "Carmen", "Maite", "Marga"]
    # Errores y permisos
    assert c.put("/api/v1/profesionales/orden", headers=ADMIN, json={"ids": [99999]}).status_code == 404
    assert c.put("/api/v1/profesionales/orden", headers=ADMIN, json={"ids": [ids["Laura"], ids["Laura"]]}).status_code == 400
    crear(c, "marga")
    ella = entrar(c, "marga")
    assert c.put("/api/v1/profesionales/orden", headers=ella, json={"ids": [ids["Marga"]]}).status_code == 403
    assert c.put("/api/v1/profesionales/orden", json={"ids": []}).status_code == 401
    assert _nombres(c) == ["Laura", "Carmen", "Maite", "Marga"]
