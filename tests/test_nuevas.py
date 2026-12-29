from datetime import date, time
from decimal import Decimal

from app.nucleo.modelos import Categoria, Cita, Clienta, EstadoCita, Producto, Profesional, Servicio, Venta
from tests.test_equipo import ADMIN
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401

DIA = "2026-12-21"


def _base(n):
    with n.sesiones() as s:
        s.add_all([EstadoCita(nombre="Pendiente"), EstadoCita(nombre="Realizada"), EstadoCita(nombre="Anulada por centro")])
        maite = Profesional(nombre="Maite")
        eva = Clienta(nombre="Eva")
        laser = Servicio(nombre="Láser axilas", precio=Decimal("30"), duracion_min=15, categoria=Categoria(nombre="Laser Mujer"))
        champu = Producto(nombre="Champú", precio=Decimal("12.10"), iva=Decimal("21"))
        s.add_all([maite, eva, laser, champu])
        s.flush()
        # Cita de Koibox a las 10:00-10:30
        s.add(Cita(koibox_id=1, fecha=date(2026, 12, 21), hora_inicio=time(10), hora_fin=time(10, 30), profesional_id=maite.id))
        s.commit()
        return maite.id, eva.id, laser.id, champu.id


def test_nueva_cita_solo_en_olivia_y_avisa_si_choca(cliente_api):
    k, n, c = cliente_api
    maite, eva, laser, _ = _base(n)
    datos = {"clienta_id": eva, "profesional_id": maite, "servicio_ids": [laser], "fecha": DIA, "hora_inicio": "10:15"}
    r = c.post("/api/v1/citas-olivia", json=datos, headers=ADMIN)
    assert r.status_code == 409 and r.json()["detail"]["choques"][0]["koibox_id"] == 1
    r = c.post("/api/v1/citas-olivia", json={**datos, "hora_inicio": "10:30"}, headers=ADMIN)
    assert r.status_code == 201, r.text
    cita = r.json()["cita"]
    assert cita["origen"] == "olivia" and cita["koibox_id"] is None and cita["hora_fin"] == "10:45"
    assert cita["precio"] == 30.0 and cita["estado"] == "Pendiente"
    assert c.post("/api/v1/citas-olivia", json={**datos, "hora_inicio": "10:15", "forzar": True}, headers=ADMIN).status_code == 201
    bloqueo = c.post("/api/v1/citas-olivia", json={"profesional_id": maite, "fecha": DIA, "hora_inicio": "14:00",
                                                    "hora_fin": "15:00", "bloqueo": True}, headers=ADMIN).json()["cita"]
    assert bloqueo["titulo"] == "Bloqueo" and bloqueo["clienta_id"] is None
    # Se mueve y se borra; las de Koibox no
    assert c.patch(f"/api/v1/citas-olivia/{cita['id']}", json={"hora_inicio": "11:00"}, headers=ADMIN).json()["cita"]["hora_fin"] == "11:15"
    with n.sesiones() as s:
        de_koibox = s.query(Cita).filter_by(koibox_id=1).one().id
    assert c.patch(f"/api/v1/citas-olivia/{de_koibox}", json={"hora_inicio": "12:00"}, headers=ADMIN).status_code == 409
    assert c.delete(f"/api/v1/citas-olivia/{de_koibox}", headers=ADMIN).status_code == 409
    assert c.delete(f"/api/v1/citas-olivia/{cita['id']}", headers=ADMIN).status_code == 204
    assert len(c.get("/api/v1/estados-cita", headers=ADMIN).json()) == 3


def test_nueva_venta_es_registro_interno(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, champu = _base(n)
    r = c.post("/api/v1/ventas-olivia", headers=ADMIN, json={
        "clienta_id": eva, "vendedora_id": maite, "forma_pago": "Tarjeta", "descuento": 10, "tipo_descuento": "porcentaje",
        "lineas": [{"servicio_id": laser, "precio": 30, "profesional_id": maite},
                   {"producto_id": champu, "precio": 12.10, "cantidad": 2}]})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["ticket"].startswith("OLIVIA-") and v["no_es_ticket"] and v["total"] == 48.78
    assert abs(v["base"] + v["impuestos"] - v["total"]) < 0.001
    with n.sesiones() as s:
        venta = s.get(Venta, v["id"])
        assert venta.origen == "olivia" and len(venta.lineas) == 2 and venta.lineas[1].concepto == "Champú"
    # No suma en Cifras ni en los ingresos de la clienta (ya se cobra en Koibox)
    assert c.get(f"/api/v1/clientas/{eva}/resumen", headers=ADMIN).json()["ventas"] == 0
    ventas = c.get(f"/api/v1/clientas/{eva}/ventas", headers=ADMIN).json()["ventas"]
    assert ventas[0]["de_olivia"] is True
    assert c.post("/api/v1/ventas-olivia", headers=ADMIN, json={"lineas": []}).status_code == 422
    assert c.post("/api/v1/ventas-olivia", headers=ADMIN, json={
        "descuento": 50, "tipo_descuento": "importe", "lineas": [{"concepto": "Varios", "precio": 10}]}).status_code == 400
    assert c.delete(f"/api/v1/ventas-olivia/{v['id']}", headers=ADMIN).status_code == 204


def test_en_la_espera_la_profesional_queda_libre(cliente_api):
    """Color 15 + espera 45 + lavado 20: otra clienta entra en la espera, pero no en los tramos de trabajo."""
    from app.nucleo.modelos import FaseServicio
    _, n, c = cliente_api
    maite, eva, laser, _ = _base(n)
    with n.sesiones() as s:
        color = Servicio(nombre="Color raíz", precio=Decimal("55"), duracion_min=80, fases=[
            FaseServicio(orden=0, tipo="trabajo", nombre="Aplicar", duracion_min=15),
            FaseServicio(orden=1, tipo="espera", nombre="Espera", duracion_min=45),
            FaseServicio(orden=2, tipo="trabajo", nombre="Lavado", duracion_min=20)])
        s.add(color)
        s.commit()
        color_id = color.id
    base = {"clienta_id": eva, "profesional_id": maite, "fecha": DIA}
    r = c.post("/api/v1/citas-olivia", headers=ADMIN, json={**base, "servicio_ids": [color_id], "hora_inicio": "11:00"})
    assert r.status_code == 201, r.text
    assert r.json()["cita"]["hora_fin"] == "12:20" and r.json()["cita"]["esperas"] == [["11:15", "12:00"]]
    # Láser de 15 min dentro de la espera: cabe
    ok = c.post("/api/v1/citas-olivia", headers=ADMIN, json={**base, "servicio_ids": [laser], "hora_inicio": "11:20"})
    assert ok.status_code == 201, ok.text
    # Pisando la aplicación o el lavado: avisa
    for hora in ("11:05", "12:10"):
        assert c.post("/api/v1/citas-olivia", headers=ADMIN, json={**base, "servicio_ids": [laser], "hora_inicio": hora}).status_code == 409
    # Otro color que empieza en medio de la espera del primero solo cuela si su propio trabajo no pisa el del primero
    assert c.post("/api/v1/citas-olivia", headers=ADMIN, json={**base, "servicio_ids": [color_id], "hora_inicio": "11:30"}).status_code == 409
    # La vista previa de choques también lo sabe
    previa = c.get(f"/api/v1/citas-olivia/choques?fecha={DIA}&hora_inicio=11:30&hora_fin=11:45&profesional_id={maite}"
                   f"&servicio_ids={laser}", headers=ADMIN).json()
    assert [x["hora_inicio"] for x in previa] == ["11:20"]
    # Mover la cita deja las esperas al día
    mov = c.patch(f"/api/v1/citas-olivia/{r.json()['cita']['id']}", headers=ADMIN, json={"hora_inicio": "15:00", "forzar": True})
    assert mov.json()["cita"]["esperas"] == [["15:15", "16:00"]]


def test_nueva_cita_rechaza_empleada_sin_la_habilidad(entorno):
    import pytest
    from fastapi import HTTPException
    from app.nucleo.modelos import Profesional, Servicio
    from app.nucleo.nuevas import comprobar_habilidad
    _, n = entorno
    with n.sesiones() as s:
        a, b = Profesional(nombre="Ana"), Profesional(nombre="Bea")
        sv = Servicio(nombre="Láser")
        sv.profesionales = [a]
        s.add_all([a, b, sv]); s.flush()
        comprobar_habilidad(s, a.id, [sv])
        comprobar_habilidad(s, None, [sv])
        with pytest.raises(HTTPException) as e:
            comprobar_habilidad(s, b.id, [sv])
        assert e.value.status_code == 400 and "Bea" in e.value.detail
        sv.profesionales = []
        comprobar_habilidad(s, b.id, [sv])  # sin lista = cualquiera


def test_bloqueo_de_comida_repetido_en_serie(cliente_api):
    _, n, c = cliente_api
    maite, *_ = _base(n)
    base = {"profesional_id": maite, "fecha": DIA, "hora_inicio": "14:00", "hora_fin": "15:00", "bloqueo": True,
            "titulo": "Comida"}
    r = c.post("/api/v1/citas-olivia", json={**base, "repetir": "semana", "hasta": "2027-01-11"}, headers=ADMIN)
    assert r.status_code == 201, r.text
    assert r.json()["repeticiones"] == 4  # 21 dic, 28 dic, 4 ene, 11 ene
    primera = r.json()["cita"]
    assert primera["bloqueo"] is True and primera["titulo"] == "Comida" and primera["serie"]
    with n.sesiones() as s:
        fechas = sorted(x.fecha.isoformat() for x in s.query(Cita).filter_by(bloqueo=True))
    assert fechas == ["2026-12-21", "2026-12-28", "2027-01-04", "2027-01-11"]
    # No cuenta como cita ni como hora ocupada; resta del turno
    sem = c.get(f"/api/v1/horarios/semana?fecha={DIA}", headers=ADMIN).json()
    dia = next(f for f in sem["profesionales"] if f["profesional_id"] == maite)["dias"][0]
    assert dia["citas"] == 1 and dia["bloqueos"][0]["cita_id"] == primera["id"]
    # «Cada mes» salta los meses sin ese día; un «Hasta» anterior se rechaza
    assert c.post("/api/v1/citas-olivia", json={**base, "fecha": "2027-01-31", "repetir": "mes", "hasta": "2027-04-30"},
                  headers=ADMIN).json()["repeticiones"] == 2  # 31 ene y 31 mar
    assert c.post("/api/v1/citas-olivia", json={**base, "repetir": "dia", "hasta": "2026-12-01"}, headers=ADMIN).status_code == 400
    # Borrar la serie desde la segunda: la primera se queda
    with n.sesiones() as s:
        segunda = s.query(Cita).filter_by(bloqueo=True, fecha=date(2026, 12, 28)).one().id
    assert c.delete(f"/api/v1/citas-olivia/{segunda}?serie=true", headers=ADMIN).status_code == 204
    with n.sesiones() as s:
        assert [x.fecha.isoformat() for x in s.query(Cita).filter_by(bloqueo=True, serie=primera["serie"])] == ["2026-12-21"]


def test_gastar_sesion_de_bono_en_la_venta_y_deshacer(cliente_api):
    from app.nucleo.modelos import BonoVendido, BonoVendidoServicio
    k, n, c = cliente_api
    maite, eva, laser, champu = _base(n)
    with n.sesiones() as s:
        b = BonoVendido(clienta_id=eva, nombre="Bono 2 láser")
        b.servicios.append(BonoVendidoServicio(servicio_id=laser, nombre="Láser axilas", consumidas=0, restantes=2))
        s.add(b)
        s.commit()
        bid, xid = b.id, b.servicios[0].id
    linea = {"servicio_id": laser, "concepto": "Láser axilas", "precio": 30, "cantidad": 1, "profesional_id": maite, "bono_servicio_id": xid}
    # Sin cliente no vale
    assert c.post("/api/v1/ventas-olivia", headers=ADMIN, json={"lineas": [linea]}).status_code == 409
    r = c.post("/api/v1/ventas-olivia", headers=ADMIN, json={"clienta_id": eva, "lineas": [linea]})
    assert r.status_code == 201, r.text
    assert r.json()["total"] == 0 and r.json()["ticket"].startswith("BONO-")
    # Pedir 3 sesiones cuando solo queda 1 falla
    assert c.post("/api/v1/ventas-olivia", headers=ADMIN, json={"clienta_id": eva, "lineas": [{**linea, "cantidad": 2}]}).status_code == 409
    ses = c.get(f"/api/v1/bonos/{bid}/sesiones", headers=ADMIN).json()
    assert ses["servicios"][0]["iniciales"] == 2 and ses["servicios"][0]["restantes"] == 1
    assert len(ses["sesiones"]) == 1 and ses["sesiones"][0]["profesional"] == "Maite"
    sid = ses["sesiones"][0]["id"]
    out = c.post(f"/api/v1/bonos-olivia/sesiones/{sid}/deshacer", headers=ADMIN).json()
    assert out["servicios"][0]["restantes"] == 2 and out["sesiones"][0]["deshecha"] is True
    assert c.post(f"/api/v1/bonos-olivia/sesiones/{sid}/deshacer", headers=ADMIN).status_code == 409
    with n.sesiones() as s:
        assert s.query(Venta).filter(Venta.origen == "olivia-bono").count() == 0  # la venta de 0 € se borró con la sesión
    # Mezclada con un producto de pago: la línea del bono sale a 0 y el resto cobra
    r = c.post("/api/v1/ventas-olivia", headers=ADMIN, json={"clienta_id": eva, "lineas": [
        linea, {"producto_id": champu, "concepto": "Champú", "precio": 12.10, "cantidad": 1}]})
    assert r.status_code == 201 and r.json()["total"] == 12.1 and r.json()["ticket"].startswith("OLIVIA-")


def test_descuento_de_bienvenida_se_aplica_una_sola_vez(cliente_api):
    _, n, c = cliente_api
    maite, eva, laser, champu = _base(n)
    with n.sesiones() as s:
        s.get(Clienta, eva).bienvenida_pct = 10
        s.commit()
    assert c.get(f"/api/v1/clientas/{eva}/bienvenida", headers=ADMIN).json() == {"pct": 10}
    venta = {"clienta_id": eva, "vendedora_id": maite, "forma_pago": "Tarjeta",
             "lineas": [{"servicio_id": laser, "precio": 30}, {"producto_id": champu, "precio": 12.10}]}
    v = c.post("/api/v1/ventas-olivia", headers=ADMIN, json=venta).json()
    assert v["total"] == 27 + 12.10  # solo el servicio lleva el 10 %, aunque el equipo no lo ponga
    assert c.get(f"/api/v1/clientas/{eva}/bienvenida", headers=ADMIN).json() == {"pct": 0}
    assert c.post("/api/v1/ventas-olivia", headers=ADMIN, json=venta).json()["total"] == 30 + 12.10  # ya gastado
