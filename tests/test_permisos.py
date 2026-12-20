"""Perfiles de usuario: qué puede abrir cada uno (la tabla está en app/nucleo/permisos.py)."""
import pytest

from app.nucleo import equipo
from app.nucleo.permisos import AREAS, PERFILES, areas_de, puede, ruta_permitida
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures


@pytest.fixture(autouse=True)
def sin_fallos():
    equipo._fallos.clear()


# (método, ruta, área que la protege)
RUTAS = [
    ("get", "/api/v1/bandeja", "bandeja"),
    ("get", "/api/v1/tickets", "tickets_ver"),
    ("get", "/api/v1/caja/dias", "caja_ver"),
    ("get", "/api/v1/marketing/resumen", "marketing"),
    ("get", "/api/v1/marketing/embudo", "marketing_gestion"),
    ("get", "/api/v1/estadisticas", "cifras"),
    ("get", "/api/v1/caja/beneficio", "cifras"),
    ("get", "/api/v1/facturas-proveedor", "documentos_ver"),
    ("get", "/api/v1/buzon", "documentos_ver"),
    ("get", "/api/v1/duplicados", "duplicados"),
    ("get", "/api/v1/clientas-lista/exportar", "clientas_exportar"),
    ("get", "/api/v1/banco/resumen", "banco_ver"),
    ("get", "/api/v1/caja/dias/exportar", "cifras"),
    ("get", "/api/v1/caja/gastos", "cifras"),
    ("put", "/api/v1/caja/gastos", "cifras_editar"),
]
# Solo el propietario
SOLO_PROPIETARIO = [("get", "/api/v1/usuarias"), ("get", "/api/v1/perfiles"),
                    ("get", "/api/v1/flowww/resumen"), ("post", "/api/v1/sync/todo")]
# Todo el equipo
DE_TODAS = [("get", "/api/v1/yo"), ("get", "/api/v1/estado"), ("get", "/api/v1/clientas-lista"), ("get", "/api/v1/profesionales")]
OPERATIVAS = DE_TODAS[1:]


def _estado(c, h, metodo, ruta):
    return getattr(c, metodo)(ruta, headers=h).status_code


def test_tabla_coherente():
    assert set(PERFILES) == {"admin", "encargada", "recepcion", "empleada", "fiscal", "marketing"}
    for p in PERFILES.values():
        assert p["areas"] <= set(AREAS)
    assert puede("admin", "cifras") and not puede("recepcion", "cifras") and not puede("empleada", "cobrar")
    assert areas_de("rol-raro") == set()  # un rol desconocido no tiene nada
    # La recepción cobra y contesta; no ve cifras ni documentos. La encargada lo ve todo salvo lo del propietario.
    assert {"bandeja", "cobrar", "caja"} <= areas_de("recepcion") and not {"cifras", "documentos", "devolver"} & areas_de("recepcion")
    assert areas_de("encargada") == set(AREAS)
    # La gestoría solo lee lo económico; marketing solo marketing: ninguno toca lo clínico ni escribe
    assert areas_de("fiscal") == {"documentos_ver", "banco_ver", "tickets_ver", "caja_ver", "cifras"}
    assert areas_de("marketing") == {"marketing", "marketing_gestion"}
    assert not ruta_permitida("fiscal", "/api/v1/clientas") and ruta_permitida("fiscal", "/api/v1/caja/dias")
    assert ruta_permitida("marketing", "/api/v1/marketing/instagram/reglas") and not ruta_permitida("marketing", "/api/v1/marketing2")
    assert ruta_permitida("recepcion", "/api/v1/cualquier")


@pytest.mark.parametrize("rol", ["encargada", "recepcion", "empleada", "fiscal", "marketing"])
def test_cada_perfil_solo_entra_en_lo_suyo(cliente_api, rol):
    _, _, c = cliente_api
    crear(c, usuario="u1", rol=rol)
    h = entrar(c, "u1")
    for metodo, ruta, area in RUTAS:
        estado = _estado(c, h, metodo, ruta)
        if puede(rol, area) and ruta_permitida(rol, ruta):
            assert estado != 403, (rol, ruta)
        else:
            assert estado == 403, (rol, ruta, estado)
    for metodo, ruta in SOLO_PROPIETARIO:
        assert _estado(c, h, metodo, ruta) == 403, (rol, ruta)
    assert _estado(c, h, "get", "/api/v1/yo") == 200
    for metodo, ruta in OPERATIVAS:
        # fiscal y marketing no ven agenda ni clientas ni datos clínicos, aunque la ruta no pida área
        assert _estado(c, h, metodo, ruta) == (200 if puede(rol, "operativa") else 403), (rol, ruta)
    if rol in ("fiscal", "marketing"):
        for metodo, ruta in (("get", "/api/v1/clientas"), ("get", "/api/v1/conversaciones/1/mensajes"),
                             ("post", "/api/v1/consultas"), ("get", "/api/v1/personal"), ("post", "/api/v1/buscador")):
            assert _estado(c, h, metodo, ruta) == 403, (rol, ruta)


def test_propietario_entra_en_todo(cliente_api):
    _, _, c = cliente_api
    for metodo, ruta, _ in RUTAS:
        assert _estado(c, ADMIN, metodo, ruta) != 403, ruta
    for metodo, ruta in SOLO_PROPIETARIO[:4]:
        assert _estado(c, ADMIN, metodo, ruta) != 403, ruta


def test_yo_dice_los_permisos_y_perfiles_los_lista(cliente_api):
    _, _, c = cliente_api
    crear(c, usuario="r1", rol="recepcion")
    yo = c.get("/api/v1/yo", headers=entrar(c, "r1")).json()
    assert yo["rol"] == "recepcion" and set(yo["permisos"]) == areas_de("recepcion")
    assert set(c.get("/api/v1/yo", headers=ADMIN).json()["permisos"]) == set(AREAS)
    p = c.get("/api/v1/perfiles", headers=ADMIN).json()
    assert [x["rol"] for x in p["perfiles"]] == ["admin", "encargada", "recepcion", "empleada", "fiscal", "marketing"] and "cifras" in p["areas"]


def test_crear_cuentas_con_los_roles_nuevos(cliente_api):
    _, _, c = cliente_api
    for rol in ("encargada", "recepcion"):
        assert crear(c, usuario=f"x-{rol}", rol=rol)["rol"] == rol
    r = c.post("/api/v1/usuarias", headers=ADMIN, json={"usuario": "mala", "nombre": "M", "clave": "clave-larga-1", "rol": "jefa"})
    assert r.status_code == 400
