"""Editar horarios por semana (turnos partidos, repetir) y ausencias (vacaciones) desde OlivIA."""
from datetime import date

from sqlalchemy import select

from app.nucleo.modelos import Cita, Horario, Profesional
from tests.test_agenda_propia import DIA, F, ag, horas  # noqa: F401
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

PARTIDO = {"lunes": [["16:00", "20:00"], ["09:00", "14:00"]], "martes": [["09:00", "14:00"]]}


def test_guardar_semana_partida_y_repetir(cliente_api):
    _, n, c = cliente_api
    n.sync.profesionales()
    with n.sesiones() as s:
        pid = s.scalar(select(Profesional.id).where(Profesional.nombre == "Marga"))
    r = c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN,
              json={"fecha": "2026-12-23", "tramos": PARTIDO, "semanas": 3})
    assert r.status_code == 200 and r.json()["desde"] == "2026-12-21" and r.json()["hasta"] == "2027-01-10"
    for fecha in ("2026-12-21", "2027-01-04"):
        fila = next(p for p in c.get(f"/api/v1/horarios/semana?fecha={fecha}", headers=ADMIN).json()["profesionales"]
                    if p["profesional"] == "Marga")
        assert fila["horario_propio"] and fila["dias"][0]["tramos"] == [["09:00", "14:00"], ["16:00", "20:00"]]
        assert fila["dias"][2]["tramos"] == [] and fila["horas_semana"] == 14
    # La semana siguiente a las repetidas no cambia
    fila = next(p for p in c.get("/api/v1/horarios/semana?fecha=2027-01-11", headers=ADMIN).json()["profesionales"]
                if p["profesional"] == "Marga")
    assert not fila["horario_propio"]
    # Editar de nuevo no duplica filas
    c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN,
          json={"fecha": "2026-12-21", "tramos": {"lunes": [["10:00", "12:00"]]}, "semanas": 1})
    with n.sesiones() as s:
        assert s.query(Horario).filter(Horario.profesional_id == pid, Horario.koibox_id.is_(None)).count() == 3


def test_turnos_invalidos_y_permiso(cliente_api):
    _, n, c = cliente_api
    n.sync.profesionales()
    with n.sesiones() as s:
        pid = s.scalar(select(Profesional.id).limit(1))
    url = f"/api/v1/horarios/profesional/{pid}"
    mal = lambda tramos, **k: c.put(url, headers=ADMIN, json={"fecha": "2026-12-21", "tramos": tramos, **k})
    assert mal({"lunes": [["09:00", "14:00"], ["13:00", "18:00"]]}).status_code == 400  # se pisan
    assert mal({"lunes": [["14:00", "09:00"]]}).status_code == 400
    assert mal({"lunes": [["9h", "14:00"]]}).status_code == 400
    assert mal({}, semanas=0).status_code == 400
    assert c.put(url, json={"fecha": "2026-12-21", "tramos": {}}).status_code in (401, 403)


def test_vacaciones_quitan_huecos_y_avisan_de_citas(ag):
    a, n, ids = ag
    assert horas(a, ids, ["corte"], ids["p"])
    with n.sesiones() as s:
        from datetime import time
        s.add(Cita(koibox_id=9, fecha=DIA, hora_inicio=time(9), hora_fin=time(10), profesional_id=ids["p"]))
        s.commit()
    from fastapi.testclient import TestClient
    from app.main import app
    from app.nucleo.api import nucleo_actual
    app.dependency_overrides[nucleo_actual] = lambda: n
    c = TestClient(app)
    r = c.post("/api/v1/ausencias", headers=ADMIN, json={"profesional_id": ids["p"], "desde": F, "hasta": F,
                                                          "tipo": "vacaciones"})
    assert r.status_code == 200, r.text
    assert r.json()["citas_afectadas"] == 1 and r.json()["fechas_con_citas"] == [F]
    assert horas(a, ids, ["corte"], ids["p"]) == []
    assert horas(a, ids, ["corte"], ids["q"])  # la otra sigue trabajando
    semana = c.get(f"/api/v1/horarios/semana?fecha={F}", headers=ADMIN).json()
    maite = next(p for p in semana["profesionales"] if p["profesional"] == "Maite")
    assert maite["dias"][0]["ausencia"]["tipo"] == "vacaciones" and maite["dias"][0]["tramos"] == []
    lista = c.get(f"/api/v1/ausencias?desde={F}", headers=ADMIN).json()
    assert len(lista) == 1
    assert c.delete(f"/api/v1/ausencias/{lista[0]['id']}", headers=ADMIN).status_code == 200
    assert horas(a, ids, ["corte"], ids["p"])
    assert c.post("/api/v1/ausencias", headers=ADMIN, json={"profesional_id": ids["p"], "desde": "2026-12-22",
                                                             "hasta": F}).status_code == 400
    app.dependency_overrides.clear()


def test_repetir_en_semanas_concretas_y_plantillas(cliente_api):
    _, n, c = cliente_api
    n.sync.profesionales()
    with n.sesiones() as s:
        pid = s.scalar(select(Profesional.id).where(Profesional.nombre == "Marga"))
    t = {"lunes": [["09:00", "14:00"], ["16:00", "20:00"]]}
    # Editando la semana 52 de 2026: la 1 y la 3 caen en 2027, la 52 es la actual
    r = c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN,
              json={"fecha": "2026-12-23", "tramos": t, "numeros_semana": [1, 3, 8]})
    assert r.status_code == 200, r.text
    assert r.json()["lunes"] == ["2026-12-21", "2027-01-04", "2027-01-18", "2027-02-22"]
    for fecha, esperado in (("2027-01-18", 9), ("2027-01-11", None)):
        fila = next(p for p in c.get(f"/api/v1/horarios/semana?fecha={fecha}", headers=ADMIN).json()["profesionales"]
                    if p["profesional"] == "Marga")
        assert (fila["horas_semana"] if esperado else fila["horario_propio"]) == (esperado or False)
    # Sin la semana actual y con una semana que no existe
    r = c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN,
              json={"fecha": "2026-12-23", "tramos": t, "numeros_semana": [3], "incluir_actual": False})
    assert r.json()["lunes"] == ["2027-01-18"]
    assert c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN,
                 json={"fecha": "2026-12-23", "tramos": t, "numeros_semana": [60]}).status_code == 400
    # Plantillas
    assert c.post("/api/v1/horarios/plantillas", headers=ADMIN, json={"nombre": " ", "tramos": t}).status_code == 400
    p1 = c.post("/api/v1/horarios/plantillas", headers=ADMIN, json={"nombre": "Partido", "tramos": t}).json()
    c.post("/api/v1/horarios/plantillas", headers=ADMIN, json={"nombre": "Partido", "tramos": {"martes": [["10:00", "12:00"]]}})
    lista = c.get("/api/v1/horarios/plantillas", headers=ADMIN).json()
    assert len(lista) == 1 and lista[0]["tramos"] == {"martes": [["10:00", "12:00"]]}
    assert c.delete(f"/api/v1/horarios/plantillas/{p1['id']}", headers=ADMIN).status_code == 200
    assert c.get("/api/v1/horarios/plantillas", headers=ADMIN).json() == []
