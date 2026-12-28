"""Pruebas del núcleo: copia de Koibox (solo lectura), bandeja y API. Sin red."""

from __future__ import annotations

import os
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text

from app.main import app
from app.nucleo.api import nucleo_actual
from app.nucleo.comunicacion import purgar_mensajes, registrar_llamada, registrar_mensaje
from app.nucleo.modelos import (Cita, Clienta, Conversacion, EstadoCita, Mensaje, PasoCombinado, Profesional,
                                Servicio, ServicioCombinado, Tarea, ahora)
from app.nucleo.nucleo import Nucleo
from app.nucleo.planificador import copia_larga_reciente, proxima_noche
from app.nucleo.sync import normalizar_movil

HOY = date.today()
MANANA = (HOY + timedelta(days=1)).isoformat()
BASE = "https://api.koibox.cloud/api"


def cita_koibox(i: int, cliente: int = 7) -> dict:
    return {"id": i, "fecha": MANANA, "hora_inicio": "10:00:00", "hora_fin": "10:45:00", "titulo": "Láser",
            "user": {"value": 16792, "text": "MARGA", "color": "#ff0000"},
            "cliente": {"value": cliente, "text": "Lucía García", "movil": "600111222"},
            "estado": {"id": 2, "nombre": "Pendiente"}, "precio": 60,
            "servicios": [{"id": 1, "nombre": "Láser piernas", "precio": "60.00", "duracion": "00:45:00",
                           "categoria": {"id": 3, "nombre": "Láser"}, "is_active": True}],
            "updated": "2026-12-17T10:00:00+01:00"}


class FakeKoibox:
    def __init__(self):
        self.peticiones: list[httpx.Request] = []
        self.citas = [cita_koibox(i) for i in range(100, 160)]  # 60 citas: dos páginas
        self.limitar_una_vez = True

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.peticiones.append(req)
        assert req.method == "GET", "El núcleo nunca escribe en Koibox"
        assert req.headers["X-Koibox-Key"] == "k" and req.headers["User-Agent"] == "selfie-nucleo/1.0"
        p, q = req.url.path, req.url.params
        if p == "/api/servicios/":
            return self.pagina([
                {"id": 1, "nombre": "Láser piernas", "precio": "60.00", "duracion": "00:45:00",
                 "categoria": {"id": 3, "nombre": "Láser"}, "is_active": True, "is_disponible_online": True,
                 "users": [{"value": 16792, "text": "MARGA"}, 16681]},
                {"id": 2, "nombre": "Incidencia", "precio": "0.00", "duracion": "00:15:00", "is_active": True}])
        if p == "/api/servicios-combinados/":
            return self.pagina([{"id": 40, "descripcion": "Color y corte", "is_active": True, "is_online": True,
                                 "items": [{"servicio": 1, "sort": 1, "tipo": "s"},
                                           {"servicio": None, "sort": 2, "duracion": "00:20:00", "tipo": "e"}]}])
        if p == "/api/recursos":
            return self.pagina([{"id": 9, "nombre": "Cabina 1", "capacidad": 1, "is_active": True}])
        if p == "/api/horarios/" and q.get("week__isnull") == "true":
            # Horario por defecto (sin año ni semana), como el de Lucía en Koibox
            return self.pagina([{"id": 900, "user": 16681, "year": None, "week": None,
                                 "jueves": [{"hora_inicio": "10:00:00", "hora_fin": "15:00:00"}]}])
        if p == "/api/horarios/":
            return self.pagina([{"id": 500 + int(q["week"]), "user": 16792, "year": q["year"], "week": q["week"],
                                 "lunes": [{"hora_inicio": "09:00:00", "hora_fin": "14:00:00"}]}])
        if p == "/api/bloqueos/":
            return self.pagina([{"id": 70, "user": 16792, "fecha": MANANA, "hora_inicio": "14:00:00",
                                 "hora_fin": "15:00:00", "titulo": "Comida"}])
        if p == "/api/agenda/":
            if self.limitar_una_vez:
                self.limitar_una_vez = False
                return httpx.Response(429, headers={"Retry-After": "0"})
            offset = int(q.get("offset", 0))
            trozo = self.citas[offset:offset + 50]
            siguiente = (f"{BASE}/agenda/?fecha__gte={q['fecha__gte']}&fecha__lte={q['fecha__lte']}"
                         f"&limit=50&offset={offset + 50}") if offset + 50 < len(self.citas) else None
            return httpx.Response(200, json={"count": len(self.citas), "next": siguiente, "results": trozo})
        if p.startswith("/api/agenda/"):
            return httpx.Response(200, json=cita_koibox(int(p.split("/")[3]), cliente=8))
        if p == "/api/clientes/":
            ids = [int(i) for i in q["id__in"].split(",")]
            return self.pagina([self.ficha(i) for i in ids])
        if p.startswith("/api/clientes/"):
            return httpx.Response(200, json=self.ficha(int(p.split("/")[3])))
        return httpx.Response(404, json={"detail": "no"})

    @staticmethod
    def ficha(i: int) -> dict:
        return {"id": i, "nombre": "Lucía", "apellido1": "García", "movil": "600 11 12 22" if i == 7 else "611000000",
                "email": "l@example.com", "dni": "12345678Z", "informacion_clinica": "Alergia X",
                "is_agree_notificaciones_sms": True, "total_citas_realizadas": 12, "importe_ventas": 540.5}

    @staticmethod
    def pagina(resultados: list[dict]) -> httpx.Response:
        return httpx.Response(200, json={"count": len(resultados), "next": None, "results": resultados})


def url_de_pruebas(tmp_path) -> str:
    """SQLite por defecto. Con NUCLEO_TEST_URL=postgresql+psycopg://... se prueba en Postgres
    (¡borra todo lo que haya en esa base de datos!)."""
    url = os.environ.get("NUCLEO_TEST_URL")
    if not url:
        return f"sqlite:///{tmp_path}/nucleo.sqlite3"
    with create_engine(url).begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    return url


@pytest.fixture
def entorno(tmp_path):
    fk = FakeKoibox()
    n = Nucleo(url_de_pruebas(tmp_path), koibox_api_key="k", pausa=0,
               http=httpx.Client(transport=httpx.MockTransport(fk.handler)),
               profesionales={"16792": "Marga", "16681": "Laura"}, api_token="t0k3n", webhook_secreto="s3cr3t")
    return fk, n


def test_migracion_crea_todas_las_tablas(entorno):
    _, n = entorno
    tablas = set(inspect(n.engine).get_table_names())
    assert {"citas", "clientas", "conversaciones", "mensajes", "llamadas", "tareas", "alembic_version"} <= tablas


def test_normalizar_movil():
    assert normalizar_movil("600 11 12 22") == "34600111222"
    assert normalizar_movil("+34 600111222") == "34600111222"
    assert normalizar_movil("0034600111222") == "34600111222"
    assert normalizar_movil("954424813") == "34954424813"


def test_copia_catalogo(entorno):
    fk, n = entorno
    n.sync.profesionales()
    n.sync.catalogo()
    with n.sesiones() as s:
        laser = s.scalar(select(Servicio).where(Servicio.koibox_id == 1))
        assert laser.duracion_min == 45 and float(laser.precio) == 60 and laser.online
        assert laser.categoria.nombre == "Láser"
        assert sorted(p.nombre for p in laser.profesionales) == ["Laura", "Marga"]
        combinado = s.scalar(select(ServicioCombinado))
        assert [(p.tipo, p.duracion_min) for p in combinado.pasos] == [("servicio", None), ("espera", 20)]
        assert s.scalar(select(PasoCombinado).where(PasoCombinado.tipo == "servicio")).servicio_id == laser.id
    assert all(r.method == "GET" for r in fk.peticiones)


def test_copia_citas_y_completa_fichas_sin_datos_de_salud(entorno):
    fk, n = entorno
    assert n.sync.citas(HOY, HOY + timedelta(days=14)) == 60
    agenda = [r for r in fk.peticiones if r.url.path == "/api/agenda/"]
    assert len(agenda) == 3  # 429 + dos páginas siguiendo "next"
    assert all(r.url.params["limit"] == "50" for r in agenda)
    with n.sesiones() as s:
        cita = s.scalar(select(Cita).where(Cita.koibox_id == 100))
        assert cita.hora_inicio.strftime("%H:%M") == "10:00" and cita.estado.nombre == "Pendiente"
        assert cita.profesional.nombre == "Marga" and cita.profesional.color == "#ff0000"
        assert [x.nombre for x in cita.servicios] == ["Láser piernas"]
        lucia = s.scalar(select(Clienta))
        assert lucia.ficha_leida_en is not None and lucia.movil_normalizado == "34600111222"
        assert lucia.total_citas_realizadas == 12
        assert lucia.dni_cifrado is None and lucia.informacion_clinica_cifrada is None  # sin clave
    # La ficha completa se pidió una sola vez, en grupo
    assert len([r for r in fk.peticiones if r.url.path == "/api/clientes/"]) == 1


def test_cita_que_desaparece_queda_marcada(entorno):
    fk, n = entorno
    n.sync.citas(HOY, HOY + timedelta(days=14))
    fk.citas = fk.citas[1:]
    n.sync.citas(HOY, HOY + timedelta(days=14))
    with n.sesiones() as s:
        assert s.scalar(select(Cita).where(Cita.koibox_id == 100)).borrada_en_koibox
        assert not s.scalar(select(Cita).where(Cita.koibox_id == 101)).borrada_en_koibox
        assert s.scalar(select(EstadoCita.nombre)) == "Pendiente"


def test_repaso_largo_solo_lee(entorno):
    fk, n = entorno
    fk.citas = fk.citas[:3]
    n.sync.repaso_largo()
    with n.sesiones() as s:
        assert s.scalar(select(Profesional).where(Profesional.koibox_id == 16792)).nombre == "Marga"
    assert fk.peticiones and all(r.method == "GET" for r in fk.peticiones)


def test_bandeja_mensajes_y_llamadas(entorno):
    _, n = entorno
    n.sync.citas(HOY, HOY + timedelta(days=1))
    with n.sesiones() as s:
        m = registrar_mensaje(s, canal="whatsapp", contacto="34600111222", sentido="entrante", autor="clienta",
                              texto="Hola", id_externo="wamid.1", nombre="Lu")
        assert m is not None
        assert registrar_mensaje(s, canal="whatsapp", contacto="34600111222", sentido="entrante",
                                 autor="clienta", texto="Hola", id_externo="wamid.1") is None
        conv = s.scalar(select(Conversacion))
        assert conv.clienta.nombre_completo == "Lucía García" and conv.no_leidos == 1
        # Dos perdidas: una sola tarea; luego una atendida la da por hecha
        registrar_llamada(s, telefono="600111222", sentido="entrante", estado="perdida", id_externo="c1")
        registrar_llamada(s, telefono="600111222", sentido="entrante", estado="perdida", id_externo="c2")
        tareas = s.scalars(select(Tarea)).all()
        assert len(tareas) == 1 and tareas[0].titulo == "Devolver llamada a Lucía García"
        registrar_llamada(s, telefono="+34600111222", sentido="saliente", estado="atendida", id_externo="c3")
        assert tareas[0].hecha_en is not None
        # Mensajes de más de 90 días se borran
        viejo = registrar_mensaje(s, canal="web", contacto="sesion-1", sentido="entrante", autor="clienta",
                                  texto="antiguo", cuando=ahora() - timedelta(days=91))
        s.commit()
        assert purgar_mensajes(s) == 1
        s.commit()
        assert s.get(Mensaje, viejo.id) is None


def test_registrar_whatsapp_nunca_rompe(entorno):
    _, n = entorno
    n.registrar_whatsapp(telefono="34600111222", sentido="raro", autor="clienta", texto="x")  # no lanza
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="Hola")
    with n.sesiones() as s:
        assert s.scalar(select(Mensaje.texto)) == "Hola"


@pytest.fixture
def cliente_api(entorno):
    fk, n = entorno
    app.dependency_overrides[nucleo_actual] = lambda: n
    yield fk, n, TestClient(app)
    app.dependency_overrides.clear()


def test_api_pide_token(cliente_api):
    _, _, c = cliente_api
    assert c.get("/api/v1/estado").status_code == 401
    assert c.get("/api/v1/estado", headers={"Authorization": "Bearer otro"}).status_code == 401
    r = c.get("/api/v1/estado", headers={"Authorization": "Bearer t0k3n"})
    assert r.status_code == 200 and r.json()["base_de_datos"] in ("sqlite", "postgresql")


def test_api_ficha_agenda_y_bandeja(cliente_api):
    _, n, c = cliente_api
    h = {"Authorization": "Bearer t0k3n"}
    n.sync.citas(HOY, HOY + timedelta(days=14))
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="¿Tenéis hueco?",
                         id_externo="wamid.9")
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=h).json()
    assert len(agenda) == 60 and agenda[0]["profesional"] == "Marga"
    encontrada = c.get("/api/v1/clientas", params={"q": "600111"}, headers=h).json()
    assert len(encontrada) == 1
    ficha = c.get(f"/api/v1/clientas/{encontrada[0]['id']}", headers=h).json()
    assert len(ficha["proximas_citas"]) == 10 and ficha["conversaciones"][0]["no_leidos"] == 1
    assert "dni" not in ficha["clienta"]
    bandeja = c.get("/api/v1/bandeja", headers=h).json()
    conv = bandeja["conversaciones"][0]
    assert conv["nombre"] == "Lucía García" and conv["ultimo_mensaje"]["texto"] == "¿Tenéis hueco?"
    assert c.post(f"/api/v1/conversaciones/{conv['id']}/leida", params={"cerrar": True}, headers=h).status_code == 200
    assert c.get("/api/v1/bandeja", headers=h).json()["conversaciones"] == []


def test_bandeja_une_whatsapp_llamadas_e_instagram_de_una_clienta(cliente_api):
    _, n, c = cliente_api
    h = {"Authorization": "Bearer t0k3n"}
    n.sync.citas(HOY, HOY + timedelta(days=14))
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="Hola por WA",
                         id_externo="wamid.a")
    with n.sesiones() as s:
        registrar_llamada(s, telefono="34600111222", sentido="entrante", estado="perdida")
        ig = registrar_mensaje(s, canal="instagram", contacto="ig:77", sentido="entrante", autor="clienta",
                               texto="Hola por IG", id_externo="ig.1")
        wa = s.scalar(select(Conversacion).where(Conversacion.canal == "whatsapp"))
        conv_ig = s.get(Conversacion, ig.conversacion_id)
        conv_ig.clienta_id = wa.clienta_id
        s.commit()
        ids_ig = conv_ig.id
    lista = c.get("/api/v1/bandeja", headers=h).json()["conversaciones"]
    assert len(lista) == 1 and lista[0]["canal"] == "whatsapp"
    assert {x["canal"] for x in lista[0]["hermanas"]} == {"whatsapp", "telefono", "instagram"}
    junto = c.get(f"/api/v1/conversaciones/{lista[0]['id']}/mensajes", params={"junto": True}, headers=h).json()
    assert {m["texto"] for m in junto} >= {"Hola por WA", "Hola por IG"} and {m["canal"] for m in junto} >= {"whatsapp", "instagram"}
    c.post(f"/api/v1/conversaciones/{lista[0]['id']}/leida", params={"cerrar": True}, headers=h)
    assert c.get("/api/v1/bandeja", headers=h).json()["conversaciones"] == []
    assert ids_ig
    with n.sesiones() as s:
        s.add(Tarea(tipo="devolver_llamada", titulo="Devolver llamada a Lucía", conversacion_id=lista[0]["id"]))
        s.commit()
        tid = s.scalar(select(Tarea.id))
    assert c.post(f"/api/v1/tareas/{tid}/hecha", headers=h).status_code == 200
    with n.sesiones() as s:
        assert s.get(Tarea, tid).responsable == "Administración"
        assert s.scalar(select(Mensaje).where(Mensaje.texto.like("✔ Devolver llamada%"))).usuaria == "Administración"


def test_aviso_de_koibox_relee_la_cita(cliente_api):
    fk, n, c = cliente_api
    assert c.post("/api/v1/koibox/aviso/malo/cita", json={"id": 321}).status_code == 404
    r = c.post("/api/v1/koibox/aviso/s3cr3t/cita", json={"id": 321, "titulo": "dato falso"})
    assert r.status_code == 200
    with n.sesiones() as s:
        cita = s.scalar(select(Cita).where(Cita.koibox_id == 321))
        assert cita.titulo == "Láser"  # leído de Koibox, no del cuerpo del aviso
        assert cita.clienta.ficha_leida_en is not None
    assert any(r.url.path == "/api/agenda/321/" for r in fk.peticiones)


def test_planificador(entorno):
    from datetime import datetime
    assert proxima_noche(datetime(2026, 12, 17, 2, 0)) == datetime(2026, 12, 17, 3, 30)
    assert proxima_noche(datetime(2026, 12, 17, 4, 0)) == datetime(2026, 12, 18, 3, 30)
    _, n = entorno
    assert not copia_larga_reciente(n)
    n.sync.catalogo()
    assert copia_larga_reciente(n)


def test_diagnostico_nucleo_solo_cifras(entorno, monkeypatch):
    import app.main as main
    _, n = entorno
    n.sync.citas(HOY, HOY + timedelta(days=1))
    monkeypatch.setattr(main, "nucleo_global", lambda: n)
    monkeypatch.setattr("app.nucleo.api.nucleo_global", lambda: n)
    r = TestClient(app).get("/diagnostico/nucleo", headers={"Authorization": "Bearer t0k3n"}).json()
    assert r["cuentas"]["citas"] == 60 and r["cuentas"]["clientas"] == 1
    assert "Lucía" not in str(r) and "600111222" not in str(r)


def test_un_fallo_no_para_el_repaso_largo(entorno):
    fk, n = entorno
    original = fk.handler

    def con_fallo(req):
        if req.url.path == "/api/recursos":
            return httpx.Response(200, text="<html>no</html>", headers={"content-type": "text/html"})
        return original(req)

    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(con_fallo))
    fk.citas = fk.citas[:3]
    n.sync.repaso_largo()
    with n.sesiones() as s:
        assert s.scalar(select(Servicio).where(Servicio.koibox_id == 1)) is not None
        assert s.scalar(select(Cita).where(Cita.koibox_id == 100)) is not None
        from app.nucleo.modelos import Sincronizacion
        fallo = s.scalar(select(Sincronizacion).where(Sincronizacion.tipo == "recursos"))
        assert not fallo.ok and "sin JSON" in fallo.error and "text/html" in fallo.error


def test_sigue_redirecciones(entorno):
    fk, n = entorno
    original = fk.handler

    def redirige(req):
        if req.url.path == "/api/recursos":
            return httpx.Response(301, headers={"Location": f"{BASE}/recursos/"})
        if req.url.path == "/api/recursos/":
            return original(httpx.Request("GET", f"{BASE}/recursos", headers=req.headers))
        return original(req)

    n.sync.lector._http = httpx.Client(transport=httpx.MockTransport(redirige), follow_redirects=True)
    n.sync.catalogo()
    with n.sesiones() as s:
        from app.nucleo.modelos import Recurso
        assert s.scalar(select(Recurso.nombre)) == "Cabina 1"


def test_revision_de_notas_solo_cuenta(entorno, monkeypatch):
    import app.main as main
    _, n = entorno
    assert n.sync.revisar_notas() is None  # sin clientas no hace nada
    n.sync.citas(HOY, HOY + timedelta(days=1))
    r = n.sync.revisar_notas()
    assert r["fichas"] == 1
    assert r["informacion_clinica"]["con_texto"] == 1
    assert r["informacion_clinica"]["con_palabras_salud"] == 1
    assert r["informacion_clinica"]["por_grupo"]["alergia"] == 1
    monkeypatch.setattr(main, "nucleo_global", lambda: n)
    monkeypatch.setattr("app.nucleo.api.nucleo_global", lambda: n)
    d = TestClient(app).get("/diagnostico/nucleo", headers={"Authorization": "Bearer t0k3n"}).json()
    assert d["revision_notas"]["fichas"] == 1
    assert "Alergia X" not in str(d) and "Lucía" not in str(d)


def test_revisar_texto():
    from app.nucleo.sync import revisar_texto
    assert revisar_texto("Está EMBARAZADA, toma Sintrom") == ["embarazo o lactancia", "medicacion"]
    assert revisar_texto("tinte 6.0 raíz, le gusta el agua tibia") == []


def test_datos_privados_cifrados(cliente_api):
    from app.nucleo.cifrado import Cifrador
    _, n, c = cliente_api
    n.sync.citas(HOY, HOY + timedelta(days=1))  # sin clave: no se copian
    with n.sesiones() as s:
        lucia = s.scalar(select(Clienta))
        assert lucia.informacion_clinica_cifrada is None and lucia.privados_leidos_en is None
    clave = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    n.sync.cifrador = clave
    assert n.sync.completar_privados() == 1
    assert n.sync.completar_privados() == 0  # ya están
    with n.sesiones() as s:
        lucia = s.scalar(select(Clienta))
        assert "Alergia" not in lucia.informacion_clinica_cifrada and "12345678Z" not in lucia.dni_cifrado
        assert clave.descifrar(lucia.informacion_clinica_cifrada) == "Alergia X"
        assert clave.descifrar(lucia.dni_cifrado) == "12345678Z"
    with pytest.raises(ValueError):
        Cifrador("otra-clave-distinta-de-pruebas-0000000").descifrar(lucia.dni_cifrado)
    ficha = c.get(f"/api/v1/clientas/{lucia.id}", headers={"Authorization": "Bearer t0k3n"}).json()
    assert "Alergia" not in str(ficha) and "12345678Z" not in str(ficha)


def test_ultimos_servicios_de_la_ultima_visita(entorno):
    from datetime import time

    from app.nucleo.modelos import Servicio
    _, n = entorno
    with n.sesiones() as s:
        c = Clienta(koibox_id=4242, nombre="Prueba")
        laser, unas, corte = (Servicio(koibox_id=901, nombre="Láser"), Servicio(koibox_id=902, nombre="Uñas"),
                              Servicio(koibox_id=903, nombre="Corte"))
        anulada = EstadoCita(koibox_id=5, nombre="Anulada por el usuario")
        s.add_all([c, laser, unas, corte, anulada])
        s.flush()
        hace = lambda d: HOY - timedelta(days=d)  # noqa: E731
        s.add_all([
            Cita(fecha=hace(40), hora_inicio=time(10), clienta_id=c.id, servicios=[corte]),
            Cita(fecha=hace(10), hora_inicio=time(10), clienta_id=c.id, servicios=[laser]),
            Cita(fecha=hace(10), hora_inicio=time(11), clienta_id=c.id, servicios=[unas, laser]),
            Cita(fecha=hace(3), hora_inicio=time(10), clienta_id=c.id, servicios=[corte], estado=anulada),
            Cita(fecha=HOY + timedelta(days=5), hora_inicio=time(10), clienta_id=c.id, servicios=[corte]),
        ])
        s.commit()
    assert n.ultimos_servicios(4242) == {"fecha": (HOY - timedelta(days=10)).isoformat(),
                                         "servicios": [{"id": 901, "nombre": "Láser"},
                                                       {"id": 902, "nombre": "Uñas"}]}
    assert n.ultimos_servicios(1) is None
    # con profesional en la visita, se devuelve para ofrecer «la de siempre»
    from app.nucleo.modelos import Cita as _Cita, Profesional
    with n.sesiones() as s:
        marga = Profesional(koibox_id=5, nombre="Marga")
        s.add(marga)
        s.flush()
        for cita in s.query(_Cita).filter(_Cita.fecha == HOY - timedelta(days=10)).all():
            cita.profesional_id = marga.id
        s.commit()
    assert n.ultimos_servicios(4242)["profesional"] == {"id": 5, "nombre": "Marga"}


def test_copia_horarios_incluye_el_de_por_defecto(entorno):
    """Quien solo tiene «Horario por defecto» en Koibox (sin año ni semana) también tiene turno en OlivIA."""
    from app.nucleo.modelos import Horario, Profesional
    fk, n = entorno
    n.sync.profesionales()
    n.sync.horarios(semanas=2, hoy=date(2026, 1, 5))
    pedidas = [dict(r.url.params) for r in fk.peticiones if r.url.path == "/api/horarios/"]
    assert {"year": "2026", "week": "02"} in [{k: v for k, v in q.items() if k in ("year", "week")} for q in pedidas]
    assert any(q.get("week__isnull") == "true" and q.get("year__isnull") == "true" for q in pedidas)
    with n.sesiones() as s:
        defecto = s.scalar(select(Horario).where(Horario.koibox_id == 900))
        laura = s.scalar(select(Profesional).where(Profesional.koibox_id == 16681))
        assert defecto.anio == "" and defecto.semana == "" and defecto.profesional_id == laura.id
        assert defecto.tramos["jueves"] == [["10:00", "15:00"]]


def test_alta_de_clienta_une_el_chat_de_whatsapp(entorno):
    _, n = entorno
    with n.sesiones() as s:
        registrar_mensaje(s, canal="whatsapp", contacto="34611000000", sentido="entrante", autor="clienta",
                          texto="Hola", nombre="Ana")
        s.commit()
        assert s.scalar(select(Conversacion)).clienta_id is None
    # Alta desde OlivIA (Koibox devuelve la ficha creada)
    assert n.alta_clienta({"id": 99, "nombre": "Ana", "apellido1": "Pérez", "movil": "611000000"})
    with n.sesiones() as s:
        conv = s.scalar(select(Conversacion))
        assert conv.clienta.nombre_completo == "Ana Pérez" and conv.clienta.koibox_id == 99
    assert n.fichas_de_telefono("34611000000")["fichas"][0]["koibox_id"] == 99


def test_alta_en_koibox_por_sync_une_el_chat(entorno):
    _, n = entorno
    with n.sesiones() as s:
        registrar_mensaje(s, canal="whatsapp", contacto="34622333444", sentido="entrante", autor="clienta", texto="Hola")
        s.commit()
    with n.sesiones() as s:
        n.sync.guardar_clienta(s, {"id": 55, "nombre": "Eva", "apellido1": "Ruiz", "movil": "622333444"})
        s.commit()
        assert s.scalar(select(Conversacion)).clienta.nombre_completo == "Eva Ruiz"


def test_ficha_de_instagram_no_crea_chat_de_whatsapp(entorno):
    """Con la clave «ig:<id>» el asistente pregunta por fichas: no debe nacer un chat vacío de WhatsApp con ese id."""
    _, n = entorno
    n.registrar_whatsapp(telefono="ig:17841400000000001", sentido="entrante", autor="clienta", texto="hola")
    assert n.fichas_de_telefono("ig:17841400000000001") == {"elegida": None, "fichas": []}
    assert n.elegir_ficha("ig:17841400000000001", 5) is False
    with n.sesiones() as s:
        canales = [(c.canal, c.contacto) for c in s.scalars(select(Conversacion))]
    assert canales == [("instagram", "17841400000000001")]


def test_instagram_se_une_a_la_ficha_por_el_movil_que_dice(entorno):
    _, n = entorno
    with n.sesiones() as s:
        s.add_all([Clienta(koibox_id=1, nombre="Ana", apellido1="Pérez", movil_normalizado="34611000000"),
                   Clienta(koibox_id=2, nombre="Luz", movil_normalizado="34622000000"),
                   Clienta(koibox_id=3, nombre="Eva", movil_normalizado="34622000000")])
        s.commit()
    n.registrar_whatsapp(telefono="ig:111", sentido="entrante", autor="clienta", texto="hola", nombre="ana_ig")
    n.registrar_whatsapp(telefono="ig:222", sentido="entrante", autor="clienta", texto="hola")
    n.registrar_whatsapp(telefono="ig:333", sentido="entrante", autor="clienta", texto="hola")
    assert n.vincular_instagram_por_movil("ig:111", "611 00 00 00") is True      # una ficha: se une
    assert n.vincular_instagram_por_movil("ig:222", "622000000") is False        # varias: no se adivina
    assert n.vincular_instagram_por_movil("ig:333", "699999999") is False        # ninguna
    assert n.vincular_instagram_por_movil("34611000000", "611000000") is False   # WhatsApp: no aplica
    with n.sesiones() as s:
        convs = {c.contacto: c for c in s.scalars(select(Conversacion))}
        assert convs["111"].clienta_id is not None and convs["111"].clienta_confirmada is False
        assert convs["222"].clienta_id is None and convs["333"].clienta_id is None
        avisos = [m.texto for m in s.scalars(select(Mensaje).where(Mensaje.autor == "sistema"))]
    assert len(avisos) == 3 and "no está verificado" in avisos[0]


def test_diagnosticos_con_datos_piden_administracion(entorno, monkeypatch):
    import app.main as main
    _, n = entorno
    monkeypatch.setattr(main, "nucleo_global", lambda: n)
    monkeypatch.setattr("app.nucleo.api.nucleo_global", lambda: n)
    c = TestClient(app)
    for ruta in ("nucleo", "estados", "waba", "plantillas", "envios", "instagram"):
        assert c.get(f"/diagnostico/{ruta}").status_code == 401
    assert c.get("/diagnostico").status_code == 200 and c.get("/salud").status_code == 200
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


def test_cabeceras_de_seguridad_y_ip_no_falsificable():
    from starlette.requests import Request

    from app.reservas import _ip
    r = TestClient(app).get("/salud")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    assert "max-age" in r.headers["Strict-Transport-Security"]

    def pet(cab):
        return Request({"type": "http", "headers": [(k.encode(), v.encode()) for k, v in cab.items()], "client": ("9.9.9.9", 1)})
    assert _ip(pet({"x-forwarded-for": "1.1.1.1, 2.2.2.2"})) == "2.2.2.2"
    assert _ip(pet({"x-real-ip": "3.3.3.3", "x-forwarded-for": "1.1.1.1"})) == "3.3.3.3"
