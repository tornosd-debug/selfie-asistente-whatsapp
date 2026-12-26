"""Consentimientos firmados y avisos de contraindicación (sin IA)."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.nucleo import equipo
from app.nucleo.cifrado import Cifrador
from app.nucleo.modelos import AccesoDatos, Clienta, FirmaConsentimiento, Mensaje, Servicio, ahora
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import HOY, MANANA, cliente_api, entorno  # noqa: F401 - fixtures

TEXTO = "Entiendo que el láser puede causar enrojecimiento temporal y acepto el tratamiento."
# PNG mínimo válido (1x1) repetido hasta pasar el tamaño mínimo que pide el servidor
PNG_1x1 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
FIRMA = "data:image/png;base64," + PNG_1x1


@pytest.fixture(autouse=True)
def sin_fallos():
    equipo._fallos.clear()


@pytest.fixture
def preparado(cliente_api):
    fk, n, c = cliente_api
    n.cifrador = n.sync.cifrador = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    n.sync.catalogo()
    n.sync.citas(HOY, HOY + timedelta(days=2))
    with n.sesiones() as s:
        laser = s.scalar(select(Servicio).where(Servicio.nombre == "Láser piernas")).id
        lucia = s.scalar(select(Clienta)).id
    return n, c, laser, lucia


def _firmar(c, url, **extra):
    token = url.rsplit("/", 1)[1]
    datos = {"nombre": "Lucía García", "firma_png": FIRMA + "A" * 300, "acepta": True, **extra}
    return c.post(f"/api/v1/firma/{token}", json=datos)


def test_plantilla_solo_admin_y_versiones(preparado):
    n, c, laser, _ = preparado
    crear(c)
    h = entrar(c)
    nueva = {"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser]}
    assert c.post("/api/v1/consentimientos", headers=h, json=nueva).status_code == 403
    p = c.post("/api/v1/consentimientos", headers=ADMIN, json=nueva).json()
    assert p["version"] == 1 and p["servicios"][0]["id"] == laser
    assert c.post("/api/v1/consentimientos", headers=ADMIN, json=nueva).status_code == 409
    assert c.post("/api/v1/consentimientos", headers=ADMIN,
                  json={**nueva, "nombre": "Otro", "servicio_ids": [99999]}).status_code == 400
    # Mismo texto: no cambia la versión. Texto nuevo: versión 2
    assert c.put(f"/api/v1/consentimientos/{p['id']}", headers=ADMIN, json={"texto": TEXTO}).json()["version"] == 1
    assert c.put(f"/api/v1/consentimientos/{p['id']}", headers=ADMIN,
                 json={"texto": TEXTO + " Versión revisada."}).json()["version"] == 2
    lista = c.get("/api/v1/consentimientos", headers=h).json()
    assert next(x for x in lista if x["nombre"] == "Láser diodo")["version"] == 2
    assert len(lista) == 20 and all(not x["servicios"] for x in lista if x["nombre"] != "Láser diodo")  # los 19 cargados, sin servicios
    leaxer = next(x for x in lista if "LEAXER" in x["nombre"])
    assert len(leaxer["casillas"]) == 4 and [k["obligatoria"] for k in leaxer["casillas"]] == [True, True, False, False]


def test_firma_por_enlace_quita_el_aviso_y_da_pdf(preparado):
    n, c, laser, lucia = preparado
    p = c.post("/api/v1/consentimientos", headers=ADMIN,
               json={"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser]}).json()
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=ADMIN).json()
    assert agenda[0]["avisos"] == {"consentimientos_pendientes": ["Láser diodo"], "contraindicaciones": []}
    salud = c.get(f"/api/v1/clientas/{lucia}/salud", headers=ADMIN).json()
    assert salud["consentimientos"][0]["necesario"] is True and salud["consentimientos"][0]["firmado"] is False

    sol = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN,
                 json={"plantilla_id": p["id"], "metodo": "enlace"}).json()
    assert "/firmar/" in sol["url"] and sol["enviado"] is False
    token = sol["url"].rsplit("/", 1)[1]
    pagina = c.get(f"/api/v1/firma/{token}").json()  # pública: sin cuenta
    assert pagina["texto"] == TEXTO and pagina["clienta"] == "Lucía" and "embarazo" in pagina["condiciones"]
    assert pagina["nombre_completo"] == "Lucía García" and "600" not in str(pagina)  # nombre para rellenar la firma; sin teléfono
    assert _firmar(c, sol["url"], acepta=False).status_code == 400
    assert _firmar(c, sol["url"], firma_png="no-es-una-imagen").status_code == 400
    assert _firmar(c, sol["url"], condiciones=["embarazo", "inventada"]).status_code == 200
    assert _firmar(c, sol["url"]).status_code == 410  # un solo uso
    assert c.get(f"/api/v1/firma/{token}").status_code == 410
    assert c.get(f"/firmar/{token}").status_code == 200  # la página se sirve igualmente

    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=ADMIN).json()
    assert agenda[0]["avisos"] is None
    salud = c.get(f"/api/v1/clientas/{lucia}/salud", headers=ADMIN).json()
    firma = salud["consentimientos"][0]["firma"]
    assert salud["consentimientos"][0]["firmado"] is True and salud["condiciones"] == ["embarazo"]
    r = c.get(f"/api/v1/firmas/{firma['id']}/pdf", headers=ADMIN)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert c.get(f"/api/v1/firmas/{firma['id']}/pdf").status_code == 401
    with n.sesiones() as s:
        f = s.scalar(select(FirmaConsentimiento))
        assert len(f.huella) == 64 and f.metodo == "enlace"
        assert "embarazo" not in (s.get(Clienta, lucia).condiciones_cifradas or "")  # cifradas

    # Texto nuevo: hay que volver a firmar
    c.put(f"/api/v1/consentimientos/{p['id']}", headers=ADMIN, json={"texto": TEXTO + " Cambio."})
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=ADMIN).json()
    assert agenda[0]["avisos"]["consentimientos_pendientes"] == ["Láser diodo"]


def test_enlace_caducado(preparado):
    n, c, laser, lucia = preparado
    p = c.post("/api/v1/consentimientos", headers=ADMIN,
               json={"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser]}).json()
    sol = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN,
                 json={"plantilla_id": p["id"], "metodo": "tablet"}).json()
    from app.nucleo.modelos import SolicitudFirma
    with n.sesiones() as s:
        s.scalar(select(SolicitudFirma)).caduca = ahora() - timedelta(minutes=1)
        s.commit()
    assert _firmar(c, sol["url"]).status_code == 410


def test_contraindicacion_y_permisos_de_salud(preparado):
    n, c, laser, lucia = preparado
    crear(c)
    h = entrar(c)
    assert c.put(f"/api/v1/servicios/{laser}/contraindicaciones", headers=h,
                 json={"claves": ["embarazo"]}).status_code == 403
    assert c.put(f"/api/v1/servicios/{laser}/contraindicaciones", headers=ADMIN,
                 json={"claves": ["inventada"]}).status_code == 400
    r = c.put(f"/api/v1/servicios/{laser}/contraindicaciones", headers=ADMIN,
              json={"claves": ["fotosensibilizantes", "embarazo"]})
    assert r.json()["contraindicaciones"] == ["embarazo", "fotosensibilizantes"]
    # Sin permiso de salud no ve ni cambia las casillas
    assert c.put(f"/api/v1/clientas/{lucia}/condiciones", headers=h, json={"claves": ["embarazo"]}).status_code == 403
    salud = c.get(f"/api/v1/clientas/{lucia}/salud", headers=h).json()
    assert "condiciones" not in salud and salud["puede_ver_salud"] is False
    assert c.put(f"/api/v1/clientas/{lucia}/condiciones", headers=ADMIN,
                 json={"claves": ["embarazo", "diabetes"]}).json()["condiciones"] == ["diabetes", "embarazo"]
    # La empleada ve el aviso en la agenda (solo la casilla que choca con el servicio)
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=h).json()
    assert agenda[0]["avisos"]["contraindicaciones"] == ["Embarazo o lactancia"] or \
        agenda[0]["avisos"]["contraindicaciones"][0].lower().startswith("embarazo")
    assert "iabetes" not in str(agenda[0]["avisos"])
    ficha = c.get(f"/api/v1/clientas/{lucia}", headers=h).json()
    assert ficha["proximas_citas"][0]["avisos"]["contraindicaciones"]
    with n.sesiones() as s:
        assert {a.que for a in s.scalars(select(AccesoDatos))} == {"cambio de casillas de salud"}


def test_mandar_enlace_por_whatsapp_solo_en_24h(preparado):
    n, c, laser, lucia = preparado
    enviados = []
    n.enviar_whatsapp = lambda tel, texto: enviados.append((tel, texto)) or "wamid.firma"
    p = c.post("/api/v1/consentimientos", headers=ADMIN,
               json={"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser]}).json()
    pedir = {"plantilla_id": p["id"], "metodo": "enlace", "enviar_whatsapp": True}
    assert c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN, json=pedir).status_code == 409
    n.registrar_whatsapp(telefono="34600111222", sentido="entrante", autor="clienta", texto="Hola", id_externo="w1")
    r = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN, json=pedir)
    assert r.status_code == 200 and r.json()["enviado"] is True
    assert enviados[0][0] == "34600111222" and r.json()["url"] in enviados[0][1]
    with n.sesiones() as s:
        m = s.scalar(select(Mensaje).where(Mensaje.sentido == "saliente"))
        assert m.autor == "equipo" and m.id_externo == "wamid.firma"


def test_casillas_de_salud_solo_si_un_servicio_las_pide(preparado):
    n, c, laser, lucia = preparado
    salud = c.get(f"/api/v1/clientas/{lucia}/salud", headers=ADMIN).json()
    assert salud["salud_necesaria"] is False and "condiciones" not in salud
    with n.sesiones() as s:
        assert s.scalar(select(AccesoDatos)) is None  # ni se descifran ni queda acceso
    # Su próxima cita lleva un servicio con consentimiento que pide las casillas
    c.post("/api/v1/consentimientos", headers=ADMIN,
           json={"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser], "pide_cuestionario": True})
    salud = c.get(f"/api/v1/clientas/{lucia}/salud", headers=ADMIN).json()
    assert salud["salud_necesaria"] is True and salud["condiciones"] == []


def test_casillas_obligatorias_y_fecha_automatica(preparado):
    n, c, laser, lucia = preparado
    casillas = [{"texto": "Autorizo el tratamiento de mis datos de salud.", "obligatoria": True},
                {"texto": "Conozco los riesgos.", "obligatoria": True},
                {"texto": "Autorizo fotos de seguimiento (opcional).", "obligatoria": False}]
    p = c.post("/api/v1/consentimientos", headers=ADMIN, json={
        "nombre": "Láser LXD", "texto": TEXTO, "servicio_ids": [laser], "casillas": casillas,
        "pide_cuestionario": False}).json()
    assert p["casillas"] == casillas
    assert c.post("/api/v1/consentimientos", headers=ADMIN,
                  json={"nombre": "Cinco", "texto": TEXTO, "casillas": casillas + casillas[:2]}).status_code == 422
    sol = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN, json={"plantilla_id": p["id"]}).json()
    token = sol["url"].rsplit("/", 1)[1]
    assert c.get(f"/api/v1/firma/{token}").json()["casillas"] == casillas
    # Falta una obligatoria, o una casilla que no existe: no se firma
    assert _firmar(c, sol["url"], casillas=[0]).status_code == 400
    assert _firmar(c, sol["url"], casillas=[0, 1, 7]).status_code == 400
    # Sin la opcional (fotos) sí se firma; la fecha la pone el servidor
    antes = ahora()
    assert _firmar(c, sol["url"], casillas=[0, 1]).status_code == 200
    with n.sesiones() as s:
        f = s.scalar(select(FirmaConsentimiento))
        assert f.casillas_marcadas == [0, 1] and f.firmada.replace(tzinfo=antes.tzinfo) >= antes.replace(microsecond=0)
        firma_id = f.id
    r = c.get(f"/api/v1/firmas/{firma_id}/pdf", headers=ADMIN)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    # Cambiar solo las casillas también pide firmar otra vez
    nuevo = c.put(f"/api/v1/consentimientos/{p['id']}", headers=ADMIN, json={"casillas": casillas[:2]}).json()
    assert nuevo["version"] == 2 and len(nuevo["casillas"]) == 2


def test_textos_semilla_cumplen_las_reglas():
    from app.nucleo.semilla_consentimientos import CONSENTIMIENTOS
    assert len(CONSENTIMIENTOS) == 18 and len({c["nombre"] for c in CONSENTIMIENTOS}) == 18
    for c in CONSENTIMIENTOS:
        assert len(c["nombre"]) <= 120 and "954 424 813" in c["texto"] and "☐" not in c["texto"]
        assert 1 <= len(c["casillas"]) <= 4
        assert sum(1 for x in c["casillas"] if not x["obligatoria"]) <= 2


def test_consentimiento_por_equipo_cubre_sus_servicios(preparado):
    from app.nucleo.modelos import Recurso
    n, c, laser, lucia = preparado
    with n.sesiones() as s:
        eq = Recurso(nombre="Láser LXD", capacidad=1)
        eq.servicios = [s.get(Servicio, laser)]
        s.add(eq)
        s.commit()
        eq_id = eq.id
    p = c.post("/api/v1/consentimientos", headers=ADMIN,
               json={"nombre": "Láser por equipo", "texto": TEXTO, "recurso_ids": [eq_id]}).json()
    assert p["recursos"] == [{"id": eq_id, "nombre": "Láser LXD"}] and p["servicios"] == []
    assert [x["id"] for x in p["servicios_de_equipos"]] == [laser]
    assert c.post("/api/v1/consentimientos", headers=ADMIN,
                  json={"nombre": "Otro", "texto": TEXTO, "recurso_ids": [99999]}).status_code == 400
    # El aviso sale por el equipo, sin asignar servicios a mano
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=ADMIN).json()
    assert agenda[0]["avisos"]["consentimientos_pendientes"] == ["Láser por equipo"]
    # Quitar el equipo quita el aviso; asignar solo equipos no cambia la versión del texto
    r = c.put(f"/api/v1/consentimientos/{p['id']}", headers=ADMIN, json={"recurso_ids": []}).json()
    assert r["recursos"] == [] and r["version"] == 1
    agenda = c.get("/api/v1/citas", params={"desde": MANANA}, headers=ADMIN).json()
    assert agenda[0]["avisos"] is None


def test_web_publica_se_sirve_en_la_raiz():
    from fastapi.testclient import TestClient

    from app.main import app
    c = TestClient(app)
    r = c.get("/")
    assert r.status_code == 200 and "Selfie Beauty" in r.text
    assert c.get("/tarifas/").status_code == 200
    assert c.get("/salud").status_code == 200  # la app sigue por delante de la web
    assert c.get("/no-existe-xyz/").status_code == 404


def test_firma_codigo_por_whatsapp_como_segunda_opcion(preparado, monkeypatch):
    from app import reservas
    from app.nucleo import salud
    n, c, laser, lucia = preparado
    crear(c)
    p = c.post("/api/v1/consentimientos", headers=ADMIN, json={"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser]}).json()
    with n.sesiones() as s:
        s.get(Clienta, lucia).movil_normalizado = "34600112233"
        s.commit()
    monkeypatch.setenv("SMS_GATEWAY_USER", "u")
    monkeypatch.setenv("SMS_GATEWAY_PASSWORD", "p")
    enviados = []

    class WA:
        def enviar_codigo(self, tel, plantilla, codigo):
            enviados.append((tel, plantilla, codigo))
    monkeypatch.setattr(reservas, "get_whatsapp", lambda: WA())
    salud._codigos_firma.clear()
    sol = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN, json={"plantilla_id": p["id"]}).json()
    token = sol["url"].rsplit("/", 1)[1]
    r = c.post(f"/api/v1/firma/{token}/codigo?canal=whatsapp")
    assert r.status_code == 200 and r.json()["canal"] == "whatsapp"
    assert enviados and enviados[0][0] == "34600112233"


def test_firma_por_enlace_pide_codigo_sms(preparado, monkeypatch):
    from app.nucleo import salud
    n, c, laser, lucia = preparado
    crear(c)
    p = c.post("/api/v1/consentimientos", headers=ADMIN, json={"nombre": "Láser diodo", "texto": TEXTO, "servicio_ids": [laser]}).json()
    with n.sesiones() as s:
        s.get(Clienta, lucia).movil_normalizado = "34600112233"
        s.commit()
    monkeypatch.setenv("SMS_GATEWAY_USER", "u")
    monkeypatch.setenv("SMS_GATEWAY_PASSWORD", "p")
    mandados = []
    monkeypatch.setattr(salud, "enviar_sms", lambda tel, texto: mandados.append((tel, texto)))
    salud._codigos_firma.clear()
    sol = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN, json={"plantilla_id": p["id"]}).json()
    token = sol["url"].rsplit("/", 1)[1]
    pagina = c.get(f"/api/v1/firma/{token}").json()
    assert pagina["pide_codigo"] is True and pagina["movil"].endswith("233") and "600112233" not in str(pagina)
    assert _firmar(c, sol["url"]).status_code == 400  # sin pedir código
    assert c.post(f"/api/v1/firma/{token}/codigo").status_code == 200
    assert c.post(f"/api/v1/firma/{token}/codigo").status_code == 429  # muy seguido
    assert mandados[0][0] == "34600112233"
    codigo = mandados[0][1].split(" es ")[1].split(".")[0]
    assert _firmar(c, sol["url"], codigo="000000" if codigo != "000000" else "111111").status_code == 400
    assert _firmar(c, sol["url"], codigo=codigo).status_code == 200
    assert _firmar(c, sol["url"], codigo=codigo).status_code == 410
    salud_c = c.get(f"/api/v1/clientas/{lucia}/salud", headers=ADMIN).json()
    firma = salud_c["consentimientos"][0]["firma"]
    with n.sesiones() as s:
        f = s.get(FirmaConsentimiento, firma["id"])
        assert f.sms_movil == "34600112233" and f.sms_verificado_en is not None
    assert c.get(f"/api/v1/firmas/{firma['id']}/pdf", headers=ADMIN).status_code == 200
    # En la tablet del centro no hace falta código
    sol2 = c.post(f"/api/v1/clientas/{lucia}/firmas/solicitud", headers=ADMIN,
                  json={"plantilla_id": p["id"], "metodo": "tablet"}).json()
    assert c.get(f"/api/v1/firma/{sol2['url'].rsplit('/', 1)[1]}").json()["pide_codigo"] is False
    assert _firmar(c, sol2["url"]).status_code == 200
