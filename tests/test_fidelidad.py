"""Programa de puntos y amigas (Marketing › App clientes). Sin red."""

from datetime import datetime, timezone
from decimal import Decimal

from app.nucleo.modelos import Clienta, Venta
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_mis_citas import _con_nucleo, entorno  # noqa: F401
from tests.test_nucleo import cliente_api  # noqa: F401

URL = "/api/v1/marketing/fidelidad"


def test_reglas_puntos_canje_y_amigas(cliente_api):
    _, n, c = cliente_api
    crear(c)
    assert c.get(URL, headers=entrar(c)).status_code == 403
    with n.sesiones() as s:
        ana = Clienta(nombre="Ana", codigo="10")
        eva = Clienta(nombre="Eva", codigo="11")
        s.add_all([ana, eva])
        s.flush()
        s.add(Venta(ticket="T1", fecha=datetime.now(timezone.utc), clienta_id=ana.id, total=Decimal("120.50")))
        s.commit()
        ana_id, eva_id = ana.id, eva.id
    # Apagado: no canjea ni suma
    assert c.post(f"{URL}/canje", json={"clienta_id": ana_id}, headers=ADMIN).status_code == 409
    r = c.put(URL, headers=ADMIN, json={"activa": True, "puntos_por_euro": 1, "puntos_premio": 100, "premio_euros": 10, "puntos_amiga": 50})
    assert r.status_code == 200 and r.json()["desde"]
    x = c.get(f"{URL}/clienta/{ana_id}", headers=ADMIN).json()
    assert x["saldo"] == 120 and x["premios_disponibles"] == 1
    assert c.post(f"{URL}/canje", json={"clienta_id": eva_id}, headers=ADMIN).status_code == 409
    assert c.post(f"{URL}/canje", json={"clienta_id": ana_id}, headers=ADMIN).json()["saldo"] == 20
    assert c.post(f"{URL}/amiga", json={"invitadora_id": ana_id, "invitada_id": ana_id}, headers=ADMIN).status_code == 400
    assert c.post(f"{URL}/amiga", json={"invitadora_id": ana_id, "invitada_id": eva_id}, headers=ADMIN).status_code == 201
    assert c.post(f"{URL}/amiga", json={"invitadora_id": ana_id, "invitada_id": eva_id}, headers=ADMIN).status_code == 409
    assert c.get(f"{URL}/clienta/{eva_id}", headers=ADMIN).json()["saldo"] == 50
    d = c.get(URL, headers=ADMIN).json()
    assert d["premios_canjeados"] == 1 and d["parejas_amigas"] == 1 and len(d["movimientos"]) == 3


def test_clienta_ve_sus_puntos(entorno):
    c, h, n, _ = _con_nucleo(entorno)
    assert c.get("/api/clienta/puntos?ficha=7", headers=h).json() == {"activa": False}
    with n.sesiones() as s:
        from app.nucleo.marketing import _ajustes
        a = _ajustes(s)
        a.fid_activa, a.fid_desde = True, datetime.now().date()
        eva = s.query(Clienta).filter_by(koibox_id=7).one()
        s.add(Venta(ticket="T9", fecha=datetime.now(timezone.utc), clienta_id=eva.id, total=Decimal("40")))
        s.commit()
    r = c.get("/api/clienta/puntos?ficha=7", headers=h).json()
    assert r["activa"] and r["saldo"] == 40 and r["faltan"] == 60
    assert c.get("/api/clienta/puntos?ficha=8", headers=h).status_code == 403
