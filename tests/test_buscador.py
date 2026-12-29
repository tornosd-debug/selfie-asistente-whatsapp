"""Buscador con IA de la app del equipo: herramientas de solo lectura, permisos y privacidad."""

import json
from types import SimpleNamespace

from app.main import app
from app.nucleo import buscador
from app.nucleo.buscador import cliente_claude
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import HOY, MANANA, cliente_api, entorno  # noqa: F401 - fixtures


class Bloque(SimpleNamespace):
    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items()}


def texto(t):
    return SimpleNamespace(stop_reason="end_turn", content=[Bloque(type="text", text=t)])


def usa(*llamadas):
    return SimpleNamespace(stop_reason="tool_use", content=[
        Bloque(type="tool_use", id=f"t{i}", name=nombre, input=entrada) for i, (nombre, entrada) in enumerate(llamadas)])


class FakeClaude:
    """Devuelve las respuestas en orden y guarda lo que se le mandó."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.pedidos: list[dict] = []
        self.messages = self

    def create(self, **kw):
        self.pedidos.append(json.loads(json.dumps(kw, default=str)))
        return self.respuestas.pop(0)


def con_claude(fake):
    app.dependency_overrides[cliente_claude] = lambda: fake
    buscador._veces.clear()


def test_busca_citas_y_propone_ir_a_la_agenda(cliente_api):
    _, n, c = cliente_api
    n.sync.citas(HOY, HOY + __import__("datetime").timedelta(days=14))
    fake = FakeClaude(usa(("citas", {"desde": MANANA, "empleada": "marga"})),
                      usa(("ir_a", {"pantalla": "agenda", "dia": MANANA, "etiqueta": "Ver mañana"})),
                      texto("Marga tiene 60 citas mañana."))
    con_claude(fake)
    r = c.post("/api/v1/buscador", headers=ADMIN, json={"texto": "citas de Marga mañana", "vista": "bandeja"})
    assert r.status_code == 200, r.text
    assert r.json() == {"texto": "Marga tiene 60 citas mañana.",
                        "acciones": [{"pantalla": "agenda", "etiqueta": "Ver mañana", "dia": MANANA}]}
    resultado = json.loads(fake.pedidos[1]["messages"][-1]["content"][0]["content"])
    assert resultado["total"] == 60 and resultado["citas"][0]["empleada"] == "Marga"
    assert "notas" not in resultado["citas"][0] and "observaciones" not in resultado["citas"][0]
    # Con administración tiene la herramienta de cifras
    assert "cifras" in [h["name"] for h in fake.pedidos[0]["tools"]]


def test_empleada_sin_cifras_ni_pantallas_de_admin(cliente_api):
    _, n, c = cliente_api
    crear(c)
    h = entrar(c)
    fake = FakeClaude(usa(("cifras", {"desde": "2026-12-01", "hasta": "2026-12-18"}),
                          ("ir_a", {"pantalla": "cifras"})),
                      texto("Eso solo lo ve administración."))
    con_claude(fake)
    r = c.post("/api/v1/buscador", headers=h, json={"texto": "cuánto hemos facturado este mes"})
    assert r.status_code == 200 and r.json()["acciones"] == []
    assert "cifras" not in [t["name"] for t in fake.pedidos[0]["tools"]]
    salidas = [json.loads(x["content"]) for x in fake.pedidos[1]["messages"][-1]["content"]]
    assert all("error" in s for s in salidas)


def test_ficha_sin_datos_privados_y_busqueda_rapida(cliente_api):
    _, n, c = cliente_api
    n.sync.citas(HOY, HOY + __import__("datetime").timedelta(days=14))
    rapido = c.get("/api/v1/buscador/rapido", params={"texto": "lucía garc"}, headers=ADMIN).json()
    assert [x["nombre"] for x in rapido["clientes"]] == ["Lucía García"]
    assert rapido["servicios"] == [] or rapido["servicios"][0]["nombre"]
    cid = rapido["clientes"][0]["cliente_id"]
    fake = FakeClaude(usa(("ficha_cliente", {"cliente_id": cid}), ("ir_a", {"pantalla": "agenda", "cliente_id": cid})),
                      texto("Lucía García tiene cita mañana a las 10:00."))
    con_claude(fake)
    r = c.post("/api/v1/buscador", headers=ADMIN, json={"texto": "abre la ficha de Lucía García"}).json()
    assert r["acciones"] == [{"pantalla": "clientas", "etiqueta": "Clientes", "cliente_id": cid}]
    enviado = json.dumps(fake.pedidos[1]["messages"], ensure_ascii=False).lower()
    for privado in ("dni", "informacion_clinica", "notas", "observaciones"):
        assert privado not in enviado


def test_limite_por_minuto(cliente_api):
    _, _, c = cliente_api
    fake = FakeClaude(*[texto("ok") for _ in range(buscador.POR_MINUTO)])
    con_claude(fake)
    for _ in range(buscador.POR_MINUTO):
        assert c.post("/api/v1/buscador", headers=ADMIN, json={"texto": "hola"}).status_code == 200
    assert c.post("/api/v1/buscador", headers=ADMIN, json={"texto": "hola"}).status_code == 429
    assert c.post("/api/v1/buscador", json={"texto": "hola"}).status_code == 401


def test_busqueda_rapida_sin_tildes_ni_mayusculas(cliente_api):
    _, n, c = cliente_api
    n.sync.citas(HOY, HOY + __import__("datetime").timedelta(days=14))
    for texto in ("lucia", "LUCIA GARCIA", "garcía", "Lucía"):
        r = c.get("/api/v1/buscador/rapido", params={"texto": texto}, headers=ADMIN).json()
        assert [x["nombre"] for x in r["clientes"]] == ["Lucía García"], texto
    assert c.get("/api/v1/buscador/rapido", params={"texto": "lucio"}, headers=ADMIN).json()["clientes"] == []
    assert buscador._sin_tildes("Muñoz ÁLVAREZ") == "muñoz alvarez"


def test_etiqueta_pone_el_codigo_delante():
    from app.nucleo.modelos import Clienta
    assert Clienta(nombre="Ana", apellido1="Pérez", codigo="1234").etiqueta == "1234 · Ana Pérez"
    assert Clienta(nombre="Ana", apellido1="Pérez", codigo="").etiqueta == "Ana Pérez"


def test_buscador_de_la_agenda_clientas_por_nombre_sin_tildes(cliente_api):
    _, n, c = cliente_api
    n.sync.citas(HOY, HOY + __import__("datetime").timedelta(days=14))
    for texto in ("lucia", "GARCIA lucia", "Lucía García"):
        r = c.get("/api/v1/buscador/clientas", params={"texto": texto}, headers=ADMIN).json()
        assert [x["nombre"] for x in r["clientes"]] == ["Lucía García"], texto
    assert c.get("/api/v1/buscador/clientas", params={"texto": "lucio"}, headers=ADMIN).json()["clientes"] == []
    assert c.get("/api/v1/buscador/clientas", params={"texto": "lucia"}).status_code == 401
