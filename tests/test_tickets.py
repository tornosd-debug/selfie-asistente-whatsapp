from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.nucleo.modelos import (BonoVendido, Clienta, EventoSif, MovimientoCaja, MovimientoStock, Producto, Profesional, Servicio, TicketPropio,
                                Venta)
from app.nucleo.tickets import comprobar_cadenas, huella_registro
from tests.test_equipo import ADMIN
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401


@pytest.fixture(autouse=True)
def _tickets_apagados(cliente_api):
    """La migración 0049 enciende los tickets en producción; las pruebas parten del estado de fábrica."""
    _, n, _ = cliente_api
    with n.sesiones() as s:
        s.execute(text("UPDATE ajustes_tickets SET activo = :f, nif = '', razon_social = '', domicilio = '', activado_en = NULL"),
                  {"f": False})
        s.commit()
    yield


def _datos(n):
    with n.sesiones() as s:
        maite, eva = Profesional(nombre="Maite"), Clienta(nombre="Eva")
        laser = Servicio(nombre="Láser axilas", precio=Decimal("30"))
        champu = Producto(nombre="Champú", precio=Decimal("12.10"), iva=Decimal("21"))
        s.add_all([maite, eva, laser, champu])
        s.commit()
        return maite.id, eva.id, laser.id, champu.id


def _encender(c, completo=True):
    r = c.put("/api/v1/tickets/ajustes", headers=ADMIN, json={"nif": "B12345678", "razon_social": "Selfie Beauty S.L.",
                                                              "domicilio": "Calle Sol 1, Sevilla", "activo": True,
                                                              "confirmo_corte_con_koibox": True})
    assert r.status_code == 200, r.text


def test_huella_coincide_con_el_ejemplo_publicado():
    # Ejemplo de la documentación técnica de la AEAT (primer registro de una cadena)
    h = huella_registro("89890001K", "12345678/G33", date(2024, 1, 1), "F1", Decimal("12.35"), Decimal("123.45"), "",
                        "2024-01-01T19:20:30+01:00")
    assert h == "3C464DAF61ACB827C65FDA19F352A4E3BDC2C640E9E9FC4CC058073F38F12F60"


def test_apagado_no_emite_y_encender_exige_datos_y_confirmacion(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, _ = _datos(n)
    venta = {"vendedora_id": maite, "lineas": [{"servicio_id": laser, "precio": 30}], "forma_pago": "Efectivo"}
    assert c.post("/api/v1/tickets/cobrar", json=venta, headers=ADMIN).status_code == 409
    assert c.get("/api/v1/tickets/estado", headers=ADMIN).json()["activo"] is False
    assert c.put("/api/v1/tickets/ajustes", json={"activo": True}, headers=ADMIN).status_code == 409
    r = c.put("/api/v1/tickets/ajustes", json={"nif": "b-1234 5678", "razon_social": "X", "domicilio": "Y", "activo": True}, headers=ADMIN)
    assert r.status_code == 409 and "Koibox" in r.json()["detail"]
    _encender(c)
    assert c.get("/api/v1/tickets/estado", headers=ADMIN).json()["nif"] == "B12345678"


def test_cobrar_numera_encadena_y_cuenta_en_caja(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, champu = _datos(n)
    _encender(c)
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={
        "vendedora_id": maite, "clienta_id": eva,
        "lineas": [{"servicio_id": laser, "precio": 30}, {"producto_id": champu, "precio": 12.10, "cantidad": 2}],
        "pagos": [{"forma": "Efectivo", "importe": 20}, {"forma": "Tarjeta", "importe": 34.2}]})
    assert r.status_code == 201, r.text
    t = r.json()["ticket"]
    assert t["numero_serie"] == "T-000001" and t["total"] == 54.2 and t["tipo"] == "F2"
    assert t["huella_anterior"] == "" and len(t["huella"]) == 64
    assert {d["iva"] for d in t["desglose"]} == {21.0}
    assert round(sum(d["base"] + d["cuota"] for d in t["desglose"]), 2) == 54.2
    t2 = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={
        "lineas": [{"servicio_id": laser, "precio": 30}], "forma_pago": "Bizum"}).json()["ticket"]
    assert t2["numero_serie"] == "T-000002" and t2["huella_anterior"] == t["huella"]
    # La fecha del ticket es siempre hoy, aunque pidan otra
    r3 = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"fecha": "2020-01-01", "lineas": [{"concepto": "Libre", "precio": 5}], "forma_pago": "Efectivo"})
    assert r3.json()["ticket"]["fecha"] != "2020-01-01"
    with n.sesiones() as s:
        movs = s.query(MovimientoCaja).filter_by(origen="olivia-ticket").all()
        assert sorted((m.forma_pago, float(m.importe)) for m in movs)[:2] == [("Bizum", 30.0), ("Efectivo", 5.0)]
    dia = c.get("/api/v1/caja/dia/" + t["fecha"], headers=ADMIN).json()
    assert dia["caja_del_dia"] == 89.2
    assert dia["ventas_por_forma"]["Efectivo"] == 25.0 and dia["ventas_por_forma"]["Tarjeta"] == 34.2
    assert c.get("/api/v1/tickets/sistema/integridad", headers=ADMIN).json()["ok"] is True
    html = c.get(f"/api/v1/tickets/{t['id']}/imprimir", headers=ADMIN)
    assert "Selfie Beauty" in html.text and "data:image/png;base64" in html.text and "FACTURA SIMPLIFICADA" in html.text and "B12345678" in html.text and "IVA incluido" in html.text


def test_pagos_deuda_y_limites(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, _ = _datos(n)
    _encender(c)
    base = {"lineas": [{"servicio_id": laser, "precio": 30}]}
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={**base, "pagos": [{"forma": "Efectivo", "importe": 10}]}).status_code == 400  # deuda sin cliente
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={**base, "pagos": [{"forma": "Efectivo", "importe": 31}]}).status_code == 400
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={**base, "pagos": [{"forma": "Trueque", "importe": 30}]}).status_code == 400
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"lineas": [{"concepto": "Mucho", "precio": 3001}], "forma_pago": "Efectivo"}).status_code == 409
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={**base, "clienta_id": eva, "pagos": [{"forma": "Efectivo", "importe": 10}]}).json()
    assert r["deuda"] == 20.0
    cobro = c.post(f"/api/v1/tickets/deudas/{r['venta_id']}/cobro", headers=ADMIN, json={"forma": "Tarjeta", "importe": 15}).json()
    assert cobro["queda"] == 5.0
    assert c.post(f"/api/v1/tickets/deudas/{r['venta_id']}/cobro", headers=ADMIN, json={"forma": "Tarjeta", "importe": 6}).status_code == 409
    dia = c.get("/api/v1/caja/dia/" + r["ticket"]["fecha"], headers=ADMIN).json()
    assert dia["ventas_por_forma"]["Efectivo"] == 10.0
    # Los números no se queman con los rechazos: el siguiente ticket es el 2
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={**base, "forma_pago": "Efectivo"}).json()["ticket"]["numero_serie"] == "T-000002"


def test_devolucion_parcial_y_total_con_rectificativa(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, champu = _datos(n)
    _encender(c)
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"vendedora_id": maite, "clienta_id": eva, "forma_pago": "Efectivo",
        "lineas": [{"servicio_id": laser, "precio": 30}, {"producto_id": champu, "precio": 12.10, "cantidad": 2}]}).json()
    t = r["ticket"]
    detalle = c.get(f"/api/v1/tickets/{t['id']}", headers=ADMIN).json()
    champu_id = next(l["linea_id"] for l in detalle["lineas"] if l["tipo"] == "producto")
    assert c.post(f"/api/v1/tickets/{t['id']}/devolver", headers=ADMIN, json={"motivo": "ab"}).status_code == 422
    d = c.post(f"/api/v1/tickets/{t['id']}/devolver", headers=ADMIN, json={"motivo": "No le gustó", "lineas": [{"linea_id": champu_id, "cantidad": 1}]})
    assert d.status_code == 201, d.text
    rect = d.json()["ticket"]
    assert rect["numero_serie"] == "R-000001" and rect["tipo"] == "R5" and rect["total"] == -12.1 and rect["rectifica_id"] == t["id"]
    assert c.post(f"/api/v1/tickets/{t['id']}/devolver", headers=ADMIN, json={"motivo": "Demasiado", "lineas": [{"linea_id": champu_id, "cantidad": 2}]}).status_code == 409
    # Devolver «todo lo que queda»: 1 champú + el láser, sin pasarse ni dejar céntimos
    resto = c.post(f"/api/v1/tickets/{t['id']}/devolver", headers=ADMIN, json={"motivo": "Cierra el ticket"}).json()["ticket"]
    assert resto["total"] == -(54.2 - 12.1) and resto["numero_serie"] == "R-000002"
    assert c.post(f"/api/v1/tickets/{t['id']}/devolver", headers=ADMIN, json={"motivo": "Otra vez"}).status_code == 409
    assert c.post(f"/api/v1/tickets/{rect['id']}/devolver", headers=ADMIN, json={"motivo": "Rectificar rectificativa"}).status_code == 409
    dia = c.get("/api/v1/caja/dia/" + t["fecha"], headers=ADMIN).json()
    assert dia["ventas_por_forma"]["Efectivo"] == 0.0
    assert "Rectifica" in c.get(f"/api/v1/tickets/{rect['id']}/imprimir", headers=ADMIN).text
    assert c.get("/api/v1/tickets/sistema/integridad", headers=ADMIN).json()["ok"] is True


def test_bono_se_vende_con_ticket_y_sus_sesiones_no_cobran(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, _ = _datos(n)
    _encender(c)
    linea = {"concepto": "Bono 5 axilas", "tipo": "bono", "precio": 100, "bono_servicios": [{"servicio_id": laser, "sesiones": 5}]}
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"lineas": [linea], "forma_pago": "Tarjeta"}).status_code == 400  # sin cliente
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"clienta_id": eva, "lineas": [linea], "forma_pago": "Tarjeta"}).json()
    with n.sesiones() as s:
        bono = s.query(BonoVendido).one()
        sid, bid = bono.servicios[0].id, bono.id
        assert bono.limite_sesiones == 5 and bono.servicios[0].restantes == 5
    u = c.post(f"/api/v1/bonos-olivia/{bid}/sesion", headers=ADMIN, json={"bono_servicio_id": sid, "profesional_id": maite})
    assert u.status_code == 201 and u.json()["restantes"] == 4
    with n.sesiones() as s:
        assert s.query(Venta).filter_by(origen="olivia-bono").one().total == 0
    dia = c.get("/api/v1/caja/dia/" + r["ticket"]["fecha"], headers=ADMIN).json()
    assert dia["caja_del_dia"] == 100.0  # la sesión no suma otra vez


def test_registros_inalterables_y_cadena_detecta_manipulacion(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, _ = _datos(n)
    _encender(c)
    for _i in range(2):
        c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"lineas": [{"servicio_id": laser, "precio": 30}], "forma_pago": "Efectivo"})
    with n.sesiones() as s:
        t = s.query(TicketPropio).first()
        t.importe_total = Decimal("1")
        with pytest.raises(ValueError):
            s.commit()
        s.rollback()
        s.delete(s.query(EventoSif).first())
        with pytest.raises(ValueError):
            s.commit()
        s.rollback()
    # Aunque alguien se salte la aplicación, la base de datos también lo rechaza
    with n.engine.begin() as conexion:
        with pytest.raises(DBAPIError):
            conexion.execute(text("UPDATE tickets_propios SET importe_total = 1"))
    with n.engine.begin() as conexion:
        with pytest.raises(DBAPIError):
            conexion.execute(text("DELETE FROM eventos_sif"))
    with n.sesiones() as s:
        assert comprobar_cadenas(s)["ok"]


def test_eventos_del_sistema_y_cierre_de_caja(cliente_api):
    _, n, c = cliente_api
    _datos(n)
    c.put("/api/v1/caja/cierre/2026-12-19", headers=ADMIN, json={"recuento": {}, "retirada": 0, "tarjeta_real": 0, "siguiente_jornada": 0})
    assert c.get("/api/v1/tickets/sistema/eventos", headers=ADMIN).json()["total"] == 0  # apagado: no registra
    _encender(c)
    c.put("/api/v1/caja/cierre/2026-12-19", headers=ADMIN, json={"recuento": {}, "retirada": 0, "tarjeta_real": 0, "siguiente_jornada": 0})
    tipos = [e["tipo"] for e in c.get("/api/v1/tickets/sistema/eventos", headers=ADMIN).json()["eventos"]]
    assert tipos == ["cierre_caja", "ajustes"]
    assert c.get("/api/v1/tickets/sistema/exportar", headers=ADMIN).status_code == 200
    assert c.get("/api/v1/tickets/sistema/integridad", headers=ADMIN).json()["eventos_revisados"] >= 3


def test_solo_admin_toca_ajustes_y_series_se_congelan(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, _ = _datos(n)
    _encender(c)
    c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"lineas": [{"servicio_id": laser, "precio": 30}], "forma_pago": "Efectivo"})
    assert c.put("/api/v1/tickets/ajustes", headers=ADMIN, json={"serie_ticket": "Z"}).status_code == 409
    assert c.put("/api/v1/tickets/ajustes", headers=ADMIN, json={"pie": "Gracias"}).status_code == 200
    assert c.get("/api/v1/tickets/sistema/integridad").status_code == 401


def test_las_migraciones_forman_una_sola_cadena():
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config()
    cfg.set_main_option("script_location", str(Path("app/nucleo/migraciones").resolve()))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1


def test_stock_baja_al_vender_y_vuelve_al_devolver(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, champu = _datos(n)
    with n.sesiones() as s:
        s.get(Producto, champu).existencias = 3
        s.commit()
    _encender(c)
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"forma_pago": "Efectivo", "lineas": [{"producto_id": champu, "precio": 12.10, "cantidad": 2}]}).json()
    with n.sesiones() as s:
        assert s.get(Producto, champu).existencias == 1
    c.post(f"/api/v1/tickets/{r['ticket']['id']}/devolver", headers=ADMIN, json={"motivo": "No lo quiere"})
    with n.sesiones() as s:
        assert s.get(Producto, champu).existencias == 3
        assert [m.tipo for m in s.query(MovimientoStock).order_by(MovimientoStock.id)] == ["salida", "entrada"]


def test_vender_tarjeta_regalo_y_pack_y_devolver(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, _ = _datos(n)
    _encender(c)
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"forma_pago": "Tarjeta", "lineas": [
        {"concepto": "Tarjeta regalo 50 €", "tipo": "tarjeta_regalo", "precio": 50, "tarjeta": {"para": "Ana", "de": "Eva"}}]}).json()
    codigo = r["tarjetas"][0]["codigo"]
    assert codigo.startswith("SB-")
    # se paga otro ticket con ella
    p = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"lineas": [{"servicio_id": laser, "precio": 30}],
                                                              "pagos": [{"forma": "Tarjeta regalo", "importe": 30, "codigo": codigo}]})
    assert p.status_code == 201
    # ya gastada en parte: no se puede devolver
    assert c.post(f"/api/v1/tickets/{r['ticket']['id']}/devolver", headers=ADMIN, json={"motivo": "Quiere el dinero"}).status_code == 409
    pack = {"concepto": "Pack 3 láser", "tipo": "pack", "precio": 75, "bono_servicios": [{"servicio_id": laser, "sesiones": 3}]}
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"clienta_id": eva, "forma_pago": "Efectivo", "lineas": [pack]}).status_code == 201
    assert c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"forma_pago": "Efectivo", "lineas": [pack]}).status_code == 400


def test_imagen_de_la_tarjeta_regalo_tiene_fondo_transparente(cliente_api):
    import io

    from PIL import Image
    _, n, c = cliente_api
    _datos(n)
    _encender(c)
    r = c.post("/api/v1/tickets/cobrar", headers=ADMIN, json={"forma_pago": "Tarjeta", "lineas": [
        {"concepto": "Tarjeta regalo", "tipo": "tarjeta_regalo", "precio": 50, "tarjeta": {"para": "Ana", "de": "Eva"}}]}).json()
    t = r["tarjetas"][0]
    img = c.get(f"/api/v1/marketing/tarjetas/{t['id']}/imagen", headers=ADMIN)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    im = Image.open(io.BytesIO(img.content))
    assert im.mode == "RGBA" and im.size == (1004, 650) and im.getpixel((2, 2))[3] == 0 and im.getpixel((500, 600))[3] == 255
    assert c.get("/api/v1/marketing/tarjetas/9999/imagen", headers=ADMIN).status_code == 404
