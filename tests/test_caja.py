from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.nucleo.modelos import MovimientoCaja, Venta
from tests.test_equipo import ADMIN
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401

ZONA = ZoneInfo("Europe/Madrid")
HOY = datetime.now(ZONA).date()
D = HOY.isoformat()


def _venta(i, total, pago, cliente=None, empleado=16792):
    return {"id": i, "num_ticket": 2610000 + i, "serie_ticket": None, "fecha": f"{D}T10:{i:02d}:00+01:00",
            "total": total, "base_imponible": round(total / 1.21, 2), "importe_impuestos": round(total - total / 1.21, 2),
            "forma_pago": {"value": 1, "text": pago}, "is_pagada": True,
            "assigned_to": {"id": empleado, "text": "MARGA"},
            "cliente": {"id": cliente, "text": "Ana Ruiz"} if cliente else None,
            "lineas_venta": [{"id": i * 10, "servicio": {"id": 1, "nombre": "Láser piernas", "precio": "60.00",
                                                          "categoria": {"nombre": "Láser"}},
                              "assigned_to": {"id": empleado, "text": "MARGA"}, "impuesto": {"text": "21"}}]}


MOVIMIENTOS = [
    {"id": 1, "fecha": f"{D}T09:51:00+01:00", "importe": 154.49, "descripcion": "Initial balance",
     "forma_pago": None, "created_by": {"id": 99, "text": "MOSTRADOR"}},
    {"id": 2, "fecha": f"{D}T10:01:00+01:00", "importe": 20.0, "descripcion": "[2610001] Venta", "venta": 1,
     "forma_pago": {"value": 1, "text": "Efectivo"}, "created_by": {"id": 16792, "text": "MARGA"}},
    {"id": 3, "fecha": f"{D}T10:02:00+01:00", "importe": 60.0, "descripcion": "[2610002] Venta", "venta": 2,
     "forma_pago": {"value": 2, "text": "Tarjeta"}, "created_by": {"id": 16792, "text": "MARGA"}},
    {"id": 4, "fecha": f"{D}T11:00:00+01:00", "importe": 110.0, "venta": 1,
     "descripcion": "Entrega de 110.00€ para deuda de Lola Ruiz.",
     "forma_pago": {"value": 1, "text": "Efectivo"}, "created_by": {"id": 16792, "text": "MARGA"}},
    {"id": 6, "fecha": f"{D}T11:05:00+01:00", "importe": 0.0, "venta": 2,
     "descripcion": "Eliminada deuda de Ana Ruiz. El importe restante era de 0.40€",
     "forma_pago": {"value": 1, "text": "Efectivo"}, "created_by": {"id": 16792, "text": "MARGA"}},
    {"id": 5, "fecha": f"{D}T12:00:00+01:00", "importe": -10.0, "descripcion": "Revistas", "extraccion": 3,
     "forma_pago": {"value": 1, "text": "Efectivo"}, "created_by": {"id": 16792, "text": "MARGA"}},
]


class FakeKoiboxCaja(FakeKoibox):
    def __init__(self):
        super().__init__()
        self.ventas = [_venta(1, 20.0, "Efectivo"), _venta(2, 60.0, "Tarjeta")]

    def handler(self, req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/ventas/":
            assert "fecha__gte" in req.url.params, "nunca se piden todas las ventas"
            return self.pagina(self.ventas)
        if req.url.path == "/api/movimientos-caja/":
            assert "fecha__gte" in req.url.params
            return self.pagina(MOVIMIENTOS)
        return super().handler(req)


def _copiar(n, fk):
    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(fk.handler))
    return n.sync.ventas_y_caja(HOY, HOY)


def test_copia_ventas_y_caja_y_resumen_del_dia(cliente_api):
    _, n, c = cliente_api
    fk = FakeKoiboxCaja()
    assert _copiar(n, fk) == 8
    # Repetir no duplica, y un cambio en Koibox se actualiza
    fk.ventas[1]["total"] = 65.0
    _copiar(n, fk)
    with n.sesiones() as s:
        ventas = s.query(Venta).order_by(Venta.ticket).all()
        assert [v.ticket for v in ventas] == ["2610001", "2610002"] and float(ventas[1].total) == 65.0
        assert ventas[0].origen == "koibox_api" and ventas[0].cobrada_por.nombre == "Marga"
        assert s.query(MovimientoCaja).count() == 6
        tipos = {m.koibox_id: m.tipo for m in s.query(MovimientoCaja)}
        assert tipos == {1: "apertura", 2: "venta", 3: "venta", 4: "deuda", 5: "extraccion", 6: "otro"}
    dias = c.get("/api/v1/caja/dias", headers=ADMIN).json()["dias"]
    assert dias[0]["fecha"] == D and dias[0]["caja"] == 85.0 and dias[0]["extracciones"] == 10.0  # Caja = suma de tickets
    # Efectivo en caja = apertura + ventas en efectivo + abonos en efectivo + ingresos − extracciones
    assert dias[0]["efectivo_en_caja"] == round(154.49 + 20 + 110 - 10, 2)
    r = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()
    assert r["caja_del_dia"] == 85.0 and r["ventas_por_forma"]["Efectivo"] == 20.0 and r["ventas_por_forma"]["Tarjeta"] == 60.0
    assert r["abonos_por_forma"]["Efectivo"] == 110.0 and len(r["movimientos"]) == 6
    assert r["empleados"][0]["empleado"] == "Marga" and r["empleados"][0]["conceptos"] == 2 and r["empleados_estimado"]
    assert r["arqueo"]["efectivo_teorico"] == dias[0]["efectivo_en_caja"] and r["arqueo"]["tarjeta_teorica"] == 60.0


def test_ingresos_extracciones_y_cierre_de_olivia_no_tocan_koibox(cliente_api):
    _, n, c = cliente_api
    fk = FakeKoiboxCaja()
    _copiar(n, fk)
    antes = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()
    m = c.post("/api/v1/caja/movimientos", json={"tipo": "ingreso", "importe": 20, "descripcion": "Cambio"}, headers=ADMIN)
    assert m.status_code == 201 and m.json()["de_olivia"]
    despues = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()
    # Con los tickets propios encendidos OlivIA lleva la caja: su ingreso suma al efectivo. Apagados, es solo un apunte
    from app.nucleo.modelos import AjustesTickets
    with n.sesiones() as s:
        ajustes = s.get(AjustesTickets, 1)
        encendidos = bool(ajustes and ajustes.activo)
    assert despues["olivia"]["ingresos"] == 20.0
    assert despues["efectivo_en_caja"] == round(antes["efectivo_en_caja"] + (20 if encendidos else 0), 2)
    with n.sesiones() as s:
        ajustes = s.get(AjustesTickets, 1) or AjustesTickets(id=1)
        ajustes.activo = False
        s.add(ajustes)
        s.commit()
    assert c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["efectivo_en_caja"] == antes["efectivo_en_caja"]
    with n.sesiones() as s:
        ajustes = s.get(AjustesTickets, 1)
        ajustes.activo = encendidos
        s.commit()
    with n.sesiones() as s:
        de_koibox = s.query(MovimientoCaja).filter_by(koibox_id=2).one().id
    assert c.delete(f"/api/v1/caja/movimientos/{de_koibox}", headers=ADMIN).status_code == 409
    assert c.delete(f"/api/v1/caja/movimientos/{m.json()['id']}", headers=ADMIN).status_code == 204
    teorico = antes["arqueo"]["efectivo_teorico"]
    r = c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 60, "siguiente_jornada": 150,
                                                 "recuento": {"50": 2, "0.5": 1}, "retirada": teorico - 100.5 - 0.5,
                                                 "observaciones": "falta medio euro"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["descuadre"] == -0.5
    assert r.json()["efectivo_real"] == round(teorico - 0.5, 2) and r.json()["retirada"] == round(teorico - 101, 2)
    assert c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 0, "siguiente_jornada": 0,
                                                   "recuento": {"3": 1}}, headers=ADMIN).status_code == 422
    assert c.get("/api/v1/caja/dias", headers=ADMIN).json()["dias"][0]["descuadre"] == -0.5
    assert all(r.method == "GET" for r in fk.peticiones)


def test_buscar_ventas_y_movimientos(cliente_api):
    _, n, c = cliente_api
    _copiar(n, FakeKoiboxCaja())
    todas = c.get("/api/v1/caja/ventas", headers=ADMIN).json()
    assert todas["total"] == 2 and todas["importe"] == 80.0 and todas["ventas"][0]["importes_estimados"]
    assert c.get("/api/v1/caja/ventas", params={"importe_min": 50}, headers=ADMIN).json()["total"] == 1
    assert c.get("/api/v1/caja/ventas", params={"forma_pago": "Efectivo"}, headers=ADMIN).json()["total"] == 1
    assert c.get("/api/v1/caja/ventas", params={"ticket": "2610002"}, headers=ADMIN).json()["total"] == 1
    assert c.get("/api/v1/caja/ventas", params={"categoria": "Láser"}, headers=ADMIN).json()["total"] == 2
    assert c.get("/api/v1/caja/ventas", params={"nombre": "zzz"}, headers=ADMIN).json()["total"] == 0
    vid = todas["ventas"][0]["id"]
    v = c.get(f"/api/v1/caja/ventas/{vid}", headers=ADMIN).json()
    assert v["lineas"][0]["concepto"] == "Láser piernas" and v["pagos"]
    movs = c.get("/api/v1/caja/movimientos", params={"desde": D, "tipo": ["venta"]}, headers=ADMIN).json()
    assert movs["total"] == 2
    assert c.get("/api/v1/caja/movimientos", params={"desde": D, "forma_pago": ["Tarjeta"]}, headers=ADMIN).json()["total"] == 1
    assert "Láser" in c.get("/api/v1/caja/opciones", headers=ADMIN).json()["categorias"]
    exp = c.get("/api/v1/caja/ventas/exportar", headers=ADMIN)
    assert exp.status_code == 200 and "2610001" in exp.text
    assert c.get("/api/v1/caja/dias").status_code == 401


def test_sin_apertura_de_koibox_la_caja_inicial_sale_del_cierre_anterior_o_a_mano(cliente_api):
    _, n, c = cliente_api
    _copiar(n, FakeKoiboxCaja())
    with n.sesiones() as s:  # la API de Koibox no da la apertura: se quita la del ejemplo
        s.query(MovimientoCaja).filter_by(tipo="apertura").delete()
        s.commit()
    sin = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]
    assert sin["caja_inicial"] == 0 and sin["caja_inicial_origen"] == "sin dato"
    ayer = (HOY - timedelta(days=1)).isoformat()
    assert c.put(f"/api/v1/caja/cierre/{ayer}", json={"tarjeta_real": 0,
                                                       "siguiente_jornada": 168.79}, headers=ADMIN).status_code == 200
    a = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]
    assert a["caja_inicial"] == 168.79 and a["caja_inicial_origen"] == "cierre anterior"
    assert round(a["efectivo_teorico"] - sin["efectivo_teorico"], 2) == 168.79
    dia = next(x for x in c.get("/api/v1/caja/dias", headers=ADMIN).json()["dias"] if x["fecha"] == D)
    assert dia["apertura"] == 168.79 and dia["apertura_origen"] == "cierre anterior"
    r = c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 0, "siguiente_jornada": 0,
                                                 "caja_inicial": 100}, headers=ADMIN).json()
    assert r["caja_inicial"] == 100 and round(r["efectivo_teorico"] - sin["efectivo_teorico"], 2) == 100
    a = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]
    assert a["caja_inicial"] == 100 and a["caja_inicial_origen"] == "a mano"


def test_caja2_cambio_sobres_y_arqueo(cliente_api):
    _, n, c = cliente_api
    _copiar(n, FakeKoiboxCaja())
    teorico = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]["efectivo_teorico"]
    # el cambio que sobra de la caja 1 pasa a la caja 2
    t = c.post("/api/v1/caja2/traspasos", json={"sentido": "a_caja2", "recuento": {"0.5": 10, "1": 5}}, headers=ADMIN)
    assert t.status_code == 201 and t.json()["importe"] == 10.0
    assert c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]["traspaso_caja2"] == 10.0
    # cierre: la retirada crea un sobre y lo traspasado cuenta como efectivo real
    r = c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 60, "siguiente_jornada": 100, "recuento": {"50": 2},
                                                 "retirada": teorico - 110}, headers=ADMIN)
    assert r.json()["descuadre"] == 0.0
    caja2 = c.get("/api/v1/caja2", headers=ADMIN).json()
    assert caja2["cambio"] == 10.0 and caja2["en_sobres"] == round(teorico - 110, 2) and len(caja2["sobres_pendientes"]) == 1
    assert caja2["composicion"] == {"0.5": 10, "1": 5}
    # pasar de la caja 2 a la caja 1 más de lo que hay: 409; lo que hay: recalcula el cierre
    assert c.post("/api/v1/caja2/traspasos", json={"sentido": "a_caja1", "recuento": {"0.5": 11}}, headers=ADMIN).status_code == 409
    sale = c.post("/api/v1/caja2/traspasos", json={"sentido": "a_caja1", "recuento": {"0.5": 4}}, headers=ADMIN)
    assert sale.status_code == 201
    assert c.get("/api/v1/caja/dias", headers=ADMIN).json()["dias"][0]["descuadre"] == -2.0
    assert c.delete(f"/api/v1/caja2/traspasos/{sale.json()['id']}", headers=ADMIN).status_code == 204
    assert c.delete(f"/api/v1/caja2/traspasos/{t.json()['id']}", headers=ADMIN).status_code == 204
    # sobre: llevar al banco y volver a cambiar la retirada
    sid = caja2["sobres_pendientes"][0]["id"]
    assert c.put(f"/api/v1/caja2/sobres/{sid}/banco", json={}, headers=ADMIN).json()["llevado_banco"]
    assert c.get("/api/v1/caja2", headers=ADMIN).json()["en_sobres"] == 0
    cambio = {"tarjeta_real": 60, "siguiente_jornada": 100, "recuento": {"50": 2}, "retirada": 0}
    assert c.put(f"/api/v1/caja/cierre/{D}", json=cambio, headers=ADMIN).status_code == 409
    assert c.delete(f"/api/v1/caja2/sobres/{sid}/banco", headers=ADMIN).json()["llevado_banco"] is None
    assert c.put(f"/api/v1/caja/cierre/{D}", json=cambio, headers=ADMIN).status_code == 200
    assert c.get("/api/v1/caja2", headers=ADMIN).json()["sobres_pendientes"] == []


def test_caja2_extracciones_y_adelantos(cliente_api):
    _, n, c = cliente_api
    _copiar(n, FakeKoiboxCaja())
    teorico = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]["efectivo_teorico"]
    with n.sesiones() as s:
        from app.nucleo.modelos import Profesional
        pid = Profesional(nombre="Lucía")
        s.add(pid)
        s.commit()
        pid = pid.id
    c.post("/api/v1/caja2/traspasos", json={"sentido": "a_caja2", "recuento": {"20": 1, "0.5": 10}}, headers=ADMIN)
    c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 60, "siguiente_jornada": 100, "recuento": {"50": 2},
                                             "retirada": teorico - 110}, headers=ADMIN)
    caja2 = c.get("/api/v1/caja2", headers=ADMIN).json()
    sobre = caja2["sobres_pendientes"][0]
    assert caja2["trabajadoras"][0]["nombre"] == "Lucía"
    # los pagos salen siempre de un sobre (nunca del efectivo de caja 2); el adelanto exige trabajadora y no pasa de lo que queda
    assert c.post("/api/v1/caja2/extracciones", json={"motivo": "pago", "importe": 5}, headers=ADMIN).status_code == 422
    assert c.post("/api/v1/caja2/extracciones", json={"motivo": "adelanto", "importe": 5, "sobre_id": sobre["id"]},
                  headers=ADMIN).status_code == 422
    assert c.post("/api/v1/caja2/extracciones", json={"motivo": "pago", "importe": sobre["pendiente"] + 1, "sobre_id": sobre["id"]},
                  headers=ADMIN).status_code == 409
    ad = c.post("/api/v1/caja2/extracciones", json={"motivo": "adelanto", "importe": 50, "sobre_id": sobre["id"],
                                                     "profesional_id": pid, "mes_descuento": "2026-12"}, headers=ADMIN)
    assert ad.status_code == 201 and ad.json()["profesional"] == "Lucía"
    pago = c.post("/api/v1/caja2/extracciones", json={"motivo": "pago", "importe": 5, "sobre_id": sobre["id"],
                                                       "descripcion": "Limpieza"}, headers=ADMIN)
    assert pago.status_code == 201
    despues = c.get("/api/v1/caja2", headers=ADMIN).json()
    assert despues["sobres_pendientes"][0]["pendiente"] == round(sobre["pendiente"] - 55, 2) and despues["cambio"] == 25.0
    assert despues["composicion"] == {"20": 1, "0.5": 10}
    # con dinero sacado de un sobre ya no se puede cambiar su retirada
    assert c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 60, "siguiente_jornada": 100, "recuento": {"50": 2},
                                                   "retirada": 0}, headers=ADMIN).status_code == 409
    # adelantos por descontar en la nómina
    lista = c.get("/api/v1/caja2/adelantos", params={"pendientes": True}, headers=ADMIN).json()["meses"]
    assert lista[0]["mes"] == "2026-12" and lista[0]["por_descontar"] == 50.0
    assert c.put(f"/api/v1/caja2/adelantos/{ad.json()['id']}/descontado", json={}, headers=ADMIN).json()["descontado"]
    assert c.get("/api/v1/caja2/adelantos", params={"pendientes": True}, headers=ADMIN).json()["meses"] == []
    assert c.delete(f"/api/v1/caja2/extracciones/{ad.json()['id']}", headers=ADMIN).status_code == 409
    assert c.delete(f"/api/v1/caja2/extracciones/{pago.json()['id']}", headers=ADMIN).status_code == 204


def test_caja2_a_banco_marca_varios_dias(cliente_api):
    _, n, c = cliente_api
    _copiar(n, FakeKoiboxCaja())
    teorico = c.get(f"/api/v1/caja/dia/{D}", headers=ADMIN).json()["arqueo"]["efectivo_teorico"]
    c.put(f"/api/v1/caja/cierre/{D}", json={"tarjeta_real": 60, "siguiente_jornada": 100, "recuento": {"50": 2},
                                             "retirada": teorico - 100}, headers=ADMIN)
    sid = c.get("/api/v1/caja2", headers=ADMIN).json()["sobres_pendientes"][0]["id"]
    assert c.post("/api/v1/caja2/banco", json={"sobre_ids": [sid + 99]}, headers=ADMIN).status_code == 404
    r = c.post("/api/v1/caja2/banco", json={"sobre_ids": [sid]}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["sobres"] == 1 and r.json()["importe"] == round(teorico - 100, 2)
    assert c.get("/api/v1/caja2", headers=ADMIN).json()["sobres_pendientes"] == []
    assert c.post("/api/v1/caja2/banco", json={"sobre_ids": [sid]}, headers=ADMIN).status_code == 409
