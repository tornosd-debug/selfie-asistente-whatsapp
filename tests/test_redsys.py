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
    assert pag.status_code == 200 and "Devoluciones" in pag.text and "24 horas" in pag.text and "15,50" in pag.text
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
    assert "Faltas y anulaciones" in r.text and "pagar por adelantado" in r.text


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
