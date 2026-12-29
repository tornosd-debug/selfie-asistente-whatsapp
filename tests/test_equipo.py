"""App del equipo: cuentas, acceso, permisos y contestar desde la bandeja."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.nucleo import equipo
from app.nucleo.acceso import emitir_pase, leer_pase
from app.nucleo.modelos import Mensaje, ahora
from tests.test_nucleo import HOY, cliente_api, entorno  # noqa: F401 - fixtures

ADMIN = {"Authorization": "Bearer t0k3n"}


@pytest.fixture(autouse=True)
def sin_fallos():
    equipo._fallos.clear()


def crear(c, usuario="marga", rol="empleada", clave="clave-larga-1"):
    r = c.post("/api/v1/usuarias", headers=ADMIN, json={"usuario": usuario, "nombre": usuario.title(),
                                                         "clave": clave, "rol": rol})
    assert r.status_code == 201, r.text
    return r.json()


def entrar(c, usuario="marga", clave="clave-larga-1"):
    r = c.post("/api/v1/acceso", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['pase']}"}


def test_pase_firmado_y_caducidad():
    p = emitir_pase("s", 7, ahora=1000)
    assert leer_pase("s", p, ahora=1001).usuaria_id == 7
    assert leer_pase("otro", p, ahora=1001) is None
    assert leer_pase("s", p, ahora=1000 + 31 * 86400) is None
    assert leer_pase("s", p[:-2] + "xx", ahora=1001) is None


def test_crear_cuenta_y_entrar(cliente_api):
    _, _, c = cliente_api
    u = crear(c)
    assert "clave" not in str(u)
    h = entrar(c)
    yo = c.get("/api/v1/yo", headers=h).json()
    assert yo["nombre"] == "Marga" and yo["rol"] == "empleada" and yo["whatsapp_listo"] is False
    assert c.get("/api/v1/bandeja", headers=h).status_code == 403  # el chat es de recepción y encargada
    # Una empleada no gestiona cuentas ni lanza copias
    assert c.get("/api/v1/usuarias", headers=h).status_code == 403
    assert c.post("/api/v1/sync/todo", headers=h).status_code == 403
    assert c.post("/api/v1/acceso", json={"usuario": "marga", "clave": "mal"}).status_code == 401
    assert c.post("/api/v1/usuarias", headers=ADMIN, json={"usuario": "marga", "nombre": "M",
                                                            "clave": "otra-clave-1"}).status_code == 409


def test_bloqueo_tras_varios_fallos(cliente_api):
    _, _, c = cliente_api
    crear(c)
    for _ in range(10):
        assert c.post("/api/v1/acceso", json={"usuario": "marga", "clave": "mal"}).status_code == 401
    assert c.post("/api/v1/acceso", json={"usuario": "marga", "clave": "clave-larga-1"}).status_code == 429


def test_cambio_de_clave_y_baja_anulan_pases(cliente_api):
    _, _, c = cliente_api
    u = crear(c)
    h = entrar(c)
    c.patch(f"/api/v1/usuarias/{u['id']}", headers=ADMIN, json={"clave": "nueva-clave-2"})
    assert c.get("/api/v1/yo", headers=h).status_code == 401
    h2 = entrar(c, clave="nueva-clave-2")
    c.patch(f"/api/v1/usuarias/{u['id']}", headers=ADMIN, json={"activa": False})
    assert c.get("/api/v1/yo", headers=h2).status_code == 401
    assert c.post("/api/v1/acceso", json={"usuario": "marga", "clave": "nueva-clave-2"}).status_code == 401


def test_admin_no_se_quita_su_acceso(cliente_api):
    _, _, c = cliente_api
    u = crear(c, "david", rol="admin")
    h = entrar(c, "david")
    assert c.patch(f"/api/v1/usuarias/{u['id']}", headers=h, json={"activa": False}).status_code == 400
    assert c.patch(f"/api/v1/usuarias/{u['id']}", headers=h, json={"rol": "empleada"}).status_code == 400


def test_responder_por_whatsapp(cliente_api):
    _, n, c = cliente_api
    crear(c, rol="recepcion")
    h = entrar(c)
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="¿Hay hueco?",
                         id_externo="wamid.1")
    conv = c.get("/api/v1/bandeja", headers=h).json()["conversaciones"][0]
    url = f"/api/v1/conversaciones/{conv['id']}/responder"
    assert c.post(url, headers=h, json={"texto": "Sí"}).status_code == 503  # WhatsApp sin conectar

    enviados, pausados = [], []
    n.enviar_whatsapp = lambda tel, txt: enviados.append((tel, txt)) or "wamid.respuesta"
    n.pausar_asistente = pausados.append
    assert c.post(url, headers=h, json={"texto": "Sí, a las 17:00"}).status_code == 200
    assert enviados == [("34600111222", "Sí, a las 17:00")] and pausados == ["34600111222"]
    ultimo = c.get(f"/api/v1/conversaciones/{conv['id']}/mensajes", headers=h).json()[-1]
    assert ultimo["autor"] == "equipo" and ultimo["usuaria"] == "Marga"

    # Pasadas 24 h desde su último mensaje, WhatsApp no deja texto libre
    with n.sesiones() as s:
        for m in s.query(Mensaje).filter(Mensaje.sentido == "entrante"):
            m.creado = ahora() - timedelta(hours=25)
        s.commit()
    assert c.post(url, headers=h, json={"texto": "¿Sigues ahí?"}).status_code == 409
    assert len(enviados) == 1

    # La plantilla «Buenas» sí puede reabrir el chat
    url_r = f"/api/v1/conversaciones/{conv['id']}/reabrir"
    assert c.post(url_r, headers=h).status_code == 503
    reabiertos = []
    n.reabrir_whatsapp = lambda tel, nom: reabiertos.append(tel) or "wamid.buenas"
    assert c.post(url_r, headers=h).status_code == 200
    assert reabiertos == ["34600111222"]
    assert c.get(f"/api/v1/conversaciones/{conv['id']}/mensajes", headers=h).json()[-1]["texto"].startswith("Hola ")


def test_fallo_de_whatsapp_no_guarda_el_mensaje(cliente_api):
    _, n, c = cliente_api
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="Hola",
                         id_externo="wamid.2")

    def falla(tel, txt):
        raise RuntimeError("token caducado")
    n.enviar_whatsapp = falla
    conv = c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"][0]
    r = c.post(f"/api/v1/conversaciones/{conv['id']}/responder", headers=ADMIN, json={"texto": "Hola"})
    assert r.status_code == 502
    assert len(c.get(f"/api/v1/conversaciones/{conv['id']}/mensajes", headers=ADMIN).json()) == 1


def test_la_app_se_sirve():
    c = TestClient(app)
    r = c.get("/equipo/")
    assert r.status_code == 200 and "OlivIA" in r.text
    assert c.get("/equipo", follow_redirects=False).status_code in (301, 302, 307)
    assert c.get("/equipo/manifest.webmanifest").status_code == 200


def test_datos_privados_con_permiso_y_registro(cliente_api):
    from app.nucleo.cifrado import Cifrador
    from app.nucleo.modelos import AccesoDatos
    fk, n, c = cliente_api
    n.cifrador = n.sync.cifrador = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    n.sync.citas(HOY, HOY)
    clienta_id = c.get("/api/v1/clientas", params={"q": "Lucía"}, headers=ADMIN).json()[0]["id"]
    crear(c)
    h = entrar(c)
    assert c.get(f"/api/v1/clientas/{clienta_id}/privado", headers=h).status_code == 403
    u = c.get("/api/v1/usuarias", headers=ADMIN).json()[0]
    c.patch(f"/api/v1/usuarias/{u['id']}", headers=ADMIN, json={"ve_datos_salud": True})
    assert c.get("/api/v1/yo", headers=h).json()["ve_salud"] is True  # el permiso vale al momento
    r = c.get(f"/api/v1/clientas/{clienta_id}/privado", headers=h)
    assert r.status_code == 200 and r.json() == {"informacion_clinica": "Alergia X", "dni": "12345678Z",
                                                 "leido_de_koibox": True}
    with n.sesiones() as s:
        accesos = s.query(AccesoDatos).all()
        assert [(a.usuaria, a.clienta_id) for a in accesos] == [("Marga", clienta_id)]


def _aviso_zadarma(c, datos, secreto="zd-secreto", firma=None):
    from urllib.parse import urlencode
    from app.nucleo.centralita import firma_zadarma
    if datos["event"] == "NOTIFY_END":
        texto = datos["caller_id"] + datos["called_did"] + datos["call_start"]
    else:
        texto = datos.get("internal", "") + datos["destination"] + datos["call_start"]
    return c.post("/api/v1/zadarma/aviso", content=urlencode(datos),
                  headers={"Content-Type": "application/x-www-form-urlencoded",
                           "Signature": firma or firma_zadarma(secreto, texto)})


def test_llamadas_de_zadarma(cliente_api, monkeypatch):
    _, n, c = cliente_api
    monkeypatch.setenv("ZADARMA_API_SECRET", "zd-secreto")
    assert c.get("/api/v1/zadarma/aviso", params={"zd_echo": "abc123"}).text == "abc123"
    perdida = {"event": "NOTIFY_END", "call_start": "2026-12-17 19:00:05", "pbx_call_id": "in_1",
               "caller_id": "+34600111222", "called_did": "34954709934", "duration": "0",
               "disposition": "no answer"}
    assert _aviso_zadarma(c, perdida, firma="mala").status_code == 401
    assert _aviso_zadarma(c, perdida).status_code == 200
    assert _aviso_zadarma(c, perdida).status_code == 200  # repetido: no se duplica
    bandeja = c.get("/api/v1/bandeja", headers=ADMIN).json()
    assert [t["tipo"] for t in bandeja["tareas"]] == ["devolver_llamada"]
    assert bandeja["conversaciones"][0]["canal"] == "telefono"
    # Se le devuelve la llamada y contesta: la tarea queda hecha
    devuelta = {"event": "NOTIFY_OUT_END", "call_start": "2026-12-17 19:10:00", "pbx_call_id": "out_1",
                "internal": "100", "destination": "600111222", "duration": "75", "disposition": "answered"}
    assert _aviso_zadarma(c, devuelta).status_code == 200
    assert c.get("/api/v1/bandeja", headers=ADMIN).json()["tareas"] == []
    assert c.post("/api/v1/zadarma/aviso", content="event=NOTIFY_START").json()["ignorado"] == "NOTIFY_START"


def test_pausar_y_devolver_a_olivia(cliente_api, tmp_path):
    from app.store import Store
    _, n, c = cliente_api
    store = Store(str(tmp_path / "asistente.sqlite3"))
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="Hola", id_externo="w1")
    conv = c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"][0]["id"]
    # Sin WhatsApp conectado no hay nada que pausar
    assert c.get(f"/api/v1/conversaciones/{conv}/asistente", headers=ADMIN).json()["disponible"] is False
    assert c.post(f"/api/v1/conversaciones/{conv}/asistente", headers=ADMIN, json={"activo": False}).status_code == 503
    n.pausar_asistente = lambda tel: store.pasar_a_humano(tel, por="equipo")
    n.estado_asistente = store.pausa_hasta
    n.reanudar_asistente = store.devolver_al_asistente
    crear(c, rol="recepcion")
    h = entrar(c)
    assert c.get(f"/api/v1/conversaciones/{conv}/asistente", headers=h).json() == \
        {"disponible": True, "pausa": None, "hasta": None}
    r = c.post(f"/api/v1/conversaciones/{conv}/asistente", headers=h, json={"activo": False}).json()
    assert r["pausa"] == "equipo" and r["hasta"] and store.en_manos_humanas("34600111222")
    r = c.post(f"/api/v1/conversaciones/{conv}/asistente", headers=h, json={"activo": True}).json()
    assert r["pausa"] is None and not store.en_manos_humanas("34600111222")
    assert c.get(f"/api/v1/conversaciones/{conv}/asistente").status_code == 401


def test_importar_exportacion_de_clientas(cliente_api):
    import io
    from openpyxl import Workbook
    from app.nucleo.cifrado import Cifrador
    from app.nucleo.modelos import Clienta
    _, n, c = cliente_api
    n.cifrador = n.sync.cifrador = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    n.sync.citas(HOY, HOY)  # Lucía (id Koibox 7) ya está, leída de la API
    crear(c)
    csv = ("Id;Nombre;Apellidos;Teléfono móvil;E-mail;DNI;Fecha de nacimiento;Observaciones;Columna rara\n"
           "7;Otra;Persona;600 11 12 22;;99999999R;01/02/1990;nota nueva;x\n"
           "900;Ana;Pérez Gil;+34 655 44 33 22;ana@example.com;11111111H;15/03/1985;Piel seca;y\n"
           ";Sin;Contacto;;;;;;\n"
           ";Eva;Mora;;eva@example.com;;;;\n")
    archivo = {"archivo": ("clientes.csv", csv.encode("cp1252"), "text/csv")}
    assert c.post("/api/v1/importar/clientas", headers=entrar(c), files=archivo).status_code == 403
    r = c.post("/api/v1/importar/clientas", headers=ADMIN, files=archivo)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["filas"], d["creadas"], d["omitidas"], d["dni_cifrados"]) == (4, 2, 1, 1)
    assert d["columnas_ignoradas"] == ["Columna rara"] and "Ana" not in r.text
    with n.sesiones() as s:
        lucia = s.query(Clienta).filter_by(koibox_id=7).one()
        assert lucia.nombre == "Lucía" and lucia.notas == "nota nueva"  # no se pisa el nombre de Koibox
        ana = s.query(Clienta).filter_by(koibox_id=900).one()
        assert (ana.apellido1, ana.apellido2, ana.movil_normalizado) == ("Pérez", "Gil", "34655443322")
        assert n.cifrador.descifrar(ana.dni_cifrado) == "11111111H" and ana.fecha_nacimiento.year == 1985
    # Repetirla no duplica; un Excel también vale
    libro = Workbook()
    libro.active.append(["Nombre", "Apellido 1", "Móvil", "Email"])
    libro.active.append(["Ana", "Pérez", "655443322", "ana@example.com"])
    b = io.BytesIO()
    libro.save(b)
    d = c.post("/api/v1/importar/clientas", headers=ADMIN, files={"archivo": ("c.xlsx", b.getvalue())}).json()
    assert d["creadas"] == 0 and d["filas"] == 1
    malo = c.post("/api/v1/importar/clientas", headers=ADMIN, files={"archivo": ("x.csv", b"a;b\n1;2\n")})
    assert malo.status_code == 400


def test_importar_historial_de_citas(cliente_api):
    from datetime import date
    from app.nucleo.modelos import Cita, Clienta, Profesional
    _, n, c = cliente_api
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=1))  # Lucía (600111222) y una cita reciente
    viejo = (HOY - timedelta(days=400)).isoformat()
    tsv = ("Código\tCliente\tTeléfono\tEmpleado\tFecha\tHora\tTítulo\tEstado\tObservaciones\t"
           "Fecha último movimiento\tServicios\tRecursos\n"
           f'1\tLucía García\t600111222\tMARGA\t{viejo}\t10:00:00\t\tRealizada\t(1) - Láser\t\t" -Láser piernas\n -Servicio de 2019"\t\n'
           f"2\tNueva Clienta Ruiz\t611 999 888\tAntigua Empleada\t{viejo}\t12:30:00\tTinte\tRealizada\t\t\t -Tinte viejo\t\n"
           f"3\tLucía García\t600111222\tMarga\t{HOY.isoformat()}\t10:00:00\t\tPendiente\t\t\t -Láser piernas\t\n"
           f"4\t\t\t\t{viejo}\t\t\t\t\t\t\t\n")
    archivo = {"archivo": ("agenda.txt", tsv.encode("utf-8"), "text/plain")}
    crear(c)
    assert c.post("/api/v1/importar/citas", headers=entrar(c), files=archivo).status_code == 403
    d = c.post("/api/v1/importar/citas", headers=ADMIN, files=archivo).json()
    assert (d["importadas"], d["recientes_omitidas"], d["omitidas"], d["clientas_nuevas"]) == (2, 1, 1, 1)
    assert d["profesionales_nuevas"] == 1 and d["servicios_sin_catalogo_distintos"] == 2
    again = c.post("/api/v1/importar/citas", headers=ADMIN, files=archivo).json()
    assert again["importadas"] == 0 and again["ya_estaban"] == 2
    with n.sesiones() as s:
        vieja = s.query(Cita).filter(Cita.fecha == date.fromisoformat(viejo), Cita.observaciones != "").one()
        assert vieja.koibox_id is None and [x.nombre for x in vieja.servicios] == ["Láser piernas"]
        assert vieja.profesional.nombre == "Marga" and vieja.clienta.movil_normalizado == "34600111222"
        assert s.query(Profesional).filter_by(nombre="Antigua Empleada").one().activa is False
        assert s.query(Clienta).filter_by(movil_normalizado="34611999888").one().apellido1 == "Clienta"
    # La copia automática no marca como borradas las importadas
    n.sync.citas(HOY - timedelta(days=500), HOY)
    with n.sesiones() as s:
        assert not any(x.borrada_en_koibox for x in s.query(Cita).filter(Cita.koibox_id.is_(None)))
    ficha = c.get(f"/api/v1/clientas/{vieja.clienta_id}", headers=ADMIN).json()
    assert any(x["fecha"] == viejo for x in ficha["ultimas_citas"])


def _ventas_koibox() -> bytes:
    """Excel con la forma de la exportación de ventas de Koibox (datos inventados)."""
    import io
    from datetime import datetime
    from openpyxl import Workbook
    cab = ["Fecha venta", "Fecha emisión", "Ticket", "Código de cliente", "DNI", "Email", "Cliente", "Empleado",
           "Concepto", "Código barras", "Referencia", "Categoría", "Cantidad", "Subtotal", "Impuesto", "Cuota",
           "Descuento", "Total", "Forma de pago", "Deuda", "Pagado", "Saldo monedero ingresado",
           "Impuesto saldo monedero", "Subtotal saldo monedero ingresado", "Observaciones"]
    f = datetime(2026, 11, 3, 10, 30)
    libro = Workbook()
    h = libro.active
    h.title = "General"
    h.append(cab)
    def linea(t, cliente, email, emp, concepto, total):
        h.append([f, None, t, 7, None, email, cliente, emp, concepto, None, None, "Láser", 1,
                  round(total / 1.21, 2), "21.00%", round(total - total / 1.21, 2), 0, total] + [None] * 7)
    def cierre(t, cliente, email, emp, total, pago):
        h.append([f, f, t, 7, None, email, cliente, emp, "Total Ticket", None, None, None, None,
                  round(total / 1.21, 2), None, round(total - total / 1.21, 2), 0, total, pago, 0, "Sí", 0,
                  None, None, None])
        h.append([None] * len(cab))
    linea(2610001, "Lucía García", "l@example.com", "Marga", "Láser piernas", 60)
    linea(2610001, "Lucía García", "l@example.com", "Laura", "Producto X", 15)
    cierre(2610001, "Lucía García", "l@example.com", "Laura", 75, "Tarjeta")
    linea(2610002, "Desconocida Pérez", None, "Nueva Empleada", "Corte", 20)
    cierre(2610002, "Desconocida Pérez", None, "Nueva Empleada", 20, "Efectivo")
    linea("R-2600001", "Lucía García", "l@example.com", "Marga", "Láser piernas", -60)
    cierre("R-2600001", "Lucía García", "l@example.com", "Marga", -60, "Tarjeta")
    libro.create_sheet("Por empleado").append(["Fecha venta", "Ticket"])
    b = io.BytesIO()
    libro.save(b)
    return b.getvalue()


def test_importar_ventas(cliente_api):
    from app.nucleo.modelos import Venta
    _, n, c = cliente_api
    n.sync.catalogo()
    n.sync.citas(HOY, HOY)  # Lucía, con email l@example.com
    crear(c)
    archivo = {"archivo": ("Ventas.xlsx", _ventas_koibox())}
    assert c.post("/api/v1/importar/ventas", headers=entrar(c), files=archivo).status_code == 403
    d = c.post("/api/v1/importar/ventas", headers=ADMIN, files=archivo).json()
    assert (d["importados"], d["lineas"], d["devoluciones"], d["sin_clienta"]) == (3, 4, 1, 1)
    assert d["importe"] == 35.0 and d["profesionales_nuevas"] == 1 and d["desde"] == "2026-11-03"
    assert "Lucía" not in str(d)
    assert c.post("/api/v1/importar/ventas", headers=ADMIN, files=archivo).json()["ya_estaban"] == 3
    with n.sesiones() as s:
        v = s.query(Venta).filter_by(ticket="2610001").one()
        assert v.cobrada_por.nombre == "Laura" and v.forma_pago == "Tarjeta" and float(v.total) == 75
        assert [(l.concepto, l.realizada_por.nombre, l.servicio is not None) for l in v.lineas] == \
            [("Láser piernas", "Marga", True), ("Producto X", "Laura", False)]
        lucia = v.clienta_id
    ficha = c.get(f"/api/v1/clientas/{lucia}", headers=ADMIN).json()
    assert {x["ticket"] for x in ficha["ventas"]} == {"2610001", "R-2600001"}
    assert c.post("/api/v1/importar/ventas", headers=ADMIN,
                  files={"archivo": ("x.csv", b"a;b\n1;2\n")}).status_code == 400


def test_plantillas_de_importacion(cliente_api):
    import io
    from openpyxl import load_workbook
    from app.nucleo.importar import importar_citas, importar_clientas, importar_ventas
    _, n, c = cliente_api
    for tipo, funcion in (("clientas", importar_clientas), ("citas", importar_citas), ("ventas", importar_ventas)):
        r = c.get(f"/api/v1/importar/plantilla/{tipo}")
        assert r.status_code == 200 and "spreadsheet" in r.headers["content-type"]
        libro = load_workbook(io.BytesIO(r.content))
        filas = [list(x) for x in libro.worksheets[0].iter_rows(values_only=True)]
        assert len(filas) == 1  # solo títulos, sin datos
        # El importador reconoce todas las columnas de su plantilla
        with n.sesiones() as s:
            if tipo == "clientas":
                assert importar_clientas(s, None, filas)["columnas_ignoradas"] == []
            else:
                funcion(s, filas)
    assert c.get("/api/v1/importar/plantilla/otra").status_code == 404


def test_numero_compartido_no_se_adivina(cliente_api):
    from app.nucleo.comunicacion import registrar_mensaje
    from app.nucleo.modelos import Clienta, Conversacion
    _, n, c = cliente_api
    with n.sesiones() as s:
        ana = Clienta(nombre="Ana", apellido1="Ruiz", movil_normalizado="34622000111", koibox_id=501)
        eva = Clienta(nombre="Eva", apellido1="Ruiz", movil_normalizado="34622000111", koibox_id=502)
        sola = Clienta(nombre="Sola", movil_normalizado="34633000111", koibox_id=503)
        s.add_all([ana, eva, sola])
        s.flush()
        for tel in ("622000111", "633000111"):
            registrar_mensaje(s, canal="whatsapp", contacto=tel, sentido="entrante", autor="clienta", texto="Hola")
        s.commit()
        ids = {"ana": ana.id, "eva": eva.id, "sola": sola.id}
    bandeja = {x["contacto"]: x for x in c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"]}
    assert bandeja["34633000111"]["clienta_id"] == ids["sola"]
    compartida = bandeja["34622000111"]
    assert compartida["clienta_id"] is None
    crear(c, rol="recepcion")
    f = c.get(f"/api/v1/conversaciones/{compartida['id']}/fichas", headers=entrar(c)).json()
    assert sorted(p["nombre"] for p in f["posibles"]) == ["Ana Ruiz", "Eva Ruiz"]
    # OlivIA: fichas del número y elección de la clienta
    assert n.fichas_de_telefono("34622000111") == {"elegida": None, "fichas": [
        {"koibox_id": 501, "nombre": "Ana Ruiz", "nombre_pila": "Ana", "nombre_completo": "Ana Ruiz"},
        {"koibox_id": 502, "nombre": "Eva Ruiz", "nombre_pila": "Eva", "nombre_completo": "Eva Ruiz"}]}
    assert n.elegir_ficha("34622000111", 999) is False
    assert n.elegir_ficha("34622000111", 502) is True
    assert n.fichas_de_telefono("34622000111")["elegida"] == 502
    # Un mensaje nuevo no deshace la elección
    n.registrar_whatsapp(telefono="34622000111", sentido="entrante", autor="clienta", texto="Soy Eva")
    with n.sesiones() as s:
        assert s.get(Conversacion, compartida["id"]).clienta_id == ids["eva"]
    # El equipo la cambia, o vuelve al enlace automático
    r = c.put(f"/api/v1/conversaciones/{compartida['id']}/clienta", headers=entrar(c), json={"clienta_id": ids["ana"]})
    assert r.json()["clienta_id"] == ids["ana"] and r.json()["confirmada"] is True
    r = c.put(f"/api/v1/conversaciones/{compartida['id']}/clienta", headers=ADMIN, json={"clienta_id": None})
    assert r.json()["clienta_id"] is None and r.json()["confirmada"] is False
    assert c.put(f"/api/v1/conversaciones/{compartida['id']}/clienta", headers=ADMIN,
                 json={"clienta_id": 99999}).status_code == 404


def test_chat_pasado_al_equipo_en_rojo_hasta_que_contesten(cliente_api):
    _, n, c = cliente_api
    n.registrar_whatsapp(telefono="34644000111", sentido="entrante", autor="clienta", texto="Quiero una queja")
    n.marcar_pasada("34644000111")
    v = next(x for x in c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"] if x["contacto"] == "34644000111")
    assert v["pasada_al_equipo"] is True and v["parpadea"] is True and v["clienta_id"] is None
    crear(c, rol="recepcion")
    c.post(f"/api/v1/conversaciones/{v['id']}/leida", headers=entrar(c))
    with n.sesiones() as s:
        from app.nucleo.modelos import Conversacion
        assert s.get(Conversacion, v["id"]).pasada_vista_en is not None
    v = next(x for x in c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"] if x["id"] == v["id"])
    # Abierta: deja de parpadear pero sigue en rojo hasta que alguien conteste
    assert v["pasada_al_equipo"] is True and v["parpadea"] is False
    # Contestar desde el móvil también la quita
    n.marcar_pasada("34644000111")
    n.registrar_whatsapp(telefono="34644000111", sentido="saliente", autor="equipo", texto="Te llamo ahora")
    v = next(x for x in c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"] if x["id"] == v["id"])
    assert v["pasada_al_equipo"] is False


def test_vuelve_a_parpadear_si_nadie_contesta_en_30_min():
    from app.nucleo.comunicacion import pide_atencion
    from app.nucleo.modelos import Conversacion
    t0 = ahora()
    v = Conversacion(canal="whatsapp", contacto="34600", pasada_al_equipo_en=t0)
    assert pide_atencion(v, t0)
    v.pasada_vista_en = t0
    assert not pide_atencion(v, t0 + timedelta(minutes=29))
    assert pide_atencion(v, t0 + timedelta(minutes=30))
    v.pasada_vista_en = t0.replace(tzinfo=None)  # como lo devuelve SQLite
    assert pide_atencion(v, t0 + timedelta(minutes=31))


def test_app_del_equipo_se_revalida_siempre():
    c = TestClient(app)
    r = c.get("/equipo/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_chat_que_atiende_olivia_va_en_verde_sin_contador_ni_parpadeo(cliente_api, tmp_path):
    from app.store import Store
    _, n, c = cliente_api
    store = Store(str(tmp_path / "asistente.sqlite3"))
    n.estado_asistente = store.pausa_hasta
    n.pausar_asistente = lambda tel: store.pasar_a_humano(tel, por="equipo")
    n.reanudar_asistente = store.devolver_al_asistente

    def fila():
        return next(x for x in c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"]
                    if x["contacto"] == "34655000111")

    n.registrar_whatsapp(telefono="34655000111", sentido="entrante", autor="clienta", texto="Hola")
    v = fila()
    assert v["olivia_atiende"] is True and v["no_leidos"] == 0 and v["pasada_al_equipo"] is False
    n.registrar_whatsapp(telefono="34655000111", sentido="saliente", autor="asistente", texto="Hola, soy OlivIA")
    # Pasada sin pausa (p. ej. la pausa ya caducó): no parpadea mientras OlivIA contesta
    n.marcar_pasada("34655000111")
    assert fila()["pasada_al_equipo"] is False
    # OlivIA la pasa (queda en pausa): parpadea y cuenta los mensajes nuevos de la clienta
    store.pasar_a_humano("34655000111", por="asistente")
    n.registrar_whatsapp(telefono="34655000111", sentido="entrante", autor="clienta", texto="¿Hola?")
    v = fila()
    assert v["olivia_atiende"] is False and v["pasada_al_equipo"] is True and v["no_leidos"] == 1
    # Abrirla quita el parpadeo, no el rojo
    c.post(f"/api/v1/conversaciones/{v['id']}/leida", headers=ADMIN)
    v = fila()
    assert v["pasada_al_equipo"] is True and v["parpadea"] is False and v["olivia_atiende"] is False
    # Devolverla a OlivIA quita el parpadeo
    r = c.post(f"/api/v1/conversaciones/{v['id']}/asistente", headers=ADMIN, json={"activo": True})
    assert r.status_code == 200
    store.pasar_a_humano("34655000111", por="equipo")
    assert fila()["pasada_al_equipo"] is False


def test_el_dni_sale_en_la_ficha_para_todo_el_equipo(cliente_api):
    _, n, c = cliente_api
    from sqlalchemy import select

    from app.nucleo.cifrado import Cifrador
    from app.nucleo.modelos import AccesoDatos, Clienta
    n.cifrador = Cifrador("x" * 40)
    with n.sesiones() as s:
        cl = Clienta(nombre="Prueba", dni_cifrado=n.cifrador.cifrar("12345678Z"))
        sin = Clienta(nombre="Sin DNI")
        s.add_all([cl, sin])
        s.commit()
        ids = cl.id, sin.id
    crear(c)  # empleada sin permiso de salud
    h = entrar(c)
    assert c.get(f"/api/v1/clientas/{ids[0]}/dni", headers=h).json() == {"dni": "12345678Z"}
    with n.sesiones() as s:
        assert s.scalar(select(AccesoDatos).where(AccesoDatos.que == "dni")).usuaria == "Marga"
    assert c.get(f"/api/v1/clientas/{ids[1]}/dni", headers=h).json() == {"dni": None}
    assert c.get("/api/v1/clientas/99999/dni", headers=h).status_code == 404
    assert c.get(f"/api/v1/clientas/{ids[0]}/dni").status_code == 401


def test_borrar_conversacion_solo_admin_y_olvida_a_la_clienta(cliente_api, tmp_path):
    from app.nucleo.modelos import Conversacion, Tarea
    from app.store import Store
    _, n, c = cliente_api
    store = Store(str(tmp_path / "asistente.sqlite3"))
    tel = "34600111222"
    n.registrar_whatsapp(telefono=tel, sentido="entrante", autor="clienta", texto="Hola", id_externo="w1")
    n.olvidar_asistente = store.olvidar
    store.guardar(tel, [{"role": "user", "content": "Hola"}])
    store.elegir_ficha(tel, 7)
    store.anotar_mensaje_clienta(tel, "Hola")
    store.pasar_a_humano(tel)
    conv = c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"][0]["id"]
    with n.sesiones() as s:
        s.add(Tarea(tipo="contestar", titulo="Contestar", conversacion_id=conv))
        s.commit()
    crear(c)
    h = entrar(c)
    assert c.delete(f"/api/v1/conversaciones/{conv}", headers=h).status_code == 403
    assert c.delete(f"/api/v1/conversaciones/{conv}").status_code == 401
    assert store.historial(tel)
    r = c.delete(f"/api/v1/conversaciones/{conv}", headers=ADMIN)
    assert r.status_code == 200 and r.json() == {"ok": True, "mensajes": 1, "asistente_borrado": True}
    assert store.historial(tel) == [] and store.ficha_elegida(tel) is None and not store.en_manos_humanas(tel)
    assert c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"] == []
    with n.sesiones() as s:
        assert s.query(Mensaje).count() == 0 and s.query(Tarea).count() == 0 and s.query(Conversacion).count() == 0
    assert c.delete(f"/api/v1/conversaciones/{conv}", headers=ADMIN).status_code == 404
    # Si vuelve a escribir, empieza una conversación nueva
    n.registrar_whatsapp(telefono=tel, sentido="entrante", autor="clienta", texto="Hola otra vez", id_externo="w2")
    assert len(c.get("/api/v1/bandeja", headers=ADMIN).json()["conversaciones"]) == 1


def test_primera_clave_por_sms(cliente_api, monkeypatch):
    _, _, c = cliente_api
    monkeypatch.setenv("SMS_GATEWAY_USER", "u")
    monkeypatch.setenv("SMS_GATEWAY_PASSWORD", "p")
    mandados = []
    monkeypatch.setattr(equipo, "enviar_sms", lambda tel, texto: mandados.append((tel, texto)))
    equipo._codigos.clear()
    # Sin clave ni móvil no se puede crear
    r = c.post("/api/v1/usuarias", headers=ADMIN, json={"usuario": "ana", "nombre": "Ana"})
    assert r.status_code == 400
    r = c.post("/api/v1/usuarias", headers=ADMIN, json={"usuario": "ana", "nombre": "Ana", "movil": "600 11 22 33"})
    assert r.status_code == 201 and r.json()["movil"] == "34600112233"
    # Una cuenta que no existe responde igual y no manda nada
    assert c.post("/api/v1/acceso/codigo", json={"usuario": "nadie"}).json()["ok"] is True
    assert mandados == []
    # Pide el código con su usuario
    assert c.post("/api/v1/acceso/codigo", json={"usuario": "ANA"}).status_code == 200
    assert mandados[0][0] == "34600112233"
    assert c.post("/api/v1/acceso/codigo", json={"usuario": "ana"}).status_code == 429  # muy seguido
    codigo = mandados[0][1].split(" es ")[1].split(".")[0]
    nueva = {"usuario": "ana", "clave": "mi-clave-nueva"}
    assert c.post("/api/v1/acceso/clave", json={**nueva, "codigo": "000000" if codigo != "000000" else "111111"}).status_code == 400
    r = c.post("/api/v1/acceso/clave", json={**nueva, "codigo": codigo})
    assert r.status_code == 200
    assert c.get("/api/v1/yo", headers={"Authorization": f"Bearer {r.json()['pase']}"}).status_code == 200
    entrar(c, "ana", "mi-clave-nueva")
    assert c.post("/api/v1/acceso/clave", json={**nueva, "codigo": codigo}).status_code == 400  # de un solo uso


def test_cuentas_desde_profesionales(cliente_api):
    _, n, c = cliente_api
    from app.nucleo.modelos import Profesional
    with n.sesiones() as s:
        s.add(Profesional(nombre="Lucía Pérez", activa=True))
        s.commit()
    r = c.post("/api/v1/usuarias/desde-profesionales", headers=ADMIN, json={}).json()
    assert r["creadas"] is False and any(x["usuario"] == "lucia" for x in r["cuentas"])
    assert c.get("/api/v1/usuarias", headers=ADMIN).json() == []
    c.post("/api/v1/usuarias/desde-profesionales", headers=ADMIN, json={"crear": True})
    assert any(u["usuario"] == "lucia" and u["rol"] == "empleada" for u in c.get("/api/v1/usuarias", headers=ADMIN).json())
    assert c.post("/api/v1/usuarias/desde-profesionales", headers=ADMIN, json={}).json()["cuentas"] == []


def test_resumen_de_llamada(cliente_api, monkeypatch):
    """Una llamada grabada se transcribe con Zadarma, Claude la resume y el resumen sale en el Chat."""
    import httpx
    from app.nucleo import llamadas_ia
    from app.nucleo.modelos import Llamada
    _, n, c = cliente_api
    monkeypatch.setenv("ZADARMA_API_SECRET", "zd-secreto")
    monkeypatch.setenv("ZADARMA_API_KEY", "zd-clave")
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="Hola", id_externo="w9")
    ok = {"event": "NOTIFY_END", "call_start": "2026-12-27 21:06:59", "pbx_call_id": "in_77", "caller_id": "34600111222",
          "called_did": "34854943025", "duration": "27", "disposition": "answered", "internal": "100",
          "is_recorded": "1", "call_id_with_rec": "1-123.45"}
    assert _aviso_zadarma(c, ok).status_code == 200
    peticiones = []

    def zadarma(request: httpx.Request) -> httpx.Response:
        peticiones.append((request.method, request.headers["Authorization"].split(":")[0]))
        if request.method == "PUT":
            return httpx.Response(200, json={"status": "success"})
        return httpx.Response(200, json={"status": "success", "recognitionStatus": "recognized",
                                         "phrases": [{"result": "quiero cita para cejas", "channel": 1},
                                                     {"result": "el martes a las cinco", "channel": 2}]})

    class Falso:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                assert "quiero cita para cejas" in kw["messages"][0]["content"]
                return type("R", (), {"content": [type("B", (), {"type": "text", "text": "Cita de cejas el martes a las 17:00."})()]})()

    cliente = httpx.Client(transport=httpx.MockTransport(zadarma))
    with n.sesiones() as s:
        assert llamadas_ia.procesar(s, cliente, Falso()) == 0   # primera pasada: solo la pide
        assert llamadas_ia.procesar(s, cliente, Falso()) == 1   # segunda: ya está transcrita
        assert llamadas_ia.procesar(s, cliente, Falso()) == 0   # y no se repite
        ll = s.query(Llamada).one()
        assert ll.proceso == "listo" and "cejas" in ll.resumen and "Voz 2: el martes" in ll.transcripcion
    assert peticiones == [("PUT", "zd-clave"), ("GET", "zd-clave")]
    lista = c.get("/api/v1/bandeja", headers=ADMIN, params={"canal": "llamadas"}).json()["conversaciones"]
    assert len(lista) == 1 and {h["canal"] for h in lista[0]["hermanas"]} == {"telefono", "whatsapp"}  # una sola conversación
    wa = next(v["id"] for v in lista if v["canal"] == "whatsapp")
    textos = [m["texto"] for m in c.get(f"/api/v1/conversaciones/{wa}/mensajes", headers=ADMIN).json()]
    assert any(t.startswith("📞 Llamada entrante · 0:27") and "cejas" in t for t in textos)


def test_firma_api_zadarma():
    from app.nucleo.llamadas_ia import firmar
    # Los parámetros se ordenan antes de firmar, así que el orden en que se pasen no cambia la firma
    assert firmar("a", "/v1/x/", {"b": "2", "a": "1"}) == firmar("a", "/v1/x/", {"a": "1", "b": "2"})


def test_ajustes_y_resumen_de_llamadas(cliente_api):
    """Configuración › Llamadas: ajustes, teléfonos VIP, estado de cada llamada y aviso si insisten."""
    from app.nucleo import ajustes_llamadas
    from app.nucleo.comunicacion import registrar_llamada
    from app.nucleo.modelos import Tarea
    _, n, c = cliente_api
    r = c.get("/api/v1/llamadas/ajustes", headers=ADMIN)
    assert r.json()["ia_activa"] is True and r.json()["tonos_antes_ia"] == 4 and r.json()["vip"] == []
    assert c.put("/api/v1/llamadas/ajustes", headers=ADMIN, json={"ia_activa": False, "tonos_antes_ia": 5}).json()["tonos_antes_ia"] == 5
    assert c.put("/api/v1/llamadas/ajustes", headers=ADMIN, json={"ia_activa": True, "tonos_antes_ia": 0}).status_code == 422
    v = c.post("/api/v1/llamadas/vip", headers=ADMIN, json={"telefono": "600 11 12 22", "nombre": "Proveedor"})
    assert v.status_code == 201 and v.json()["telefono"] == "34600111222"
    with n.sesiones() as s:
        assert ajustes_llamadas.es_vip(s, "+34600111222") and not ajustes_llamadas.es_vip(s, "34699999999")
        for minutos in (30, 20, 10):  # tres perdidas seguidas del mismo número
            registrar_llamada(s, telefono="34655000111", sentido="entrante", estado="perdida",
                              inicio=ahora() - timedelta(minutes=minutos))
        s.commit()
        titulos = [t.titulo for t in s.query(Tarea).all()]
    assert len(titulos) == 1 and "3 veces seguidas" in titulos[0]
    res = c.get("/api/v1/llamadas/resumen", headers=ADMIN).json()
    assert res["entrantes"] == 3 and res["perdidas"] == 3 and res["pendientes"] == 1
    assert {x["estado"] for x in res["llamadas"]} == {"pendiente"}
    assert c.delete(f"/api/v1/llamadas/vip/{v.json()['id']}", headers=ADMIN).status_code == 200
    assert c.get("/api/v1/llamadas/ajustes", headers=ADMIN).json()["vip"] == []


def test_avisos_de_tareas_y_producto_estrella(cliente_api):
    """Configuración › Tareas: lo que le toca a cada empleada hoy y marcar como hecha."""
    from datetime import timedelta
    from app.nucleo.avisos_empleada import hoy
    from app.nucleo.modelos import Profesional, Usuaria
    _, n, c = cliente_api
    with n.sesiones() as s:
        ana, bea = Profesional(nombre="Ana"), Profesional(nombre="Bea")
        s.add_all([ana, bea])
        s.commit()
        ana_id, bea_id = ana.id, bea.id
    crear(c, "ana")
    crear(c, "bea")
    with n.sesiones() as s:
        for usuario, pid in (("ana", ana_id), ("bea", bea_id)):
            s.query(Usuaria).filter_by(usuario=usuario).one().profesional_id = pid
        s.commit()
    ha, hb = entrar(c, "ana"), entrar(c, "bea")
    assert c.post("/api/v1/avisos-equipo", headers=ha, json={"tipo": "tarea", "titulo": "x"}).status_code == 403
    todas = c.post("/api/v1/avisos-equipo", headers=ADMIN, json={"tipo": "tarea", "titulo": "Reponer toallas"}).json()
    c.post("/api/v1/avisos-equipo", headers=ADMIN, json={"tipo": "estrella", "titulo": "Crema solar", "detalle": "Ofrecer tras UVA",
                                                         "profesionales": [ana_id]})
    c.post("/api/v1/avisos-equipo", headers=ADMIN, json={"tipo": "tarea", "titulo": "De ayer", "hasta": (hoy() - timedelta(days=1)).isoformat()})
    c.post("/api/v1/avisos-equipo", headers=ADMIN, json={"tipo": "tarea", "titulo": "Otro día", "dias_semana": [(hoy().weekday() + 1) % 7]})
    assert c.post("/api/v1/avisos-equipo", headers=ADMIN, json={"tipo": "tarea", "titulo": "x", "dias_semana": [9]}).status_code == 400
    a, b = c.get("/api/v1/mis-avisos", headers=ha).json(), c.get("/api/v1/mis-avisos", headers=hb).json()
    assert [t["titulo"] for t in a["tareas"]] == ["Reponer toallas"] and [e["titulo"] for e in a["estrella"]] == ["Crema solar"]
    assert b["estrella"] == [] and len(b["tareas"]) == 1
    assert c.get("/api/v1/mis-avisos", headers=ADMIN).json()["tareas"] == []
    assert c.post(f"/api/v1/mis-avisos/{todas['id']}/hecha", headers=ha, json={}).json()["hecha"] is True
    assert c.get("/api/v1/mis-avisos", headers=ha).json()["tareas"][0]["hecha"] is True
    assert c.get("/api/v1/mis-avisos", headers=hb).json()["tareas"][0]["hecha"] is False
    assert c.get("/api/v1/avisos-equipo/hechas", headers=ADMIN).json() == [{"aviso_id": todas["id"], "profesional": "Ana"}]
    sem = c.get("/api/v1/avisos-equipo/semana", headers=ADMIN).json()
    por = {p["nombre"]: p["dias"][hoy().weekday()] for p in sem["personas"]}
    assert [x["titulo"] for x in por["Ana"]] == ["Crema solar", "Reponer toallas"] and por["Ana"][1]["hecha"] is True
    assert [x["titulo"] for x in por["Bea"]] == ["Reponer toallas"] and por["Bea"][0]["hecha"] is False
    assert c.get("/api/v1/avisos-equipo/semana", headers=ha).status_code == 403
    assert c.post(f"/api/v1/mis-avisos/{todas['id']}/hecha", headers=ha, json={"hecha": False}).json()["hecha"] is False
    assert c.delete(f"/api/v1/avisos-equipo/{todas['id']}", headers=ADMIN).status_code == 200


def test_estado_de_entrega_solo_sube(cliente_api):
    _, n, c = cliente_api
    crear(c, rol="recepcion")
    h = entrar(c)
    n.registrar_whatsapp(telefono="34600111222", sentido="saliente", autor="asistente", texto="Hola", id_externo="wamid.s")
    conv = c.get("/api/v1/bandeja", headers=h).json()["conversaciones"][0]
    url = f"/api/v1/conversaciones/{conv['id']}/mensajes"
    for st, esperado in (("sent", "enviado"), ("read", "leido"), ("delivered", "leido")):
        n.actualizar_estado_mensaje("wamid.s", st)
        assert c.get(url, headers=h).json()[0]["estado"] == esperado


def test_repetir_tareas_por_semanas():
    """Repetir como en Horarios: N semanas desde la de «desde», o solo las semanas nº elegidas."""
    from datetime import date, timedelta
    from app.nucleo.avisos_empleada import aplica
    from app.nucleo.modelos import AvisoEmpleada
    lunes = date(2027, 1, 4)  # semana ISO 1
    a = AvisoEmpleada(activo=True, profesionales=[], dias_semana=[], desde=date(2027, 1, 6), semanas=2, numeros_semana=[])
    assert aplica(a, 1, date(2027, 1, 6)) and aplica(a, 1, date(2027, 1, 17)) and not aplica(a, 1, date(2027, 1, 18))
    assert not aplica(a, 1, date(2027, 1, 5))  # antes de «desde»
    b = AvisoEmpleada(activo=True, profesionales=[], dias_semana=[], desde=lunes, semanas=None, numeros_semana=[3, 5])
    assert [aplica(b, 1, lunes + timedelta(weeks=i)) for i in range(6)] == [True, False, True, False, True, False]
    assert aplica(AvisoEmpleada(activo=True, profesionales=[], dias_semana=[], desde=lunes, semanas=None, numeros_semana=[]), 1, date(2028, 1, 1))


def test_menu_de_mensaje(cliente_api):
    """Menú de botón derecho: citar, reaccionar, destacar, editar y borrar (editar/borrar solo en OlivIA)."""
    _, n, c = cliente_api
    crear(c, rol="recepcion")
    h = entrar(c)
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="¿Hay hueco?",
                         id_externo="wamid.entrante")
    conv = c.get("/api/v1/bandeja", headers=h).json()["conversaciones"][0]
    lista = f"/api/v1/conversaciones/{conv['id']}/mensajes"
    entrante = c.get(lista, headers=h).json()[0]
    assert entrante["con_wamid"] is True

    enviados, reacciones = [], []
    n.enviar_whatsapp = lambda tel, txt, responde_a=None: enviados.append((tel, txt, responde_a)) or "wamid.salida"
    n.reaccionar_whatsapp = lambda tel, wamid, emoji: reacciones.append((tel, wamid, emoji))
    # Responder citando: sale con el wamid del mensaje citado y la burbuja enseña la cita
    r = c.post(f"/api/v1/conversaciones/{conv['id']}/responder", headers=h,
               json={"texto": "Sí, a las 17:00", "citado_id": entrante["id"]})
    assert r.status_code == 200
    assert enviados == [("34600111222", "Sí, a las 17:00", "wamid.entrante")]
    salida = c.get(lista, headers=h).json()[-1]
    assert salida["citado"]["texto"] == "¿Hay hueco?"

    # Reaccionar (se manda a WhatsApp) y quitar
    r = c.post(f"/api/v1/mensajes/{entrante['id']}/reaccion", headers=h, json={"emoji": "👍"}).json()
    assert r["enviada"] is True and reacciones == [("34600111222", "wamid.entrante", "👍")]
    assert c.get(lista, headers=h).json()[0]["reaccion"] == "👍"
    n.reaccionar_whatsapp = lambda *a: (_ for _ in ()).throw(RuntimeError("Meta"))
    r = c.post(f"/api/v1/mensajes/{entrante['id']}/reaccion", headers=h, json={"emoji": ""}).json()
    assert r["enviada"] is False and "OlivIA" in r["aviso"]

    # Destacar y editar (solo mensajes del equipo/OlivIA)
    assert c.patch(f"/api/v1/mensajes/{entrante['id']}", headers=h, json={"destacado": True}).status_code == 200
    assert c.patch(f"/api/v1/mensajes/{entrante['id']}", headers=h, json={"texto": "x"}).status_code == 400
    assert c.patch(f"/api/v1/mensajes/{salida['id']}", headers=h, json={"texto": "A las 17:30"}).status_code == 200
    m = c.get(lista, headers=h).json()
    assert m[0]["destacado"] is True and m[-1]["texto"] == "A las 17:30" and m[-1]["editado"] is True

    # Borrar: solo administración; desaparece del chat y no vuelve con un reenvío de Meta
    assert c.delete(f"/api/v1/mensajes/{entrante['id']}", headers=h).status_code == 403
    assert c.delete(f"/api/v1/mensajes/{entrante['id']}", headers=ADMIN).status_code == 200
    assert [x["id"] for x in c.get(lista, headers=h).json()] == [salida["id"]]
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="¿Hay hueco?",
                         id_externo="wamid.entrante")
    assert len(c.get(lista, headers=h).json()) == 1
