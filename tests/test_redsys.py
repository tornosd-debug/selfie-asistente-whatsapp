"""TPV virtual Redsys: firma, creación de enlaces y notificación del banco."""

import base64
import json

import pytest

from app.nucleo import redsys
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures

CLAVE = base64.b64encode(bytes(range(24))).decode()
H = {"Authorization": "Bearer t0k3n"}


@pytest.fixture
def tpv(monkeypatch, cliente_api):
    monkeypatch.setenv("REDSYS_FUC", "999008881")
    monkeypatch.setenv("REDSYS_CLAVE", CLAVE)
    return cliente_api


def aviso(pedido, importe, respuesta="0000", clave=CLAVE):
    b64 = base64.urlsafe_b64encode(json.dumps({"Ds_Order": pedido, "Ds_Amount": str(importe), "Ds_Response": respuesta,
                                               "Ds_AuthorisationCode": "123456"}).encode()).decode()
    firma = redsys.firmar(clave, pedido, base64.b64encode(base64.urlsafe_b64decode(b64)).decode() if False else b64)
    return {"Ds_SignatureVersion": "HMAC_SHA256_V1", "Ds_MerchantParameters": b64,
            "Ds_Signature": firma.replace("+", "-").replace("/", "_")}


def test_firma_estable_y_dependiente_del_pedido():
    a = redsys.firmar(CLAVE, "000000000001", "abc")
    assert a == redsys.firmar(CLAVE, "000000000001", "abc")
    assert a != redsys.firmar(CLAVE, "000000000002", "abc")
    assert len(base64.b64decode(a)) == 32


def test_sin_claves_no_crea_enlaces(cliente_api, monkeypatch):
    monkeypatch.delenv("REDSYS_FUC", raising=False)
    monkeypatch.delenv("REDSYS_CLAVE", raising=False)
    _, _, c = cliente_api
    assert c.get("/api/v1/pagos/estado", headers=H).json()["configurado"] is False
    assert c.post("/api/v1/pagos", json={"importe": 10, "concepto": "Señal"}, headers=H).status_code == 503


def test_crear_enlace_pagina_y_notificacion(tpv):
    _, _, c = tpv
    r = c.post("/api/v1/pagos", json={"importe": 15.5, "concepto": "Señal depilación", "tipo": "senal"}, headers=H)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["estado"] == "pendiente" and p["enlace"].endswith(p["enlace"].split("/")[-1])
    token = p["enlace"].rsplit("/", 1)[1]
    pag = c.get(f"/pagar/{token}")
    assert pag.status_code == 200 and "política de cancelaciones" in pag.text and "/condiciones-pago" in pag.text and "15,50" in pag.text
    assert "sis-t.redsys.es" not in pag.text  # antes de aceptar no se envía al banco
    assert c.post(f"/pagar/{token}", data={}).status_code == 400
    ir = c.post(f"/pagar/{token}", data={"acepto": "1"})
    assert ir.status_code == 200 and "sis-t.redsys.es" in ir.text and "Ds_Signature" in ir.text
    pedido = f"{p['id']:012d}"
    # Firma falsa → rechazada y sigue pendiente
    mala = aviso(pedido, 1550, clave=base64.b64encode(bytes(range(1, 25))).decode())
    assert c.post("/api/v1/pagos/redsys/notificacion", data=mala).status_code == 400
    assert c.get("/api/v1/pagos", headers=H).json()[0]["estado"] == "pendiente"
    # Importe que no coincide → no cuenta como pagado
    assert c.post("/api/v1/pagos/redsys/notificacion", data=aviso(pedido, 100)).status_code == 200
    assert c.get("/api/v1/pagos", headers=H).json()[0]["estado"] == "denegado"
    # Aviso correcto → pagado, y un aviso posterior no lo revierte
    assert c.post("/api/v1/pagos/redsys/notificacion", data=aviso(pedido, 1550)).status_code == 200
    assert c.get("/api/v1/pagos", headers=H).json()[0]["estado"] == "pagado"
    c.post("/api/v1/pagos/redsys/notificacion", data=aviso(pedido, 1550, "0190"))
    assert c.get("/api/v1/pagos", headers=H).json()[0]["estado"] == "pagado"
    assert "ya está hecho" in c.get(f"/pagar/{token}").text
    assert "Pago recibido" in c.get(f"/pagar/{token}/resultado").text


def test_la_pagina_de_vuelta_no_marca_pagado(tpv):
    _, _, c = tpv
    p = c.post("/api/v1/pagos", json={"importe": 20, "concepto": "Bono"}, headers=H).json()
    token = p["enlace"].rsplit("/", 1)[1]
    assert "No hemos recibido" in c.get(f"/pagar/{token}/resultado").text
    assert c.get("/api/v1/pagos", headers=H).json()[0]["estado"] == "pendiente"


def test_api_pide_token(tpv):
    _, _, c = tpv
    assert c.post("/api/v1/pagos", json={"importe": 5, "concepto": "Prueba"}).status_code == 401


def test_pagina_publica_de_condiciones(cliente_api):
    _, _, c = cliente_api
    r = c.get("/condiciones-pago")
    assert r.status_code == 200 and "Bonos" in r.text and "Tarjetas regalo" in r.text
    assert "Faltas y anulaciones" in r.text and "50 % del servicio" in r.text


def test_senal_segun_duracion(cliente_api):
    from decimal import Decimal
    from app.nucleo import condiciones_pago as cp
    from app.nucleo.modelos import Servicio
    _, n, c = cliente_api
    with n.sesiones() as s:
        largo = Servicio(nombre="Corporal completo", precio=Decimal("80.00"), duracion_min=120)
        corto = Servicio(nombre="Cejas", precio=Decimal("12.00"), duracion_min=30)
        s.add_all([largo, corto])
        s.commit()
        ids = (largo.id, corto.id)
    assert cp.senal_cent(Decimal("80"), 120) == 4000 and cp.senal_cent(Decimal("12"), 30) == 0
    r = c.get("/api/v1/pagos/senal", params={"servicio_id": ids[0]}, headers=H).json()
    assert r["senal"] == 40.0 and r["regla"]["porcentaje"] == 50
    assert c.get("/api/v1/pagos/senal", params={"servicio_id": ids[1]}, headers=H).json()["senal"] == 0


def test_excepcion_manual_solo_sobre_pagos_cobrados(tpv):
    _, _, c = tpv
    p = c.post("/api/v1/pagos", json={"importe": 40, "concepto": "Señal corporal", "tipo": "senal"}, headers=H).json()
    assert c.post(f"/api/v1/pagos/{p['id']}/excepcion", json={"accion": "devolver", "motivo": "Enfermedad"}, headers=H).status_code == 409
    c.post("/api/v1/pagos/redsys/notificacion", data=aviso(f"{p['id']:012d}", 4000))
    r = c.post(f"/api/v1/pagos/{p['id']}/excepcion", json={"accion": "devolver", "motivo": "Enfermedad con justificante"}, headers=H)
    assert r.status_code == 200 and r.json()["excepcion"] == "devolver" and r.json()["excepcion_motivo"].startswith("Enfermedad")
    assert c.post(f"/api/v1/pagos/{p['id']}/excepcion", json={"accion": "otra", "motivo": "xxx"}, headers=H).status_code == 422


def test_pagar_con_tarjeta_regalo(tpv):
    """El código de 5 cifras descuenta saldo del pago: si lo cubre entero queda pagado; si no, solo la diferencia."""
    from decimal import Decimal
    from app.nucleo.modelos import TarjetaRegalo
    _, n, c = tpv
    with n.sesiones() as s:
        s.add_all([TarjetaRegalo(codigo="11111", importe=Decimal(30), saldo=Decimal(30), estado_pago="pagada", creada_por="t"),
                   TarjetaRegalo(codigo="22222", importe=Decimal(10), saldo=Decimal(10), estado_pago="pagada", creada_por="t"),
                   TarjetaRegalo(codigo="33333", importe=Decimal(50), saldo=Decimal(50), estado_pago="pagada", anulada=True, creada_por="t")])
        s.commit()
    nuevo = lambda imp: c.post("/api/v1/pagos", json={"importe": imp, "concepto": "Señal", "tipo": "senal"}, headers=H).json()["enlace"].rsplit("/", 1)[1]
    t1 = nuevo(15.5)
    assert "tarjeta regalo" in c.get(f"/pagar/{t1}").text
    assert c.post(f"/pagar/{t1}/tarjeta", data={"codigo": "99999"}).status_code == 400
    assert c.post(f"/pagar/{t1}/tarjeta", data={"codigo": "33333"}).status_code == 400  # anulada
    ok = c.post(f"/pagar/{t1}/tarjeta", data={"codigo": "11111"})
    assert ok.status_code == 200 and "Pago hecho con tu tarjeta regalo" in ok.text
    assert c.get("/api/v1/pagos", headers=H).json()[-1]["estado"] == "pagado" or any(p["estado"] == "pagado" for p in c.get("/api/v1/pagos", headers=H).json())
    t2 = nuevo(25)
    parcial = c.post(f"/pagar/{t2}/tarjeta", data={"codigo": "22222"})
    assert "Te queda por pagar 15,00" in parcial.text
    assert "15,00" in c.get(f"/pagar/{t2}").text
    with n.sesiones() as s:
        assert s.query(TarjetaRegalo).filter_by(codigo="11111").one().saldo == Decimal("14.50")
        assert s.query(TarjetaRegalo).filter_by(codigo="22222").one().saldo == 0


def test_codigo_promocional_descuenta_senal_y_precio(tpv):
    _, _, c = tpv
    r = c.post("/api/v1/promos", json={"codigo": "hola20", "tipo": "pct", "valor": 20, "max_usos": 1}, headers=H)
    assert r.status_code == 201 and r.json()["codigo"] == "HOLA20"
    assert c.post("/api/v1/promos", json={"codigo": "HOLA20", "tipo": "pct", "valor": 5}, headers=H).status_code == 409
    p = c.post("/api/v1/pagos", json={"importe": 15.5, "concepto": "Señal", "tipo": "senal"}, headers=H).json()
    token = p["enlace"].rsplit("/", 1)[1]
    assert "código promocional" in c.get(f"/pagar/{token}").text
    mal = c.post(f"/pagar/{token}/tarjeta", data={"codigo": "NOEXISTE"})
    assert mal.status_code == 400
    ok = c.post(f"/pagar/{token}/tarjeta", data={"codigo": "hola20"})
    assert ok.status_code == 200 and "12,40" in ok.text
    ver = [x for x in c.get("/api/v1/pagos", headers=H).json() if x["id"] == p["id"]][0]
    assert ver["importe"] == 12.4 and ver["promo_codigo"] == "HOLA20" and ver["promo_descuento_precio"] == 6.2
    # un segundo código sobre el mismo pago no se acepta
    assert c.post(f"/pagar/{token}/tarjeta", data={"codigo": "HOLA20"}).status_code == 400
    # el uso se cuenta al cobrarse (notificación firmada) y con max_usos=1 otro pago ya no puede usarlo
    pedido = f"{p['id']:012d}"
    assert c.post("/api/v1/pagos/redsys/notificacion", data=aviso(pedido, 1240)).status_code == 200
    assert c.get("/api/v1/promos", headers=H).json()[0]["usos"] == 1
    p2 = c.post("/api/v1/pagos", json={"importe": 10, "concepto": "Señal", "tipo": "senal"}, headers=H).json()
    t2 = p2["enlace"].rsplit("/", 1)[1]
    assert c.post(f"/pagar/{t2}/tarjeta", data={"codigo": "HOLA20"}).status_code == 400


def test_diagnostico_de_clave_no_la_revela(tpv, monkeypatch):
    _, _, c = tpv
    e = c.get("/api/v1/pagos/estado", headers=H).json()
    assert e["clave"] == {"valida": True, "bytes": 24, "es_clave_publica_de_pruebas": False} and CLAVE not in str(e)
    monkeypatch.setenv("REDSYS_CLAVE", "esto no es base64!!")
    e = c.get("/api/v1/pagos/estado", headers=H).json()
    assert e["clave"]["valida"] is False and "esto" not in str(e)


def test_error_de_pago_lleva_boton_de_whatsapp(tpv, monkeypatch):
    _, _, c = tpv
    p = c.post("/api/v1/pagos", json={"importe": 5, "concepto": "Señal", "tipo": "senal"}, headers=H).json()
    token = p["enlace"].rsplit("/", 1)[1]
    monkeypatch.setenv("REDSYS_CLAVE", "no-es-valida")
    r = c.post(f"/pagar/{token}", data={"acepto": "1"})
    assert r.status_code == 503 and "https://wa.me/34954424813?text=" in r.text and "pago" in r.text
    monkeypatch.setenv("RESERVA_WA_NUMERO", "34600111222")
    assert "wa.me/34600111222" in c.post(f"/pagar/{token}", data={"acepto": "1"}).text
