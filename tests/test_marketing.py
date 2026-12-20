"""Pestaña Marketing: embudo, reseñas, cumpleaños y tarjetas regalo."""

from datetime import date, datetime, timedelta, timezone

from app.nucleo.modelos import Cita, Clienta, Conversacion, EstadoCita, Mensaje
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

HOY = date.today()


def _datos(n):
    with n.sesiones() as s:
        hecha = EstadoCita(koibox_id=1, nombre="Realizada")
        anulada = EstadoCita(koibox_id=5, nombre="Anulada por el usuario")
        ana = Clienta(nombre="ana maría", apellido1="Ruiz", movil="600000001", fecha_alta=(HOY - timedelta(days=20)).isoformat(),
                      fecha_nacimiento=date(1990, HOY.month, HOY.day), acepta_sms=True)
        eva = Clienta(nombre="Eva", apellido1="Gil", movil="600000002", fecha_alta=(HOY - timedelta(days=10)).isoformat())
        sin_movil = Clienta(nombre="Lola", fecha_alta="2020-01-01")
        s.add_all([hecha, anulada, ana, eva, sin_movil])
        s.flush()
        s.add_all([Cita(fecha=HOY, clienta_id=ana.id, estado_id=hecha.id, titulo="Láser"),
                   Cita(fecha=HOY - timedelta(days=5), clienta_id=ana.id, estado_id=hecha.id, titulo="Láser"),
                   Cita(fecha=HOY - timedelta(days=1), clienta_id=eva.id, estado_id=anulada.id, titulo="Facial"),
                   Cita(fecha=HOY, clienta_id=sin_movil.id, estado_id=hecha.id, titulo="Uñas")])
        conv_ana = Conversacion(canal="whatsapp", contacto="34600000001", clienta_id=ana.id)
        conv_eva = Conversacion(canal="instagram", contacto="eva.gil", clienta_id=eva.id)
        conv_nadie = Conversacion(canal="whatsapp", contacto="34699999999")
        s.add_all([conv_ana, conv_eva, conv_nadie])
        s.flush()
        hace = datetime.now(timezone.utc) - timedelta(days=6)
        for conv in (conv_ana, conv_eva, conv_nadie):
            s.add(Mensaje(conversacion_id=conv.id, sentido="entrante", autor="clienta", texto="hola", creado=hace))
        s.commit()
        return ana.id, eva.id


def test_embudo(cliente_api):
    _, n, c = cliente_api
    _datos(n)
    crear(c)
    assert c.get("/api/v1/marketing/embudo", headers=entrar(c)).status_code == 403
    d = c.get("/api/v1/marketing/embudo", headers=ADMIN).json()
    assert [p["n"] for p in d["chat"]] == [3, 2, 1, 1]  # la cita de Eva está anulada
    assert d["chat_por_canal"]["instagram"] == {"empezaron": 1, "con_ficha": 1, "con_cita": 0, "vinieron": 0}
    assert [p["n"] for p in d["fidelidad"]] == [2, 1, 1, 0]
    assert d["fidelidad"][2]["pct"] == 100


def test_resenas_y_ajustes(cliente_api):
    _, n, c = cliente_api
    ana, _ = _datos(n)
    crear(c, rol="recepcion")
    yo = entrar(c)
    d = c.get("/api/v1/marketing/resenas", headers=yo).json()
    assert [x["nombre_pila"] for x in d["clientes"]] == ["Ana"]  # una vez aunque tenga dos citas; Lola sin móvil
    assert d["clientes"][0]["pedida_en"] is None and "{enlace}" in d["texto"]
    assert c.put("/api/v1/marketing/ajustes", headers=yo, json={"enlace_resenas": "https://g.page/r/x"}).status_code == 403
    assert c.put("/api/v1/marketing/ajustes", headers=ADMIN, json={"enlace_resenas": "javascript:x"}).status_code == 400
    a = c.put("/api/v1/marketing/ajustes", headers=ADMIN, json={"enlace_resenas": "https://g.page/r/x/review",
                                                               "texto_resena": "Hola {nombre} {enlace}"}).json()
    assert a["enlace_resenas"] == "https://g.page/r/x/review" and a["texto_cumple"].startswith("¡Feliz")
    assert c.post("/api/v1/marketing/resenas", headers=yo, json={"clienta_id": ana}).status_code == 201
    d = c.get("/api/v1/marketing/resenas", headers=yo).json()
    assert d["clientes"][0]["pedida_en"] and d["texto"] == "Hola {nombre} {enlace} Si no quieres más mensajes así, responde BAJA."
    assert c.get("/api/v1/marketing/resumen", headers=yo).json()["resenas_pedidas_30_dias"] == 1


def test_cumpleanos_proximos(cliente_api):
    _, n, c = cliente_api
    _datos(n)
    crear(c, rol="recepcion")
    d = c.get("/api/v1/marketing/cumpleanos/proximos?dias=3", headers=entrar(c)).json()
    assert [(x["nombre_pila"], x["en_dias"]) for x in d["clientes"]] == [("Ana", 0)]
    assert d["clientes"][0]["anios"] == HOY.year - 1990 and "{nombre}" in d["texto"]


def test_tarjetas_regalo(cliente_api):
    _, _, c = cliente_api
    crear(c, rol="recepcion")
    yo = entrar(c)
    t = c.post("/api/v1/marketing/tarjetas", headers=yo, json={"importe": "50", "de": "Juan", "para": "Marta",
                                                                "movil_para": "600111222"}).json()
    assert t["codigo"].startswith("SB-") and t["saldo"] == 50 and t["estado"] == "activa"
    assert t["caduca"] == (HOY + timedelta(days=365)).isoformat()
    assert c.post(f"/api/v1/marketing/tarjetas/{t['id']}/canjear", headers=yo, json={"importe": "60"}).status_code == 409
    t = c.post(f"/api/v1/marketing/tarjetas/{t['id']}/canjear", headers=yo, json={"importe": "20", "nota": "Facial"}).json()
    assert t["saldo"] == 30 and [m["tipo"] for m in t["movimientos"]] == ["alta", "canje"]
    lista = c.get("/api/v1/marketing/tarjetas?buscar=marta", headers=yo).json()
    assert [x["codigo"] for x in lista["tarjetas"]] == [t["codigo"]] and lista["vendidas_koibox"] == []
    assert c.get("/api/v1/marketing/resumen", headers=yo).json()["saldo_tarjetas"] == 30
    assert c.post(f"/api/v1/marketing/tarjetas/{t['id']}/anular", headers=yo, json={}).status_code == 403
    t = c.post(f"/api/v1/marketing/tarjetas/{t['id']}/anular", headers=ADMIN, json={"nota": "error"}).json()
    assert t["estado"] == "anulada"
    assert c.post(f"/api/v1/marketing/tarjetas/{t['id']}/canjear", headers=yo, json={"importe": "1"}).status_code == 409
    assert c.post("/api/v1/marketing/tarjetas", headers=yo, json={"importe": "10", "caduca": "2020-01-01"}).status_code == 400
