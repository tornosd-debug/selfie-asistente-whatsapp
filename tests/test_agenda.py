from datetime import date, datetime, time, timedelta
from decimal import Decimal

from app.nucleo import agenda as ag
from app.nucleo.modelos import AlarmaAgenda, Cita, EstadoCita, Servicio, Venta
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import HOY, FakeKoibox, cliente_api, entorno  # noqa: F401


def test_ingresos_y_clientas_en_el_centro(cliente_api, monkeypatch):
    _, n, c = cliente_api
    hoy = date(2026, 12, 18)
    with n.sesiones() as s:
        hecha, pend, anul = EstadoCita(nombre="Realizada"), EstadoCita(nombre="Pendiente"), EstadoCita(nombre="Anulada por centro")
        s.add_all([hecha, pend, anul])
        s.add_all([
            Cita(fecha=hoy, hora_inicio=time(10), hora_fin=time(11), estado=hecha, precio=Decimal("40")),
            Cita(fecha=hoy, hora_inicio=time(12), hora_fin=time(13), estado=pend, precio=Decimal("25.5")),
            Cita(fecha=hoy, hora_inicio=time(12), hora_fin=time(13), estado=anul, precio=Decimal("99")),
        ])
        s.commit()
        # Lo cobrado ese día (tickets), que es lo que Koibox llama «Ingresos realizados»
        s.add_all([Venta(fecha=datetime(2026, 12, 18, 10, 30), total=Decimal("47.5"), ticket="T1"),
                   Venta(fecha=datetime(2026, 12, 18, 11, 0), total=Decimal("9"), ticket="OLIVIA-000001", origen="olivia"),
                   Venta(fecha=datetime(2026, 12, 17, 18, 0), total=Decimal("30"), ticket="T0")])
        # Pendiente con servicios: cuenta el precio de los servicios, no el «precio» de la cita (que en Koibox sale a 0)
        lavado = Servicio(nombre="Lavado", precio=Decimal("8.9"))
        s.add(Cita(fecha=hoy, hora_inicio=time(16), hora_fin=time(17), estado=pend, precio=Decimal("0"), servicios=[lavado]))
        s.commit()
    r = c.get(f"/api/v1/agenda/ingresos?desde={hoy}", headers=ADMIN).json()
    assert r == {"realizados": 47.5, "pendientes": 34.4}
    crear(c, "ana")
    empleada = entrar(c, "ana")
    assert c.get(f"/api/v1/agenda/ingresos?desde={hoy}", headers=empleada).status_code == 403
    monkeypatch.setattr(ag, "_ahora_local", lambda: datetime(2026, 12, 18, 12, 20, tzinfo=ag.ZONA))
    dentro = c.get("/api/v1/agenda/en-el-centro", headers=empleada).json()
    assert len(dentro) == 1 and dentro[0]["minutos_en_centro"] == 20 and dentro[0]["precio"] == 25.5


def test_lista_de_espera(cliente_api):
    _, _, c = cliente_api
    assert c.post("/api/v1/agenda/espera", json={}, headers=ADMIN).status_code == 400
    assert c.post("/api/v1/agenda/espera", json={"nombre": "Eva", "franja": "noche"}, headers=ADMIN).status_code == 400
    e = c.post("/api/v1/agenda/espera", json={"nombre": "Eva", "telefono": "600111222", "servicios": "Láser axilas",
                                              "fecha": str(HOY), "franja": "tarde"}, headers=ADMIN).json()
    assert e["creada_por"] == "Administración" and not e["atendida"]
    assert len(c.get("/api/v1/agenda/espera", headers=ADMIN).json()) == 1
    c.patch(f"/api/v1/agenda/espera/{e['id']}", json={"atendida": True}, headers=ADMIN)
    assert c.get("/api/v1/agenda/espera", headers=ADMIN).json() == []
    assert len(c.get("/api/v1/agenda/espera?todas=true", headers=ADMIN).json()) == 1
    assert c.delete(f"/api/v1/agenda/espera/{e['id']}", headers=ADMIN).status_code == 204


def test_alarmas_que_tocan_y_se_repiten():
    lunes = date(2026, 12, 14)
    semanal = AlarmaAgenda(titulo="Pedido", fecha=lunes, repetir="semana")
    assert ag.toca(semanal, lunes + timedelta(days=7)) and not ag.toca(semanal, lunes + timedelta(days=1))
    assert not ag.toca(semanal, lunes - timedelta(days=7))
    assert ag.toca(AlarmaAgenda(titulo="x", fecha=lunes, repetir="mes"), date(2027, 1, 14))
    assert ag.toca(AlarmaAgenda(titulo="x", fecha=lunes, repetir="dia"), date(2027, 3, 1))


def test_alarmas_y_notas_por_api(cliente_api):
    _, _, c = cliente_api
    a = c.post("/api/v1/agenda/alarmas", json={"titulo": "Llamar a Eva", "fecha": str(HOY), "hora": "10:30"},
               headers=ADMIN).json()
    assert c.get(f"/api/v1/agenda/alarmas?dia={HOY}", headers=ADMIN).json()[0]["hora"] == "10:30"
    c.patch(f"/api/v1/agenda/alarmas/{a['id']}", json={"confirmada": True}, headers=ADMIN)
    assert c.get(f"/api/v1/agenda/alarmas?dia={HOY}", headers=ADMIN).json() == []
    assert c.post("/api/v1/agenda/alarmas", json={"titulo": "x", "fecha": str(HOY), "repetir": "año"},
                  headers=ADMIN).status_code == 400

    crear(c, "ana")
    crear(c, "lu")
    ana, lu = entrar(c, "ana"), entrar(c, "lu")
    nota = c.post("/api/v1/agenda/notas", json={"titulo": "Cambio de turno", "observaciones": "Viernes"},
                  headers=ana).json()
    assert nota["propietaria"] == "Ana"
    assert c.patch(f"/api/v1/agenda/notas/{nota['id']}", json={"titulo": "otra"}, headers=lu).status_code == 403
    assert c.patch(f"/api/v1/agenda/notas/{nota['id']}", json={"titulo": "Turno"}, headers=ana).json()["titulo"] == "Turno"
    assert c.delete(f"/api/v1/agenda/notas/{nota['id']}", headers=ADMIN).status_code == 204
