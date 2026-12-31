"""Tarjeta regalo pedida por la web: pedido, pago confirmado y asignación."""

import base64

import pytest

from app.nucleo import tarjeta_regalo_web as trw
from app.nucleo.modelos import Servicio, TarjetaRegalo
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures
from tests.test_redsys import CLAVE, H, aviso

PED = {"importe": 150, "servicios_ids": [], "para": "Encarna López", "de": "tu hermana Inmaculada",
       "comprador": "Inmaculada López", "movil": "600 11 22 33"}


@pytest.fixture
def web(monkeypatch, cliente_api):
    monkeypatch.setenv("REDSYS_FUC", "999008881")
    monkeypatch.setenv("COBRO_CLIENTAS", "si")
    monkeypatch.setenv("REDSYS_CLAVE", CLAVE)
    monkeypatch.setattr(trw.threading, "Thread", lambda target, args=(), daemon=True: type("T", (), {"start": lambda self: None})())
    return cliente_api


def test_config_y_pedido_pendiente(web):
    _, n, c = web
    with n.sesiones() as s:
        s.add(Servicio(nombre="Higiene hidra facial", precio=60, duracion_min=30, online=True, activo=True))
        s.commit()
    cfg = c.get("/api/v1/publico/tarjeta-regalo/config").json()
    assert cfg["importes"] == [25, 50, 75, 100, 150, 200]
    assert [x["nombre"] for x in cfg["servicios"]] == ["Higiene hidra facial"]
    r = c.post("/api/v1/publico/tarjeta-regalo/pedido", json={**PED, "servicios_ids": [cfg["servicios"][0]["id"]]})
    assert r.status_code == 201, r.text
    assert "/pagar/" in r.json()["pago_enlace"]
    with n.sesiones() as s:
        t = s.query(TarjetaRegalo).one()
        assert t.estado_pago == "pendiente" and t.saldo == 0 and len(t.codigo) == 5 and t.codigo.isdigit()
        assert t.pagador_movil == "600112233"


def test_importe_y_servicio_invalidos(web):
    _, _, c = web
    assert c.post("/api/v1/publico/tarjeta-regalo/pedido", json={**PED, "importe": 30}).status_code == 422
    assert c.post("/api/v1/publico/tarjeta-regalo/pedido", json={**PED, "servicios_ids": [999]}).status_code == 422


def test_pago_confirmado_activa_la_tarjeta_y_se_asigna(web):
    _, n, c = web
    r = c.post("/api/v1/publico/tarjeta-regalo/pedido", json=PED).json()
    token = r["pago_enlace"].rsplit("/", 1)[1]
    with n.sesiones() as s:
        from app.nucleo.modelos import PagoRedsys
        p = s.query(PagoRedsys).filter_by(token=token).one()
        pedido, cent = p.pedido, p.importe_cent
    assert cent == 15000
    assert c.post("/api/v1/pagos/redsys/notificacion", data=aviso(pedido, cent)).status_code == 200
    with n.sesiones() as s:
        t = s.query(TarjetaRegalo).one()
        assert t.estado_pago == "pagada" and t.saldo == 150 and t.caduca is not None
        tid = t.id
    t_ = c.get("/api/v1/marketing/tarjetas", headers=H).json()
    assert t_["tarjetas"][0]["estado"] == "activa"
    assert c.get(f"/api/v1/marketing/tarjetas/{tid}/video", headers=H).status_code == 404  # sin vídeo todavía


def test_en_tres_meses():
    from datetime import date
    assert str(trw._en_tres_meses(date(2026, 11, 30))) == "2027-02-28"
    assert str(trw._en_tres_meses(date(2026, 12, 29))) == "2027-03-29"


def test_muestra_con_rangos(web):
    _, n, c = web
    assert c.get("/api/v1/publico/tarjeta-regalo/muestra.mp4").status_code == 404
    with n.sesiones() as s:
        s.add(TarjetaRegalo(codigo="MUESTRA", importe=0, saldo=0, anulada=True, estado_pago="muestra", video=b"0123456789"))
        s.commit()
    r = c.get("/api/v1/publico/tarjeta-regalo/muestra.mp4")
    assert r.status_code == 200 and r.content == b"0123456789"
    r = c.get("/api/v1/publico/tarjeta-regalo/muestra.mp4", headers={"Range": "bytes=2-4"})
    assert r.status_code == 206 and r.content == b"234" and r.headers["content-range"] == "bytes 2-4/10"
    assert c.get("/api/v1/marketing/tarjetas", headers=H).json()["tarjetas"] == []  # la muestra no sale en la lista


def test_regalo_desde_la_cuenta_de_la_clienta(web, monkeypatch):
    """Una clienta con sesión pide la tarjeta sin dar sus datos: el comprador sale de su ficha y la ve en su lista."""
    from app import mis_citas
    from app.main import app as aplicacion
    _, n, c = web
    with n.sesiones() as s:
        s.add(Servicio(nombre="Radiofrecuencia", precio=60, duracion_min=30, online=True, activo=True))
        s.commit()
        sid = s.query(Servicio).first().id
    monkeypatch.setattr(mis_citas, "_fichas", lambda a, tel: [{"id": 7, "nombre": "Inmaculada López"}])
    aplicacion.dependency_overrides[mis_citas.sesion] = lambda: "34600112233"
    aplicacion.dependency_overrides[mis_citas.get_asistente] = lambda: None
    aplicacion.dependency_overrides[mis_citas.get_nucleo] = lambda: n
    try:
        r = c.post("/api/clienta/tarjeta-regalo", json={"ficha": 7, "importe": 100, "servicios_ids": [sid],
                                                         "para": "Encarna López", "de": "tu hermana Inmaculada"})
        assert r.status_code == 201 and r.json()["pago_enlace"]
        malo = c.post("/api/clienta/tarjeta-regalo", json={"ficha": 99, "importe": 100, "para": "Ana", "de": "Eva"})
        assert malo.status_code == 403
        with n.sesiones() as s:
            t = s.query(TarjetaRegalo).filter_by(creada_por="App clienta").one()
            assert (t.pagador_nombre, t.pagador_movil, t.estado_pago) == ("Inmaculada López", "600112233", "pendiente")
        lista = c.get("/api/clienta/tarjetas-regalo").json()["tarjetas"]
        assert lista[0]["estado"] == "pendiente" and lista[0]["codigo"] == ""
    finally:
        for dep in (mis_citas.sesion, mis_citas.get_asistente, mis_citas.get_nucleo):
            aplicacion.dependency_overrides.pop(dep, None)


def test_config_no_lista_lo_que_no_sale_online(web):
    """Solo salen los servicios reservables online con precio y duración, como en /reservar/."""
    _, n, c = web
    with n.sesiones() as s:
        s.add_all([Servicio(nombre="Facial visible", precio=40, duracion_min=30, online=True, activo=True),
                   Servicio(nombre="Interno a 0 €", precio=0, duracion_min=15, online=True, activo=True),
                   Servicio(nombre="Sin online", precio=40, duracion_min=30, online=False, activo=True),
                   Servicio(nombre="Inactivo", precio=40, duracion_min=30, online=True, activo=False)])
        s.commit()
    nombres = [x["nombre"] for x in c.get("/api/v1/publico/tarjeta-regalo/config").json()["servicios"]]
    assert nombres == ["Facial visible"]


def test_ultimas_compras_de_la_clienta(web, monkeypatch):
    """Sus 3 últimas compras reales, sin devoluciones, y solo de su ficha."""
    from datetime import datetime, timezone
    from decimal import Decimal
    from app import mis_citas
    from app.main import app as aplicacion
    from app.nucleo.modelos import Clienta, LineaVenta, Venta
    _, n, c = web
    with n.sesiones() as s:
        cl = Clienta(nombre="Ana", koibox_id=7, movil_normalizado="600112233")
        s.add(cl)
        s.flush()
        for i in range(5):
            v = Venta(ticket=f"T-{i}", fecha=datetime(2026, 12, 20 + i, 10, tzinfo=timezone.utc), clienta_id=cl.id,
                      total=Decimal(30 + i), forma_pago="tarjeta")
            v.lineas.append(LineaVenta(concepto=f"Facial {i}", total=Decimal(30 + i)))
            s.add(v)
        s.add(Venta(ticket="R-9", fecha=datetime(2026, 12, 30, tzinfo=timezone.utc), clienta_id=cl.id, total=Decimal(-10)))
        s.commit()
    monkeypatch.setattr(mis_citas, "_fichas", lambda a, tel: [{"id": 7, "nombre": "Ana"}])
    aplicacion.dependency_overrides[mis_citas.sesion] = lambda: "34600112233"
    aplicacion.dependency_overrides[mis_citas.get_asistente] = lambda: None
    aplicacion.dependency_overrides[mis_citas.get_nucleo] = lambda: n
    try:
        r = c.get("/api/clienta/compras", params={"ficha": 7}).json()["compras"]
        assert [x["conceptos"] for x in r] == [["Facial 4"], ["Facial 3"], ["Facial 2"]]
        assert c.get("/api/clienta/compras", params={"ficha": 99}).status_code == 403
    finally:
        for dep in (mis_citas.sesion, mis_citas.get_asistente, mis_citas.get_nucleo):
            aplicacion.dependency_overrides.pop(dep, None)


def test_cobro_a_clientas_apagado_no_genera_enlace(web, monkeypatch):
    monkeypatch.delenv("COBRO_CLIENTAS", raising=False)
    from app.nucleo.redsys import Config
    assert Config().lista and not Config().cobro_clientas
