from datetime import date, datetime, time, timezone
from decimal import Decimal

from app.nucleo.modelos import Cita, Clienta, Venta
from tests.test_equipo import ADMIN
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401


def _fichas(n, *datos):
    with n.sesiones() as s:
        filas = [Clienta(**d) for d in datos]
        s.add_all(filas)
        s.commit()
        return [f.id for f in filas]


def _propuestas(c, nivel=None):
    r = c.get("/api/v1/duplicados", headers=ADMIN, params={"nivel": nivel} if nivel else {})
    assert r.status_code == 200, r.text
    return r.json()


def test_reglas_de_emparejado(cliente_api):
    _, n, c = cliente_api
    e1, e2, lucy, lucia, madre, hija, solo1, solo2 = _fichas(
        n,
        dict(nombre="Eva", apellido1="Ruiz", email="eva@x.es", movil_normalizado="34600000001"),
        dict(nombre="Eva", apellido1="Ruiz", email="EVA@x.es", movil_normalizado="34600000002"),
        dict(nombre="Lucy", apellido1="Gil", fecha_nacimiento=date(1990, 1, 1), movil_normalizado="34611111111"),
        dict(nombre="Lucía", apellido1="Gil", fecha_nacimiento=date(1990, 1, 1), movil_normalizado="34622222222"),
        dict(nombre="Marta", apellido1="Sanz", apellido2="Gil", fecha_nacimiento=date(1975, 5, 5),
             movil_normalizado="34633333333"),
        dict(nombre="Lola", apellido1="Pérez", apellido2="Sanz", fecha_nacimiento=date(2003, 2, 2),
             movil_normalizado="34633333333"),
        dict(nombre="Ana", apellido1="Mora"), dict(nombre="Ana", apellido1="Mora"))
    r = _propuestas(c)
    pares = {(p["a"]["id"], p["b"]["id"]): p for p in r["propuestas"]}
    # Mismo email y nombre: fuerte. Nunca solo el nombre: Ana/Ana sin más datos no se propone.
    assert pares[(e1, e2)]["nivel"] == "fuerte"
    assert (solo1, solo2) not in pares
    # Lucy y Lucía, aunque nazcan el mismo día, no se unen
    assert (lucy, lucia) not in pares
    # Teléfono compartido = vínculo, nunca unión, con la sugerencia de madre/hija por edad
    p = pares[(madre, hija)]
    assert p["nivel"] == "vinculo" and p["parentesco"]["tipo"] == "progenitor"
    assert p["parentesco"]["mayor_id"] == madre and p["parentesco"]["menor_id"] == hija


def test_nacimiento_igual_y_mismo_nombre_es_fuerte_y_hermanos_o_pareja(cliente_api):
    _, n, c = cliente_api
    a, b, h1, h2, p1, p2 = _fichas(
        n,
        dict(nombre="Rosa", apellido1="Gil", fecha_nacimiento=date(1980, 3, 3)),
        dict(nombre="Rosa", apellido1="Gil", fecha_nacimiento=date(1980, 3, 3)),
        dict(nombre="Ana", apellido1="Ruiz", apellido2="Soto", fecha_nacimiento=date(1990, 1, 1),
             movil_normalizado="34644444444"),
        dict(nombre="Pablo", apellido1="Ruiz", apellido2="Soto", fecha_nacimiento=date(1992, 1, 1),
             movil_normalizado="34644444444"),
        dict(nombre="Ana", apellido1="Ruiz", apellido2="Soto", fecha_nacimiento=date(1990, 1, 1),
             movil_normalizado="34655555555"),
        dict(nombre="Luis", apellido1="Vega", apellido2="Lara", fecha_nacimiento=date(1989, 1, 1),
             movil_normalizado="34655555555"))
    pares = {(p["a"]["id"], p["b"]["id"]): p for p in _propuestas(c)["propuestas"]}
    assert pares[(a, b)]["nivel"] == "fuerte"
    assert pares[(h1, h2)]["parentesco"]["tipo"] == "hermano"
    assert pares[(p1, p2)]["parentesco"]["tipo"] == "pareja"


def test_unir_mueve_historial_conserva_originales_y_se_deshace(cliente_api):
    _, n, c = cliente_api
    uno, dos = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="eva@x.es"),
                       dict(nombre="Eva", apellido1="Ruiz", email="eva@x.es", movil="600111222",
                            movil_normalizado="34600111222", dni_cifrado="secreto"))
    with n.sesiones() as s:
        s.add(Cita(fecha=date(2026, 1, 5), hora_inicio=time(10), clienta_id=dos))
        s.add(Venta(ticket="T1", fecha=datetime(2026, 1, 5, 11, tzinfo=timezone.utc), clienta_id=dos, total=Decimal("10")))
        s.add(Cita(fecha=date(2026, 1, 6), hora_inicio=time(10), clienta_id=uno))
        s.commit()
    r = c.post("/api/v1/duplicados/unir", headers=ADMIN, json={"principal_id": uno, "absorbida_id": dos})
    assert r.status_code == 201, r.text
    union = r.json()["union_id"]
    with n.sesiones() as s:
        assert {x.clienta_id for x in s.query(Cita)} == {uno}
        assert s.query(Venta).one().clienta_id == uno
        u, d = s.get(Clienta, uno), s.get(Clienta, dos)
        assert u.movil == "+34600111222" and u.dni_cifrado == "secreto"  # se rellenó lo que faltaba
        assert d.unida_a_id == uno and d.movil == "600111222"  # la absorbida conserva sus datos
    # La ficha unida desaparece del listado y de las propuestas
    assert [f["id"] for f in c.get("/api/v1/clientas-lista", headers=ADMIN, params={"activa": ""}).json()["clientas"]
            if f["id"] in (uno, dos)] == [uno]
    assert c.post("/api/v1/duplicados/unir", headers=ADMIN,
                  json={"principal_id": uno, "absorbida_id": dos}).status_code == 409
    # Deshacer lo devuelve todo
    assert c.post(f"/api/v1/duplicados/uniones/{union}/deshacer", headers=ADMIN).status_code == 200
    with n.sesiones() as s:
        assert s.query(Venta).one().clienta_id == dos
        assert sorted(x.clienta_id for x in s.query(Cita)) == [uno, dos]
        u, d = s.get(Clienta, uno), s.get(Clienta, dos)
        assert u.movil == "" and u.dni_cifrado is None and d.unida_a_id is None
    assert c.post(f"/api/v1/duplicados/uniones/{union}/deshacer", headers=ADMIN).status_code == 409


def test_no_es_la_misma_no_vuelve_a_salir(cliente_api):
    _, n, c = cliente_api
    a, b = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es"),
                   dict(nombre="Eva", apellido1="Ruiz", email="e@x.es"))
    assert _propuestas(c)["total"] == 1
    assert c.post("/api/v1/duplicados/no-es-la-misma", headers=ADMIN, json={"a_id": b, "b_id": a}).status_code == 201
    assert _propuestas(c)["total"] == 0


def test_vinculos_con_inverso_y_sin_duplicar(cliente_api):
    _, n, c = cliente_api
    madre, hija = _fichas(n, dict(nombre="Marta", apellido1="Sanz"), dict(nombre="Lola", apellido1="Pérez"))
    r = c.post(f"/api/v1/clientas/{hija}/vinculos", headers=ADMIN, json={"otra_id": madre, "tipo": "hijo"})
    assert r.status_code == 201, r.text
    de_madre = c.get(f"/api/v1/clientas/{madre}/vinculos", headers=ADMIN).json()["vinculos"]
    de_hija = c.get(f"/api/v1/clientas/{hija}/vinculos", headers=ADMIN).json()["vinculos"]
    assert de_madre[0]["tipo"] == "hijo" and de_madre[0]["otra_id"] == hija
    assert de_hija[0]["tipo"] == "progenitor" and de_hija[0]["otra_id"] == madre
    assert c.post(f"/api/v1/clientas/{madre}/vinculos", headers=ADMIN,
                  json={"otra_id": hija, "tipo": "progenitor"}).status_code == 409
    assert c.post(f"/api/v1/clientas/{madre}/vinculos", headers=ADMIN,
                  json={"otra_id": madre, "tipo": "hermano"}).status_code == 400
    assert c.delete(f"/api/v1/vinculos/{de_hija[0]['id']}", headers=ADMIN).status_code == 204


def test_la_ia_no_recibe_telefono_email_dni_ni_salud(cliente_api):
    from app.nucleo.duplicados import datos_para_ia
    _, n, c = cliente_api
    a, b = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="secreto@x.es", movil="600999888",
                           movil_normalizado="34600999888", dni_cifrado="DNI-CIFRADO",
                           informacion_clinica_cifrada="CLINICA", condiciones_cifradas="SALUD"),
                   dict(nombre="Eva", apellido1="Ruiz", email="secreto@x.es", movil_normalizado="34600999888"))
    with n.sesiones() as s:
        texto = str(datos_para_ia(s, s.get(Clienta, a), s.get(Clienta, b)))
    for prohibido in ("secreto@x.es", "600999888", "DNI-CIFRADO", "CLINICA", "SALUD"):
        assert prohibido not in texto


def test_erratas_en_nombre_y_apellido_no_impiden_el_emparejado(cliente_api):
    _, n, c = cliente_api
    a, b, lucy, lucia = _fichas(
        n,
        dict(nombre="Esperanza", apellido1="Rodríguez", email="espe@x.es"),
        dict(nombre="Esperansa", apellido1="Rodriguez", email="espe@x.es"),
        dict(nombre="Lucy", apellido1="Gil", email="gil@x.es"), dict(nombre="Lucía", apellido1="Gil", email="gil@x.es"))
    pares = {(p["a"]["id"], p["b"]["id"]): p for p in _propuestas(c)["propuestas"]}
    assert pares[(a, b)]["nivel"] == "fuerte"
    assert pares[(lucy, lucia)]["nivel"] != "fuerte"  # nombres de pila distintos: nunca se igualan


def test_no_activas_no_salen_en_duplicados_familias_ni_busquedas(cliente_api):
    _, n, c = cliente_api
    reciente = date.today().isoformat()
    a, b, m = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_ultima_cita=reciente),
                      dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_ultima_cita="2021-03-01"),
                      dict(nombre="Marta", apellido1="Sanz", fecha_ultima_cita=reciente))
    # Eva (b) lleva años sin venir y gastó poco: no activa por la regla, no entra en duplicados
    assert _propuestas(c)["total"] == 0
    assert [x["id"] for x in c.get("/api/v1/clientas?q=Eva", headers=ADMIN).json()] == [a]
    assert [x["id"] for x in c.get("/api/v1/clientas?q=Eva&no_activas=true", headers=ADMIN).json()] == [b]


def test_boton_poner_no_activa_y_volver_a_activar(cliente_api):
    _, n, c = cliente_api
    reciente = date.today().isoformat()
    a, b, h = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_ultima_cita=reciente),
                      dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_ultima_cita=reciente),
                      dict(nombre="Lola", apellido1="Ruiz", fecha_ultima_cita=reciente))
    p = _propuestas(c)
    assert p["total"] == 1 and p["propuestas"][0]["a"]["ultima_visita"] == reciente
    assert c.post(f"/api/v1/clientas/{h}/vinculos", headers=ADMIN, json={"otra_id": a, "tipo": "familiar"}).status_code == 201
    assert len(c.get(f"/api/v1/clientas/{a}/vinculos", headers=ADMIN).json()["vinculos"]) == 1
    assert c.post(f"/api/v1/clientas/{b}/no-activa", headers=ADMIN).status_code == 200
    assert _propuestas(c)["total"] == 0
    assert c.get(f"/api/v1/clientas/{b}", headers=ADMIN).json()["clienta"]["activa"] is False
    # También sale de los parentescos
    assert c.post(f"/api/v1/clientas/{h}/no-activa", headers=ADMIN).status_code == 200
    assert c.get(f"/api/v1/clientas/{a}/vinculos", headers=ADMIN).json()["vinculos"] == []
    assert c.post(f"/api/v1/clientas/{b}/activa", headers=ADMIN).status_code == 200
    assert _propuestas(c)["total"] == 1


def test_email_en_muchas_fichas_no_cuenta_como_coincidencia(cliente_api):
    _, n, c = cliente_api
    _fichas(n, *[dict(nombre=nom, apellido1="Delgado", email="rita@x.es") for nom in ("Rita", "Ana", "Eva", "Lola")])
    # Cuatro fichas con el mismo correo: es un error de datos, no una coincidencia
    assert [p for p in _propuestas(c)["propuestas"] if "mismo email" in p["motivos"]] == []


def test_email_en_dos_fichas_sigue_siendo_coincidencia(cliente_api):
    _, n, c = cliente_api
    _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es"), dict(nombre="Eva", apellido1="Ruiz", email="e@x.es"))
    assert _propuestas(c)["total"] == 1


def test_principal_prefijado_es_la_de_la_ultima_visita_y_toma_lo_que_falta(cliente_api):
    _, n, c = cliente_api
    vieja, nueva = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_nacimiento=date(1990, 1, 2),
                                   fecha_ultima_cita="2025-05-01"),
                           dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_ultima_cita=date.today().isoformat()))
    p = _propuestas(c)["propuestas"][0]
    assert p["principal_sugerida"] == nueva
    assert c.post("/api/v1/duplicados/unir", headers=ADMIN, json={"principal_id": nueva, "absorbida_id": vieja}).status_code == 201
    with n.sesiones() as s:
        assert s.get(Clienta, nueva).fecha_nacimiento == date(1990, 1, 2)


def test_unir_con_telefonos_distintos_deja_el_otro_como_secundario_y_se_deshace(cliente_api):
    _, n, c = cliente_api
    reciente = date.today().isoformat()
    a, b = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", movil="600111222", movil_normalizado="34600111222",
                           fecha_ultima_cita=reciente),
                   dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", movil="655999888", movil_normalizado="34655999888",
                        fecha_ultima_cita="2025-01-01"))
    r = c.post("/api/v1/duplicados/unir", headers=ADMIN, json={"principal_id": a, "absorbida_id": b})
    assert r.status_code == 201, r.text
    with n.sesiones() as s:
        f = s.get(Clienta, a)
        assert f.movil == "+34600111222" and f.fijo == "+34655999888"
    c.post(f"/api/v1/duplicados/uniones/{r.json()['union_id']}/deshacer", headers=ADMIN)
    with n.sesiones() as s:
        assert s.get(Clienta, a).fijo == ""


def test_unir_mueve_tambien_las_clientas_de_flowww_y_se_deshace(cliente_api):
    from app.nucleo.modelos import FlowwwClienta
    _, n, c = cliente_api
    a, b = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es"), dict(nombre="Eva", apellido1="Ruiz", email="e@x.es"))
    with n.sesiones() as s:
        s.add(FlowwwClienta(id_flowww=900, nombre="Eva", apellido1="Ruiz", estado="vinculada", clienta_id=b))
        s.commit()
    r = c.post("/api/v1/duplicados/unir", headers=ADMIN, json={"principal_id": a, "absorbida_id": b})
    assert r.status_code == 201, r.text
    with n.sesiones() as s:
        assert s.get(FlowwwClienta, 900).clienta_id == a
    c.post(f"/api/v1/duplicados/uniones/{r.json()['union_id']}/deshacer", headers=ADMIN)
    with n.sesiones() as s:
        assert s.get(FlowwwClienta, 900).clienta_id == b


def test_unir_con_datos_editados_y_se_deshace(cliente_api):
    _, n, c = cliente_api
    reciente = date.today().isoformat()
    a, b = _fichas(n, dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", movil="600111222", fecha_ultima_cita=reciente),
                   dict(nombre="Eva", apellido1="Ruiz", email="e@x.es", fecha_nacimiento=date(1990, 1, 2),
                        fecha_ultima_cita="2025-01-01"))
    r = c.post("/api/v1/duplicados/unir", headers=ADMIN, json={"principal_id": a, "absorbida_id": b, "datos": {
        "nombre": "Evita", "apellido2": "Lara", "movil": "655000111", "email": "nuevo@x.es", "fecha_nacimiento": "1991-03-04"}})
    assert r.status_code == 201, r.text
    with n.sesiones() as s:
        f = s.get(Clienta, a)
        assert (f.nombre, f.apellido2, f.movil, f.email, f.fecha_nacimiento) == ("Evita", "Lara", "+34655000111", "nuevo@x.es", date(1991, 3, 4))
        assert f.movil_normalizado.endswith("655000111")
    assert c.post(f"/api/v1/duplicados/uniones/{r.json()['union_id']}/deshacer", headers=ADMIN).status_code == 200
    with n.sesiones() as s:
        f = s.get(Clienta, a)
        assert (f.nombre, f.apellido2, f.movil, f.email, f.fecha_nacimiento) == ("Eva", "", "600111222", "e@x.es", None)
    assert c.post("/api/v1/duplicados/unir", headers=ADMIN, json={"principal_id": a, "absorbida_id": b,
                                                                  "datos": {"email": "sin-arroba"}}).status_code == 400
