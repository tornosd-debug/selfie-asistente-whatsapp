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
    assert d["clientes"][0]["pedida_en"] and d["texto"] == "Hola {nombre} {enlace}"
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


# --- Calendario de campañas ------------------------------------------------------------

def _ventas_historicas(n):
    from decimal import Decimal
    from app.nucleo.modelos import LineaVenta, Venta
    zona = timezone.utc
    with n.sesiones() as s:
        k = 0
        for anio in (HOY.year - 1, HOY.year - 2):
            for mes, cat, concepto, total in [(5, "Facial", "Limpieza facial", 400), (5, "Facial", "Hidratación", 100),
                                              (5, "Uñas", "Manicura", 200), (2, "Facial", "Limpieza facial", 90),
                                              (2, "Uñas", "Manicura", 50), (8, "Facial", "Limpieza facial", 300),
                                              (5, "Regalo", "Tarjeta regalo 50", 999)]:
                k += 1
                v = Venta(ticket=f"T{k}", fecha=datetime(anio, mes, 10, 12, tzinfo=zona), total=Decimal(total))
                v.lineas.append(LineaVenta(concepto=concepto, categoria=cat, total=Decimal(total),
                                           tipo="tarjeta_regalo" if cat == "Regalo" else "servicio"))
                s.add(v)
        s.commit()


def test_calendario_propone_con_historico(cliente_api):
    _, n, c = cliente_api
    _ventas_historicas(n)
    crear(c)
    assert c.get("/api/v1/marketing/campanas", headers=entrar(c)).status_code == 403
    d = c.get("/api/v1/marketing/campanas", headers=ADMIN).json()
    claves = {x["clave"] for x in d["por_decidir"] + d["campanas"]}
    assert d["estacionalidad"] and all(e["media"] > 0 for e in d["estacionalidad"])
    todas = c.get("/api/v1/marketing/campanas?mes=" + f"{HOY.year + 1}-05", headers=ADMIN).json()["campanas"]
    madre = [x for x in todas if x["clave"].startswith("madre-")]
    assert madre and madre[0]["foco"] == "Tarjeta regalo" and "Facial" in madre[0]["motivo"]
    assert "Tarjeta regalo" not in madre[0]["motivo"].split("vende:")[-1]  # las tarjetas no cuentan como servicio
    # idempotente: segunda vez no duplica
    c.get("/api/v1/marketing/campanas", headers=ADMIN)
    n_total = len([x for x in c.get(f"/api/v1/marketing/campanas?mes={HOY.year + 1}-05", headers=ADMIN).json()["campanas"]
                   if x["clave"].startswith("madre-")])
    assert n_total == 1
    assert claves


def test_campana_editar_anuncios_y_web(cliente_api):
    _, n, c = cliente_api
    crear(c)
    r = c.post("/api/v1/marketing/campanas", headers=ADMIN, json={
        "titulo": "Láser otoño", "inicio": HOY.isoformat(), "fin": (HOY + timedelta(days=5)).isoformat(),
        "gancho": "Empieza el láser", "oferta": "Bono 6 sesiones", "foco": "Depilación láser", "foto": "depilacion-laser"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert c.put(f"/api/v1/marketing/campanas/{cid}", headers=ADMIN, json={"fin": (HOY - timedelta(days=1)).isoformat()}).status_code == 422
    for formato, tipo in [("feed", "image/jpeg"), ("story", "image/jpeg"), ("cartel", "application/pdf"), ("tv", "image/jpeg"), ("web", "image/webp")]:
        a = c.get(f"/api/v1/marketing/campanas/{cid}/anuncio?formato={formato}", headers=ADMIN)
        assert a.status_code == 200 and a.headers["content-type"] == tipo and len(a.content) > 1000
    assert c.get(f"/api/v1/marketing/campanas/{cid}/anuncio?formato=otro", headers=ADMIN).status_code == 422
    assert c.get("/api/v1/publico/promocion").json() == {"activa": False}
    c.put(f"/api/v1/marketing/campanas/{cid}", headers=ADMIN, json={"web": True})
    p = c.get("/api/v1/publico/promocion").json()
    assert p["activa"] and p["titulo"] == "Empieza el láser" and p["oferta"] == "Bono 6 sesiones"
    b = c.get(f"/api/v1/publico/promocion/banner?id={cid}")
    assert b.status_code == 200 and b.headers["content-type"] == "image/webp"
    assert c.get(f"/api/v1/publico/promocion/banner?id={cid + 1}").status_code == 404
    c.put(f"/api/v1/marketing/campanas/{cid}", headers=ADMIN, json={"estado": "descartada"})
    assert c.get("/api/v1/publico/promocion").json() == {"activa": False}


def test_campana_video(cliente_api):
    from app.nucleo import anuncios
    if anuncios._ffmpeg() is None:
        import pytest
        pytest.skip("sin ffmpeg")
    _, n, c = cliente_api
    crear(c)
    cid = c.post("/api/v1/marketing/campanas", headers=ADMIN, json={
        "titulo": "Prueba", "inicio": HOY.isoformat(), "fin": HOY.isoformat()}).json()["id"]
    for formato in ("story", "tv"):
        v = c.get(f"/api/v1/marketing/campanas/{cid}/video?formato={formato}", headers=ADMIN)
        assert v.status_code == 200 and v.headers["content-type"] == "video/mp4" and v.content[4:8] == b"ftyp"
    assert c.get(f"/api/v1/marketing/campanas/{cid}/video?formato=a4", headers=ADMIN).status_code == 422


def test_campana_enlace_canva(cliente_api):
    _, n, c = cliente_api
    crear(c)
    cid = c.post("/api/v1/marketing/campanas", headers=ADMIN, json={
        "titulo": "X", "inicio": HOY.isoformat(), "fin": HOY.isoformat()}).json()["id"]
    url = f"/api/v1/marketing/campanas/{cid}"
    assert c.put(url, headers=ADMIN, json={"canva": "https://malo.example.com/x"}).status_code == 422
    r = c.put(url, headers=ADMIN, json={"canva": "https://www.canva.com/design/DAHeT1BVNxM/edit"})
    assert r.status_code == 200 and r.json()["canva"].endswith("/edit")
    assert c.put(url, headers=ADMIN, json={"gancho": "Hola"}).json()["canva"].endswith("/edit")  # no se pierde al editar otra cosa


def test_campana_foto_propia(cliente_api):
    import io
    from PIL import Image
    _, n, c = cliente_api
    crear(c)
    cid = c.post("/api/v1/marketing/campanas", headers=ADMIN, json={
        "titulo": "Día de la Madre", "inicio": HOY.isoformat(), "fin": HOY.isoformat(), "gancho": "Regala belleza"}).json()["id"]
    url = f"/api/v1/marketing/campanas/{cid}"
    assert c.post(f"{url}/foto", headers=ADMIN, content=b"no soy una foto").status_code == 422
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), (200, 30, 90)).save(buf, "PNG")
    r = c.post(f"{url}/foto", headers=ADMIN, content=buf.getvalue())
    assert r.status_code == 200 and r.json()["foto_propia"] is True
    story = c.get(f"{url}/anuncio?formato=story", headers=ADMIN)
    assert story.status_code == 200 and Image.open(io.BytesIO(story.content)).size == (1080, 1920)
    assert c.delete(f"{url}/foto", headers=ADMIN).json()["foto_propia"] is False


def test_calendario_por_anio(cliente_api):
    _, n, c = cliente_api
    crear(c)
    d = c.get(f"/api/v1/marketing/campanas?anio={HOY.year + 1}", headers=ADMIN).json()
    assert d["anio"] == HOY.year + 1 and d["mes"] == f"{HOY.year + 1}-01"
    assert all(x["inicio"] <= f"{HOY.year + 1}-12-31" and x["fin"] >= f"{HOY.year + 1}-01-01" for x in d["campanas"])


def test_calendario_fondos_guardar_y_publico(cliente_api):
    _, n, c = cliente_api
    crear(c)
    assert c.get("/api/v1/publico/temporadas").json() == {}
    r = c.put("/api/v1/marketing/temporadas", headers=ADMIN, json={
        "feria": {"activa": False, "2027": ["2027-04-05", "2027-04-18"]}, "inventada": {"activa": False}})
    assert r.status_code == 200 and r.json() == {"feria": {"activa": False, "2027": ["2027-04-05", "2027-04-18"]}}
    assert c.get("/api/v1/publico/temporadas").json() == r.json()
    assert c.put("/api/v1/marketing/temporadas", headers=ADMIN, json={"navidad": {"2026": ["2026-12-10", "2026-12-01"]}}).status_code == 400
    assert c.put("/api/v1/marketing/temporadas", headers=ADMIN, json={"navidad": {"2026": ["no", "fecha"]}}).status_code == 400
    assert c.put("/api/v1/marketing/temporadas", headers=ADMIN, json={}).json() == {}
    assert c.get("/api/v1/publico/temporadas").json() == {}


def test_campana_fases_previas(cliente_api):
    _, n, c = cliente_api
    crear(c)
    inicio = HOY + timedelta(days=30)
    r = c.post("/api/v1/marketing/campanas", headers=ADMIN, json={
        "titulo": "Verano", "inicio": inicio.isoformat(), "fin": (inicio + timedelta(days=10)).isoformat()})
    d = r.json()
    f = {x["id"]: x for x in d["fases"]}
    # manual: 7 + 3 + 1 días, seguidas y acabando el día antes de empezar
    assert [x["id"] for x in d["fases"]] == ["creacion", "ejecucion", "puesta"]
    assert f["puesta"]["hasta"] == (inicio - timedelta(days=1)).isoformat() == f["puesta"]["desde"]
    assert f["ejecucion"]["hasta"] == (inicio - timedelta(days=2)).isoformat()
    assert f["creacion"]["desde"] == (inicio - timedelta(days=11)).isoformat()
    # cambiar duraciones; con 0 días la fase desaparece
    d = c.put(f"/api/v1/marketing/campanas/{d['id']}", headers=ADMIN,
              json={"dias_creacion": 40, "dias_puesta": 0}).json()
    assert d["dias_fases"] == {"creacion": 40, "ejecucion": 3, "puesta": 0}
    assert [x["id"] for x in d["fases"]] == ["creacion", "ejecucion"]
    assert c.put(f"/api/v1/marketing/campanas/{d['id']}", headers=ADMIN, json={"dias_creacion": 99}).status_code == 422
    # «ahora toca»: la campaña ya está en su fase de creación (arranca 43 días antes de empezar)
    mes = c.get("/api/v1/marketing/campanas", headers=ADMIN).json()
    assert any(x["titulo"] == "Verano" and x["fase_actual"] == "Creación" for x in mes["ahora"])
    # aparece en el calendario del mes en que cae su primera fase, aunque la campaña empiece más tarde
    arranque = inicio - timedelta(days=43)
    cal = c.get(f"/api/v1/marketing/campanas?mes={arranque:%Y-%m}", headers=ADMIN).json()
    assert any(x["titulo"] == "Verano" for x in cal["campanas"])
