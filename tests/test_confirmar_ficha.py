"""Ficha abierta en una llamada → sus datos van al WhatsApp de la clienta para confirmarlos o corregirlos."""

from __future__ import annotations

from datetime import date, timedelta

from app.assistant import Asistente
from app.config import Settings
from app.confirmar_ficha import ciclo, parametros_plantilla, texto_confirmacion
from app.nucleo.agenda_propia import AgendaOlivia, EmpleadasOlivia
from app.nucleo.comunicacion import registrar_llamada
from app.nucleo.modelos import Clienta, ahora
from app.nucleo.nucleo import Nucleo
from app.store import Store
from tests.test_asistente import FakeClaude, herramienta, resp, texto
from tests.test_nucleo import url_de_pruebas


class FakeWA:
    def __init__(self):
        self.textos, self.plantillas = [], []

    def enviar_texto(self, tel, t):
        self.textos.append((tel, t))
        return {"messages": [{"id": "w1"}]}

    def enviar_plantilla(self, tel, nombre, params, idioma="es"):
        self.plantillas.append((tel, nombre, params))
        return {}


def _nucleo(tmp_path):
    n = Nucleo(url_de_pruebas(tmp_path), pausa=0)
    n.modo_olivia = True
    return n


def _ficha(n, movil="34611000000", **extra):
    with n.sesiones() as s:
        c = Clienta(nombre="Ana", apellido1="Pérez", movil=movil[2:], movil_normalizado=movil, activa=True,
                    email="ana@ejemplo.test", fecha_nacimiento=date(1990, 5, 3), **extra)
        s.add(c)
        s.commit()
        return c.id


def _llamada(n, movil="34611000000", estado="atendida", minutos_antes=5, ident="c1"):
    with n.sesiones() as s:
        registrar_llamada(s, telefono=movil, sentido="entrante", estado=estado,
                          inicio=ahora() - timedelta(minutes=minutos_antes), id_externo=ident)
        s.commit()


def test_ficha_con_llamada_manda_los_datos(tmp_path):
    n, store, wa = _nucleo(tmp_path), Store(":memory:"), FakeWA()
    ident = _ficha(n)
    _llamada(n)
    assert ciclo(n, store, wa, plantilla="") == 1
    tel, t = wa.textos[0]
    assert tel == "34611000000" and "Ana Pérez" in t and "03/05/1990" in t and "ana@ejemplo.test" in t
    assert store.confirmacion_pendiente("34611000000") == ident
    assert ciclo(n, store, wa, plantilla="") == 0  # una sola vez por ficha


def test_sin_llamada_o_perdida_no_manda(tmp_path):
    n, store, wa = _nucleo(tmp_path), Store(":memory:"), FakeWA()
    _ficha(n)
    assert ciclo(n, store, wa, plantilla="") == 0
    _llamada(n, estado="perdida")
    assert ciclo(n, store, wa, plantilla="") == 0
    assert not wa.textos


def test_ficha_antigua_no_se_avisa(tmp_path):
    n, store, wa = _nucleo(tmp_path), Store(":memory:"), FakeWA()
    ident = _ficha(n)
    with n.sesiones() as s:
        s.get(Clienta, ident).creado = ahora() - timedelta(days=3)
        s.commit()
    _llamada(n, minutos_antes=3 * 24 * 60)
    assert ciclo(n, store, wa, plantilla="") == 0


def test_con_plantilla_los_datos_van_en_una_linea(tmp_path):
    n, store, wa = _nucleo(tmp_path), Store(":memory:"), FakeWA()
    _ficha(n)
    _llamada(n)
    assert ciclo(n, store, wa, plantilla="confirmar_ficha") == 1
    tel, nombre, params = wa.plantillas[0]
    assert nombre == "confirmar_ficha" and params[0] == "Ana" and "\n" not in params[1] and "Ana Pérez" in params[1]
    assert not wa.textos


def test_clienta_corrige_y_confirma(tmp_path):
    n, store, wa = _nucleo(tmp_path), Store(":memory:"), FakeWA()
    ident = _ficha(n)
    _llamada(n)
    ciclo(n, store, wa, plantilla="")
    agenda = AgendaOlivia(n.sesiones, EmpleadasOlivia(n.sesiones, {}))
    claude = FakeClaude([
        resp(herramienta("corregir_ficha", {"nombre": "", "apellido1": "Pereda", "apellido2": "", "email": "",
                                           "fecha_nacimiento": "1990-05-04"}), stop="tool_use"),
        resp(herramienta("confirmar_ficha", {}, id_="tu_2"), stop="tool_use"),
        resp(texto("Hecho, gracias 😊")),
    ])
    a = Asistente(Settings(koibox_api_key="k", db_path=":memory:"), agenda, store, claude=claude, fichas=n)
    a.responder("34611000000", "Ana", "El apellido es Pereda y nací el 4")
    with n.sesiones() as s:
        c = s.get(Clienta, ident)
        assert c.apellido1 == "Pereda" and c.fecha_nacimiento == date(1990, 5, 4) and c.nombre == "Ana"
    assert store.confirmacion_pendiente("34611000000") is None


def test_sin_confirmacion_abierta_no_se_corrige(tmp_path):
    n, store = _nucleo(tmp_path), Store(":memory:")
    ident = _ficha(n)
    agenda = AgendaOlivia(n.sesiones, EmpleadasOlivia(n.sesiones, {}))
    claude = FakeClaude([resp(herramienta("corregir_ficha", {"nombre": "Eva", "apellido1": "", "apellido2": "",
                                                              "email": "", "fecha_nacimiento": ""}), stop="tool_use"),
                         resp(texto("ok"))])
    a = Asistente(Settings(koibox_api_key="k", db_path=":memory:"), agenda, store, claude=claude, fichas=n)
    a.responder("34611000000", "Ana", "Cámbiame el nombre a Eva")
    with n.sesiones() as s:
        assert s.get(Clienta, ident).nombre == "Ana"
