"""Módulos copiados de Koibox: catálogo y stock, bonos vendidos, horarios del equipo y estadísticas."""

import io
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
from sqlalchemy import select

from app.nucleo.bonos import importar_bonos_json
from app.nucleo.modelos import BonoVendido, Clienta, LineaVenta, Producto, Profesional, Servicio, Venta
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import HOY, FakeKoibox, cliente_api, entorno  # noqa: F401


def con_productos_y_bonos(fk: FakeKoibox, n) -> None:
    original = fk.handler

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/api/productos/":
            fk.peticiones.append(req)
            return fk.pagina([
                {"id": 636399, "nombre": "Champú reparador", "referencia": "CH-1", "barcode": "8410000",
                 "categoria": {"id": 54844, "nombre": "Productos de Peluquería"}, "proveedor": {"id": 3, "nombre": "Marycel"},
                 "precio": 18.5, "precio_coste": 7.4, "is_active": True, "impuesto": 1,
                 "stock": {"existencias": 2, "centro": 1, "stock_minimo": 3}},
                {"id": 636400, "nombre": "Gel conductor", "categoria": 1, "precio": 0, "is_uso_interno": True,
                 "stock": {"existencias": 10, "stock_minimo": 2}}])
        if p == "/api/clientes/7/bonos-vendidos":
            fk.peticiones.append(req)
            return httpx.Response(200, json=[{
                "id": 9001, "cliente": 7, "bono": 51890, "fecha": "2026-11-02", "fecha_caducidad": "2027-11-02",
                "is_consumido": False, "venta": 444, "limite_sesiones": None,
                "servicios": [{"servicio_id": 1, "servicio_nombre": "Láser piernas", "cantidad": 6, "consumidos": 2,
                               "is_consumido": False}], "productos": []}])
        return original(req)

    fk.handler = handler
    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(lambda r: fk.handler(r)))


def test_copia_productos_y_stock(cliente_api):
    fk, n, c = cliente_api
    con_productos_y_bonos(fk, n)
    n.sync.catalogo()
    assert all(r.method == "GET" for r in fk.peticiones)
    lista = c.get("/api/v1/productos", headers=ADMIN).json()
    champu = next(p for p in lista if p["nombre"] == "Champú reparador")
    assert champu["categoria"] == "Productos de Peluquería" and champu["proveedor"] == "Marycel"
    assert champu["existencias"] == 2 and champu["bajo_minimo"] and champu["margen_pct"] == 60.0
    assert champu["iva"] is None  # en el catálogo Koibox da un id de impuesto, no el %
    assert [p["nombre"] for p in c.get("/api/v1/productos?bajo_minimo=true", headers=ADMIN).json()] == ["Champú reparador"]
    resumen = c.get("/api/v1/catalogo/resumen", headers=ADMIN).json()
    assert resumen["total_bajo_minimo"] == 1 and resumen["valor_stock_coste"] == 14.8
    # Lo de Koibox se puede cambiar en OlivIA y desde entonces la copia nocturna no lo pisa
    assert c.patch(f"/api/v1/productos/{champu['id']}", headers=ADMIN, json={"precio": 20}).status_code == 200
    assert c.post(f"/api/v1/productos/{champu['id']}/movimientos", headers=ADMIN,
                  json={"tipo": "entrada", "cantidad": 5}).status_code == 201
    n.sync.catalogo()
    champu = next(p for p in c.get("/api/v1/productos", headers=ADMIN).json() if p["nombre"] == "Champú reparador")
    assert champu["existencias"] == 7 and champu["precio"] == 20.0 and champu["gestion_local"]


def test_producto_propio_con_movimientos(cliente_api):
    _, n, c = cliente_api
    crear(c)
    marga = entrar(c)
    assert c.post("/api/v1/productos", headers=marga, json={"nombre": "Crema"}).status_code == 403
    r = c.post("/api/v1/productos", headers=ADMIN, json={"nombre": "Crema solar 50", "precio": "24.90",
                                                         "precio_coste": "10", "iva": 21, "stock_minimo": 2})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert r.json()["existencias"] == 0 and r.json()["bajo_minimo"]
    r = c.post(f"/api/v1/productos/{pid}/movimientos", headers=marga, json={"tipo": "entrada", "cantidad": 6,
                                                                           "nota": "Pedido Marycel"})
    assert r.json()["existencias"] == 6 and not r.json()["bajo_minimo"]
    assert c.post(f"/api/v1/productos/{pid}/movimientos", headers=marga,
                  json={"tipo": "salida", "cantidad": 7}).status_code == 400
    c.post(f"/api/v1/productos/{pid}/movimientos", headers=marga, json={"tipo": "salida", "cantidad": 1})
    r = c.post(f"/api/v1/productos/{pid}/movimientos", headers=ADMIN, json={"tipo": "recuento", "cantidad": 4})
    assert r.json()["existencias"] == 4
    assert c.post(f"/api/v1/productos/{pid}/movimientos", headers=ADMIN,
                  json={"tipo": "regalo", "cantidad": 1}).status_code == 400
    movs = c.get(f"/api/v1/productos/{pid}/movimientos", headers=marga).json()
    assert [m["tipo"] for m in movs] == ["recuento", "salida", "entrada"] and movs[2]["usuaria"] == "Marga"
    assert c.patch(f"/api/v1/productos/{pid}", headers=ADMIN, json={"activo": False}).json()["activo"] is False
    assert c.get("/api/v1/productos", headers=ADMIN).json() == []


def test_catalogo_de_servicios_por_categoria(cliente_api):
    _, n, c = cliente_api
    n.sync.catalogo()
    datos = c.get("/api/v1/catalogo/servicios", headers=ADMIN).json()
    laser = next(s for s in next(x for x in datos["categorias"] if x["nombre"] == "Láser")["servicios"]
                 if s["nombre"] == "Láser piernas")
    assert laser["nombre"] == "Láser piernas" and laser["duracion_min"] == 45 and laser["online"]
    assert laser["profesionales"] == ["Laura", "Marga"]
    assert "combinados" not in datos
    # El combinado de Koibox es un servicio más, con fases de trabajo y de espera
    combinado = next(s for f in datos["categorias"] for s in f["servicios"] if s["nombre"] == "Color y corte")
    assert combinado["con_fases"] and combinado["duracion_min"] == 65 and combinado["precio"] == 60
    ficha = c.get(f"/api/v1/catalogo/servicios/{combinado['id']}", headers=ADMIN).json()
    assert ficha["fases"] == [{"tipo": "trabajo", "nombre": "Láser piernas", "duracion_min": 45},
                              {"tipo": "espera", "nombre": "Espera", "duracion_min": 20}]
    assert ficha["minutos_trabajo"] == 45 and ficha["de_koibox"]


def test_servicio_con_fases_texto_web_y_escandallo(cliente_api):
    fk, n, c = cliente_api
    con_productos_y_bonos(fk, n)
    n.sync.catalogo()
    nuevo = c.post("/api/v1/catalogo/servicios", headers=ADMIN, json={
        "nombre": "Color raíz", "precio": 55, "texto_web": "Tinte y lavado.",
        "fases": [{"tipo": "trabajo", "nombre": "Aplicar color", "duracion_min": 15},
                  {"tipo": "espera", "duracion_min": 45},
                  {"tipo": "trabajo", "nombre": "Lavado", "duracion_min": 20}]})
    assert nuevo.status_code == 201, nuevo.text
    d = nuevo.json()
    assert d["duracion_min"] == 80 and d["minutos_trabajo"] == 35 and d["con_fases"] and not d["de_koibox"]
    # La espera no puede ir al principio ni al final, y hace falta algo de trabajo
    for fases in ([{"tipo": "espera", "duracion_min": 5}, {"tipo": "trabajo", "duracion_min": 5}],
                  [{"tipo": "trabajo", "duracion_min": 5}, {"tipo": "espera", "duracion_min": 5}],
                  [{"tipo": "espera", "duracion_min": 5}]):
        assert c.patch(f"/api/v1/catalogo/servicios/{d['id']}", headers=ADMIN, json={"fases": fases}).status_code == 400
    champu = next(p for p in c.get("/api/v1/productos", headers=ADMIN).json() if p["nombre"] == "Champú reparador")
    r = c.patch(f"/api/v1/catalogo/servicios/{d['id']}", headers=ADMIN,
                json={"escandallo": [{"producto_id": champu["id"], "cantidad": 0.5}]})
    assert r.json()["coste"] == 3.7 and r.json()["margen_pct"] == 93.3
    assert c.patch(f"/api/v1/catalogo/servicios/{d['id']}", headers=ADMIN, json={"escandallo": [
        {"producto_id": champu["id"], "cantidad": 1}, {"producto_id": champu["id"], "cantidad": 1}]}).status_code == 400
    # OlivIA manda: un servicio importado de Koibox se edita entero y la copia ya no lo pisa
    laser = next(s for f in c.get("/api/v1/catalogo/servicios", headers=ADMIN).json()["categorias"]
                 for s in f["servicios"] if s["nombre"] == "Láser piernas")
    assert c.patch(f"/api/v1/catalogo/servicios/{laser['id']}", headers=ADMIN,
                   json={"texto_web": "Depilación láser."}).json()["gestion_local"] is False
    r = c.patch(f"/api/v1/catalogo/servicios/{laser['id']}", headers=ADMIN, json={"precio": 99, "fases": [
        {"tipo": "trabajo", "duracion_min": 10}, {"tipo": "espera", "duracion_min": 20}, {"tipo": "trabajo", "duracion_min": 15}]})
    assert r.json()["gestion_local"] and r.json()["duracion_min"] == 45
    n.sync.catalogo()
    otra = c.get(f"/api/v1/catalogo/servicios/{laser['id']}", headers=ADMIN).json()
    assert otra["texto_web"] == "Depilación láser." and otra["precio"] == 99 and len(otra["fases"]) == 3
    # Los combinados también: si se editan aquí, la copia no los vuelve a pisar
    comb = next(s for f in c.get("/api/v1/catalogo/servicios", headers=ADMIN).json()["categorias"]
                for s in f["servicios"] if s["nombre"] == "Color y corte")
    c.patch(f"/api/v1/catalogo/servicios/{comb['id']}", headers=ADMIN, json={"precio": 70})
    n.sync.catalogo()
    assert c.get(f"/api/v1/catalogo/servicios/{comb['id']}", headers=ADMIN).json()["precio"] == 70
    # Solo la administración edita el catálogo
    crear(c)
    marga = entrar(c)
    assert c.patch(f"/api/v1/catalogo/servicios/{d['id']}", headers=marga, json={"activo": False}).status_code == 403


def test_bonos_de_una_clienta_desde_koibox(cliente_api):
    fk, n, c = cliente_api
    con_productos_y_bonos(fk, n)
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=2))
    with n.sesiones() as s:
        lucia = s.scalar(select(Clienta).where(Clienta.koibox_id == 7)).id
    crear(c)
    marga = entrar(c)
    assert c.get(f"/api/v1/clientas/{lucia}/bonos", headers=marga).json() == []
    bonos = c.post(f"/api/v1/clientas/{lucia}/bonos/koibox", headers=marga).json()
    assert len(bonos) == 1 and bonos[0]["vigente"] and bonos[0]["sesiones_restantes"] == 4
    assert [{k: x[k] for k in ("servicio", "consumidas", "restantes")} for x in bonos[0]["servicios"]] == [{"servicio": "Láser piernas", "consumidas": 2, "restantes": 4}]
    assert bonos[0]["nombre"] == "Bono Láser piernas"
    assert c.get("/api/v1/bonos", headers=marga).json()["sesiones_pendientes"] == 4
    assert c.get("/api/v1/bonos?buscar=lucía", headers=marga).json()["total"] in (0, 1)  # ilike sin tildes en SQLite
    assert c.get("/api/v1/bonos?buscar=García", headers=marga).json()["total"] == 1
    assert all(r.method == "GET" for r in fk.peticiones)


def _venta_json(vid: int, cliente: int, bono: dict, updated: str) -> dict:
    return {"id": vid, "updated": updated, "cliente": {"value": cliente, "text": "Lucía"},
            "lineas_venta": [{"id": vid * 10, "updated": updated, "bono_vendido": bono, "servicio": None},
                             {"id": vid * 10 + 1, "updated": updated, "bono_vendido": None}]}


def test_importar_bonos_de_la_copia_json(entorno):
    _, n = entorno
    n.sync.catalogo()
    with n.sesiones() as s:
        s.add(Clienta(koibox_id=7, nombre="Lucía", apellido1="García"))
        s.commit()
    viejo = {"id": 767435, "servicios": [{"id": 1, "servicio": 1, "sesiones_restantes": 5, "consumidos": 1}],
             "productos": [], "limite_sesiones": None, "is_consumido": False, "fecha_caducidad": "2027-06-29",
             "nombre": "Bono 6 láser piernas", "fecha": "2026-06-29 14:40:00"}
    nuevo = {**viejo, "servicios": [{"id": 1, "servicio": 1, "sesiones_restantes": 3, "consumidos": 3}]}
    agotado = {"id": 769506, "servicios": [{"id": 2, "servicio": 99999, "sesiones_restantes": 0, "consumidos": 1}],
               "productos": [], "limite_sesiones": 1, "is_consumido": True, "fecha_caducidad": "2027-07-02",
               "nombre": "Vendas Frías", "fecha": "2026-07-02 14:04:00"}
    ventas = {"1": _venta_json(1, 7, nuevo, "2026-09-01T10:00:00+0200"),
              "2": _venta_json(2, 7, viejo, "2026-07-01T10:00:00+0200"),  # más viejo: no pisa
              "3": _venta_json(3, 555, agotado, "2026-07-02T14:04:00+0200")}
    cifras = importar_bonos_json(n.sesiones, io.BytesIO(json.dumps(ventas).encode()))
    assert cifras == {"ventas_leidas": 3, "lineas_con_bono": 3, "bonos": 2, "lineas_sin_clienta": 1}
    with n.sesiones() as s:
        b = s.scalar(select(BonoVendido).where(BonoVendido.koibox_id == 767435))
        assert b.clienta.nombre == "Lucía" and b.servicios[0].restantes == 3 and b.servicios[0].servicio_id
        assert b.fecha == date(2026, 6, 29) and b.caducidad == date(2027, 6, 29) and b.venta_koibox_id == 1
        v = s.scalar(select(BonoVendido).where(BonoVendido.koibox_id == 769506))
        assert v.consumido and v.clienta_id is None and v.servicios[0].servicio_id is None
    # Repetir no duplica
    importar_bonos_json(n.sesiones, io.BytesIO(json.dumps(list(ventas.values())).encode()))
    with n.sesiones() as s:
        assert len(s.scalars(select(BonoVendido)).all()) == 2


def test_subir_copia_json_de_bonos(cliente_api):
    _, n, c = cliente_api
    bono = {"id": 1, "servicios": [], "is_consumido": False, "nombre": "Bono", "fecha": "2026-01-01"}
    archivo = json.dumps({"1": _venta_json(1, 7, bono, "2026-01-01T10:00:00+0100")}).encode()
    crear(c)
    assert c.post("/api/v1/importar/bonos-json", headers=entrar(c),
                  files={"archivo": ("v.json", archivo)}).status_code == 403
    assert c.post("/api/v1/importar/bonos-json", headers=ADMIN, files={"archivo": ("v.json", archivo)}).status_code == 202
    for _ in range(50):
        estado = c.get("/api/v1/importar/bonos-json", headers=ADMIN).json()
        if estado and estado[0]["fin"]:
            break
        import time
        time.sleep(0.1)
    assert estado[0]["ok"] and estado[0]["resumen"]["bonos"] == 1


def test_horarios_de_la_semana(cliente_api):
    _, n, c = cliente_api
    manana = HOY + timedelta(days=1)
    n.sync.profesionales()
    n.sync.horarios(semanas=2, hoy=manana - timedelta(days=manana.weekday()))
    n.sync.bloqueos(HOY, HOY + timedelta(days=7))
    n.sync.citas(HOY, HOY + timedelta(days=2))
    datos = c.get(f"/api/v1/horarios/semana?fecha={manana.isoformat()}", headers=ADMIN).json()
    marga = next(p for p in datos["profesionales"] if p["profesional"] == "Marga")
    assert marga["dias"][0]["tramos"] == [["09:00", "14:00"]]
    dia = marga["dias"][manana.weekday()]
    assert dia["bloqueos"] == [{"inicio": "14:00", "fin": "15:00", "titulo": "Comida"}]
    assert dia["citas"] == 60 and dia["minutos_citas"] == 60 * 45
    laura = next(p for p in datos["profesionales"] if p["profesional"] == "Laura")
    # Laura solo tiene «Horario por defecto» (sin año ni semana): vale para todas las semanas
    assert not laura["sin_horario"] and laura["horas_semana"] == 5
    assert laura["dias"][3]["tramos"] == [["10:00", "15:00"]]


def test_estadisticas_y_marketing(cliente_api):
    _, n, c = cliente_api
    n.sync.catalogo()
    hoy = date.today()
    with n.sesiones() as s:
        marga = s.scalar(select(Profesional).where(Profesional.nombre == "Marga"))
        laser = s.scalar(select(Servicio).where(Servicio.koibox_id == 1))
        ana = Clienta(nombre="Ana", apellido1="Ruiz", movil="600000001", acepta_sms=True,
                      fecha_nacimiento=date(1990, hoy.month, 1))
        eva = Clienta(nombre="Eva", apellido1="Gil", movil="600000002")
        s.add_all([ana, eva])
        s.flush()
        momento = datetime.now(timezone.utc) - timedelta(hours=1)
        hace_un_anio = momento - timedelta(days=400)
        for ticket, quien, cuando, total in (("T1", ana, momento, "60"), ("T2", eva, momento, "40"),
                                             ("T0", eva, hace_un_anio, "50"), ("T-1", eva, hace_un_anio, "30"),
                                             ("R-1", ana, momento, "-10")):
            v = Venta(ticket=ticket, fecha=cuando, clienta_id=quien.id, cobrada_por_id=marga.id,
                      forma_pago="Tarjeta" if ticket != "T2" else "Efectivo", total=Decimal(total))
            v.lineas.append(LineaVenta(concepto="Láser piernas", categoria="Láser", servicio_id=laser.id,
                                       realizada_por_id=marga.id, total=Decimal(total)))
            s.add(v)
        s.commit()
    crear(c)
    assert c.get("/api/v1/estadisticas", headers=entrar(c)).status_code == 403
    d = c.get(f"/api/v1/estadisticas?desde={hoy.replace(day=1)}&hasta={hoy}", headers=ADMIN).json()
    assert d["facturacion"] == 90 and d["devoluciones"] == -10 and d["tickets"] == 2 and d["ticket_medio"] == 45
    assert d["clientas_nuevas"] == 1 and d["clientas_atendidas"] == 2  # Eva ya venía del año pasado
    assert d["por_forma_pago"][0] == {"nombre": "Tarjeta", "importe": 50}
    assert d["hecho_por"] == [{"nombre": "Marga", "importe": 90, "servicios": 3}]
    assert d["servicios_top"][0]["veces"] == 3 and d["por_familia"] == [{"nombre": "Láser", "importe": 90}]
    assert "anio_anterior" in d and d["importes_por_linea_estimados"] is False
    with n.sesiones() as s:
        s.add(Venta(ticket="J1", fecha=datetime.now(timezone.utc), total=Decimal("5"), origen="koibox_json"))
        s.commit()
    d = c.get(f"/api/v1/estadisticas?desde={hoy.replace(day=1)}&hasta={hoy}", headers=ADMIN).json()
    assert d["importes_por_linea_estimados"] is True and d["facturacion"] == 95
    assert c.get("/api/v1/estadisticas?desde=2026-02-01&hasta=2026-01-01", headers=ADMIN).status_code == 400
    perdidas = c.get("/api/v1/marketing/clientas-perdidas?meses=6&minimo_visitas=2", headers=ADMIN).json()
    assert perdidas["total"] == 0  # Eva volvió este mes
    cumple = c.get(f"/api/v1/marketing/cumpleanos?mes={hoy.month}", headers=ADMIN).json()
    assert [x["nombre"] for x in cumple] == ["Ana Ruiz"] and cumple[0]["acepta_publicidad"]


def test_dar_de_baja_a_una_profesional(cliente_api):
    _, n, c = cliente_api
    n.sync.catalogo()
    laura = next(p for p in c.get("/api/v1/profesionales", headers=ADMIN).json() if p["nombre"] == "Laura")
    crear(c)
    assert c.patch(f"/api/v1/profesionales/{laura['id']}", headers=entrar(c), json={"activa": False}).status_code == 403
    assert c.patch(f"/api/v1/profesionales/{laura['id']}", headers=ADMIN, json={"activa": False}).json()["activa"] is False
    # Desaparece del catálogo y de los horarios, y la copia de Koibox no la reactiva
    n.sync.profesionales()
    n.sync.catalogo()
    laser = next(s for f in c.get("/api/v1/catalogo/servicios", headers=ADMIN).json()["categorias"]
                 for s in f["servicios"] if s["nombre"] == "Láser piernas")
    assert laser["profesionales"] == ["Marga"]
    nombres = [p["profesional"] for p in c.get("/api/v1/horarios/semana", headers=ADMIN).json()["profesionales"]]
    assert "Laura" not in nombres
    assert next(p for p in c.get("/api/v1/profesionales", headers=ADMIN).json() if p["id"] == laura["id"])["activa"] is False
    assert c.patch(f"/api/v1/profesionales/{laura['id']}", headers=ADMIN, json={"activa": True}).json()["activa"] is True


def test_cifras_con_y_sin_iva(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        v = Venta(ticket="I1", fecha=datetime.now(timezone.utc), total=Decimal("121"), subtotal=Decimal("100"),
                  impuestos=Decimal("21"), forma_pago="Tarjeta")
        v.lineas.append(LineaVenta(concepto="Facial", categoria="Facial", total=Decimal("121"), subtotal=Decimal("100"),
                                   cuota=Decimal("21")))
        # Importación sin base: sin IVA = total − IVA
        s.add_all([v, Venta(ticket="I2", fecha=datetime.now(timezone.utc), total=Decimal("60.5"),
                            impuestos=Decimal("10.5"))])
        s.commit()
    hoy = date.today()
    url = f"/api/v1/estadisticas?desde={hoy.replace(day=1)}&hasta={hoy}"
    con = c.get(url, headers=ADMIN).json()
    sin = c.get(url + "&con_iva=false", headers=ADMIN).json()
    assert con["con_iva"] and con["facturacion"] == 181.5
    assert sin["con_iva"] is False and sin["facturacion"] == 150 and sin["ticket_medio"] == 75
    assert sin["por_familia"] == [{"nombre": "Facial", "importe": 100}]


def test_colores_de_familia_en_la_agenda(cliente_api):
    from tests.test_nucleo import MANANA
    from app.nucleo.modelos import Categoria
    _, n, c = cliente_api
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=14))
    with n.sesiones() as s:
        # Una familia con nombre de Koibox recibe su color al copiarse
        n.sync.guardar_servicio(s, {"id": 999, "nombre": "Limpieza", "categoria": {"id": 77, "nombre": "Faciales"}})
        s.commit()
    familias = c.get("/api/v1/categorias", headers=ADMIN).json()
    assert next(f for f in familias if f["nombre"] == "Faciales")["color"] == "#d4a8fa"
    laser = next(f for f in familias if f["nombre"] == "Láser")
    crear(c, "ana")
    entrar_empleada = entrar(c, "ana")
    assert c.patch(f"/api/v1/categorias/{laser['id']}", json={"color": "#F9952F"},
                   headers=entrar_empleada).status_code == 403
    assert c.patch(f"/api/v1/categorias/{laser['id']}", json={"color": "rojo"}, headers=ADMIN).status_code == 400
    assert c.patch(f"/api/v1/categorias/{laser['id']}", json={"color": "#F9952F"},
                   headers=ADMIN).json()["color"] == "#f9952f"
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=ADMIN).json()
    assert any(x["color"] == "#f9952f" for x in agenda)
    servicios = c.get("/api/v1/catalogo/servicios", headers=ADMIN).json()
    assert next(x for x in servicios["categorias"] if x["nombre"] == "Láser")["color"] == "#f9952f"


def test_producto_dividido_en_unidades(cliente_api):
    from app.nucleo.catalogo import sugerir_unidades

    assert sugerir_unidades("Ampollas vitamina C x10") == 10
    assert sugerir_unidades("Caja 12 unidades") == 12 and sugerir_unidades("Crema solar 50") is None
    _, n, c = cliente_api
    crear(c)
    marga = entrar(c)
    pid = c.post("/api/v1/productos", headers=ADMIN, json={"nombre": "Ampollas x10"}).json()["id"]
    url = f"/api/v1/productos/{pid}"
    c.post(f"{url}/movimientos", headers=marga, json={"tipo": "entrada", "cantidad": 2})
    assert c.post(f"{url}/gastar-unidades", headers=marga, json={"cantidad": 1}).status_code == 400
    assert c.patch(url, headers=marga, json={"unidades_por_envase": 10}).status_code == 403
    assert c.patch(url, headers=ADMIN, json={"unidades_por_envase": 10}).json()["unidades_totales"] == 20
    r = c.post(f"{url}/gastar-unidades", headers=marga, json={"cantidad": 3}).json()
    assert (r["existencias"], r["unidades_sueltas"], r["unidades_totales"]) == (1, 7, 17)
    r = c.post(f"{url}/gastar-unidades", headers=marga, json={"cantidad": 12}).json()
    assert (r["existencias"], r["unidades_sueltas"]) == (0, 5)
    assert c.post(f"{url}/gastar-unidades", headers=marga, json={"cantidad": 6}).status_code == 400
    assert c.post(f"{url}/abrir-envase", headers=marga, json={"cantidad": 1}).status_code == 400
    movs = c.get(f"{url}/movimientos", headers=marga).json()
    assert movs[0]["tipo"] == "unidades" and movs[0]["sueltas_despues"] == 5
    assert c.patch(url, headers=ADMIN, json={"unidades_por_envase": None}).json()["unidades_totales"] is None


def test_facturacion_mensual_historica(cliente_api):
    _, n, c = cliente_api
    from app.nucleo.modelos import FacturacionMensual
    with n.sesiones() as s:
        s.add_all([FacturacionMensual(anio=2023, mes=6, importe=Decimal("41479.13")),
                   FacturacionMensual(anio=2023, mes=7, importe=Decimal("1000")),
                   Venta(ticket="T-H1", fecha=datetime(2024, 1, 20, 12, tzinfo=timezone.utc), total=Decimal("100"))])
        s.commit()
    crear(c)
    assert c.get("/api/v1/estadisticas/mensual", headers=entrar(c)).status_code == 403
    d = c.get("/api/v1/estadisticas/mensual", headers=ADMIN).json()
    por = {a["anio"]: a for a in d["anios"]}
    assert por[2023]["meses"][5] == 41479.13 - 8634.5  # jun-2023 sin bonos a mano
    assert por[2023]["meses"][6] == 1000
    assert por[2024]["meses"][0] == 100 - 25460.25  # ene-2024: ajuste de david (aquí sin datos reales)
    assert {x["mes"] for x in d["ajustados"]} == {"2023-06", "2024-01"}


def test_ficha_de_venta_del_producto(cliente_api):
    _, n, c = cliente_api
    crear(c)
    p = c.post("/api/v1/productos", headers=ADMIN, json={"nombre": "Peptide T98 Champoo 300ml"}).json()
    assert p["para_que"] == "" and p["gestion_local"] is False
    assert c.post("/api/v1/productos/fichas/rellenar", headers=ADMIN).json() == {"rellenadas": 1}
    p = next(x for x in c.get("/api/v1/productos", headers=ADMIN).json() if x["id"] == p["id"])
    assert p["ficha_marca"] == "Tahe" and "péptidos" in p["para_que"] and p["argumentos"] and not p["ficha_revisar"]
    # Editar la ficha no congela la copia de Koibox; una ficha ya escrita no se pisa
    r = c.patch(f"/api/v1/productos/{p['id']}", headers=ADMIN, json={"para_que": "Mi texto", "ficha_revisar": True}).json()
    assert r["para_que"] == "Mi texto" and r["ficha_revisar"] and r["gestion_local"] is False
    assert c.post("/api/v1/productos/fichas/rellenar", headers=ADMIN).json() == {"rellenadas": 0}


def test_fichas_sin_promesas_medicas_ni_huecos():
    from app.nucleo.fichas_producto import _REGLAS, ficha_para
    prohibidas = ("cura", "curar", "trata la ", "elimina", "garantiza", "medic", "enfermedad", "terapéutic")
    for _, _, para_que, args, _r in _REGLAS:
        for t in [para_que, *args]:
            assert not any(w in t.lower() for w in prohibidas), t
    assert ficha_para("Algo que no existe")["revisar"] is True
