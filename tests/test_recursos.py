"""Cabinas y equipos: copia desde Koibox, importación, API y aviso de cabina ocupada."""

from datetime import timedelta

import httpx
from sqlalchemy import select

from app.nucleo.modelos import Cita, Recurso, Servicio
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import HOY, MANANA, FakeKoibox, cita_koibox, cliente_api, entorno  # noqa: F401


def con_recursos(fk: FakeKoibox) -> None:
    """Koibox con dos recursos: el servicio 1 usa la cabina 9 y las citas 100 y 101 la ocupan a la vez."""
    original = fk.handler

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/recursos":
            fk.peticiones.append(req)
            return fk.pagina([{"id": 9, "nombre": "Cabina 1", "capacidad": 1, "color": "#ff0000", "is_active": True,
                               "servicios": [1]},
                              {"id": 10, "nombre": "Láser diodo", "capacidad": 2, "is_active": True}])
        if req.url.path == "/api/servicios/":
            fk.peticiones.append(req)
            return fk.pagina([{"id": 1, "nombre": "Láser piernas", "precio": "60.00", "duracion": "00:45:00",
                               "is_active": True, "recursos": [{"value": 9, "text": "Cabina 1"},
                                                               {"value": 10, "text": "Láser diodo"}]}])
        return original(req)

    fk.handler = handler
    for i, cita in enumerate(fk.citas):
        cita["recursos"] = [{"value": 9, "text": "Cabina 1"}, {"value": 10, "text": "Láser diodo"}] if i < 2 else []
    fk.citas[2]["recursos"] = [{"value": 10, "text": "Láser diodo"}]


def test_copia_de_koibox_enlaza_servicios_y_citas(entorno):
    fk, n = entorno
    con_recursos(fk)
    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(lambda r: fk.handler(r)))
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=1))
    with n.sesiones() as s:
        cabina = s.scalar(select(Recurso).where(Recurso.koibox_id == 9))
        assert cabina.color == "#ff0000" and [x.nombre for x in cabina.servicios] == ["Láser piernas"]
        laser = s.scalar(select(Servicio).where(Servicio.koibox_id == 1))
        assert sorted(r.nombre for r in laser.recursos) == ["Cabina 1", "Láser diodo"]
        cita = s.scalar(select(Cita).where(Cita.koibox_id == 100))
        assert sorted(r.nombre for r in cita.recursos) == ["Cabina 1", "Láser diodo"]
    assert all(r.method == "GET" for r in fk.peticiones)


def test_aviso_cuando_se_pasa_la_capacidad(cliente_api):
    fk, n, c = cliente_api
    con_recursos(fk)
    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(lambda r: fk.handler(r)))
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=1))
    citas = {x["koibox_id"]: x for x in c.get(f"/api/v1/citas?desde={MANANA}", headers=ADMIN).json()}
    # 100 y 101 a la vez en la Cabina 1 (capacidad 1); el láser admite 2, pero 100, 101 y 102 son 3
    assert citas[100]["avisos"]["recursos_ocupados"] == ["Cabina 1", "Láser diodo"]
    assert citas[102]["avisos"]["recursos_ocupados"] == ["Láser diodo"]
    assert citas[103]["avisos"] is None and citas[100]["recursos"] == ["Cabina 1", "Láser diodo"]
    # El catálogo dice qué recursos usa cada servicio
    assert next(s for s in c.get("/api/v1/servicios", headers=ADMIN).json()
                                              if s["nombre"] == "Láser piernas")["recursos"] == ["Cabina 1", "Láser diodo"]


def test_api_recursos_propios(cliente_api):
    _, n, c = cliente_api
    n.sync.catalogo()
    crear(c)
    lista = c.get("/api/v1/recursos", headers=entrar(c)).json()
    de_koibox = next(r for r in lista if r["de_koibox"])
    assert c.post("/api/v1/recursos", headers=entrar(c), json={"nombre": "Cabina 3"}).status_code == 403
    with n.sesiones() as s:
        laser = s.scalar(select(Servicio).where(Servicio.koibox_id == 1)).id
    r = c.post("/api/v1/recursos", headers=ADMIN,
               json={"nombre": "Radiofrecuencia", "capacidad": 1, "color": "#336699", "servicio_ids": [laser]})
    assert r.status_code == 201 and r.json()["servicios"][0]["id"] == laser
    rid = r.json()["id"]
    assert c.patch(f"/api/v1/recursos/{rid}", headers=ADMIN, json={"color": "rojo"}).status_code == 400
    assert c.patch(f"/api/v1/recursos/{rid}", headers=ADMIN, json={"servicio_ids": [99999]}).status_code == 400
    r = c.patch(f"/api/v1/recursos/{rid}", headers=ADMIN, json={"capacidad": 2, "activo": False})
    assert r.json()["capacidad"] == 2 and r.json()["activo"] is False
    # La copia de Koibox no le quita al servicio el recurso propio
    n.sync.catalogo()
    with n.sesiones() as s:
        assert "Radiofrecuencia" in [x.nombre for x in s.get(Servicio, laser).recursos]


def test_importar_citas_con_recursos(cliente_api):
    _, n, c = cliente_api
    n.sync.catalogo()  # trae «Cabina 1» de Koibox
    viejo = (HOY - timedelta(days=400)).isoformat()
    tsv = ("Cliente\tTeléfono\tEmpleado\tFecha\tHora\tEstado\tServicios\tRecursos\n"
           f'Ana Pérez\t622000111\tMarga\t{viejo}\t10:00\tRealizada\tLáser piernas\t"Cabina 1\nMáquina vieja"\n'
           f"Eva Ruiz\t633000111\tMarga\t{viejo}\t11:00\tRealizada\tLáser piernas\tcabina 1, Máquina vieja\n")
    d = c.post("/api/v1/importar/citas", headers=ADMIN,
               files={"archivo": ("agenda.txt", tsv.encode("utf-8"), "text/plain")}).json()
    assert d["importadas"] == 2 and d["recursos_nuevos"] == 1
    with n.sesiones() as s:
        for cita in s.scalars(select(Cita).where(Cita.koibox_id.is_(None))):
            assert sorted(r.nombre for r in cita.recursos) == ["Cabina 1", "Máquina vieja"]
        vieja = s.scalar(select(Recurso).where(Recurso.nombre == "Máquina vieja"))
        assert vieja.activo is False and vieja.koibox_id is None


def test_olivia_no_da_horas_con_la_cabina_llena(cliente_api):
    fk, n, c = cliente_api
    con_recursos(fk)
    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(lambda r: fk.handler(r)))
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=1))
    # Citas 100-102 a las 10:00-10:45: Cabina 1 (capacidad 1) y Láser diodo (capacidad 2) llenos
    assert n.horas_sin_recurso(MANANA, [1], ["09:00", "09:30", "10:30", "10:45"], 45) == {"09:30", "10:30"}
    assert n.horas_sin_recurso(MANANA, [2], ["10:00"], 45) == set()  # servicio sin recursos
    # Otra cabina del mismo tipo es alternativa: con la Cabina 2 libre, solo frena el láser
    with n.sesiones() as s:
        laser = s.scalar(select(Servicio).where(Servicio.koibox_id == 1))
        equipo = s.scalar(select(Recurso).where(Recurso.koibox_id == 10))
        laser.recursos = [r for r in laser.recursos if r.koibox_id != 10] + [Recurso(nombre="Cabina 2")]
        equipo.capacidad = 5
        s.commit()
    assert n.horas_sin_recurso(MANANA, [1], ["10:00"], 45) == set()


def test_editar_y_borrar_equipos_de_koibox_sin_que_la_copia_los_pise(cliente_api):
    from app.nucleo.modelos import PlantillaConsentimiento, VersionConsentimiento
    fk, n, c = cliente_api
    con_recursos(fk)
    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(lambda r: fk.handler(r)))
    n.sync.catalogo()
    crear(c)
    lista = c.get("/api/v1/recursos", headers=entrar(c)).json()
    laser = next(r for r in lista if r["nombre"] == "Láser diodo")
    assert c.patch(f"/api/v1/recursos/{laser['id']}", headers=entrar(c), json={"capacidad": 3}).status_code == 403
    r = c.patch(f"/api/v1/recursos/{laser['id']}", headers=ADMIN, json={"nombre": "Láser LXD", "capacidad": 3}).json()
    assert r["nombre"] == "Láser LXD" and r["gestion_local"] is True
    n.sync.catalogo()  # la copia no lo renombra ni le cambia la capacidad
    r = next(x for x in c.get("/api/v1/recursos", headers=ADMIN).json() if x["id"] == laser["id"])
    assert r["nombre"] == "Láser LXD" and r["capacidad"] == 3

    # Un consentimiento asignado al equipo: borrar pide confirmar y lo desasigna
    p = c.post("/api/v1/consentimientos", headers=ADMIN,
               json={"nombre": "Láser equipo", "texto": "Texto del consentimiento de láser por equipo.",
                     "recurso_ids": [laser["id"]]}).json()
    uso = c.get(f"/api/v1/recursos/{laser['id']}/uso", headers=ADMIN).json()
    assert uso["consentimientos"] == ["Láser equipo"]
    assert c.delete(f"/api/v1/recursos/{laser['id']}", headers=entrar(c)).status_code == 403
    assert c.delete(f"/api/v1/recursos/{laser['id']}", headers=ADMIN).status_code == 409
    assert c.delete(f"/api/v1/recursos/{laser['id']}?confirmar=true", headers=ADMIN).json()["ok"] is True
    assert all(x["id"] != laser["id"] for x in c.get("/api/v1/recursos", headers=ADMIN).json())
    assert next(x for x in c.get("/api/v1/consentimientos", headers=ADMIN).json() if x["id"] == p["id"])["recursos"] == []
    assert c.delete(f"/api/v1/recursos/{laser['id']}?confirmar=true", headers=ADMIN).status_code == 404
    n.sync.catalogo()  # y la copia de Koibox no lo vuelve a crear
    assert all(x["id"] != laser["id"] for x in c.get("/api/v1/recursos", headers=ADMIN).json())
    assert all(x["nombre"] != "Láser LXD" for x in c.get("/api/v1/recursos", headers=ADMIN).json())
