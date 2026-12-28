"""Avisos por WhatsApp: falta a la cita y anulación con menos de 24 h."""

from __future__ import annotations

from datetime import datetime, timedelta

from app import avisos_cita
from app.avisos_cita import TEXTO_FALTA, TEXTO_TARDIA, TZ, ciclo
from app.nucleo.modelos import Cita, Clienta, EstadoCita
from app.nucleo.nucleo import Nucleo
from app.store import Store
from tests.test_confirmar_ficha import FakeWA
from tests.test_nucleo import url_de_pruebas


def _n(tmp_path):
    n = Nucleo(url_de_pruebas(tmp_path), pausa=0)
    with n.sesiones() as s:
        s.add(Clienta(nombre="Ana", apellido1="Pérez", movil="611000000", movil_normalizado="34611000000", activa=True))
        for nombre in ("Pendiente", "No asistió", "Anulada"):
            s.add(EstadoCita(nombre=nombre))
        s.commit()
    return n


def _cita(n, estado, inicio: datetime):
    with n.sesiones() as s:
        eid = next(x.id for x in s.query(EstadoCita) if x.nombre == estado)
        cid = s.query(Clienta).first().id
        c = Cita(fecha=inicio.date(), hora_inicio=inicio.time(), hora_fin=(inicio + timedelta(minutes=30)).time(),
                 clienta_id=cid, estado_id=eid)
        s.add(c)
        s.commit()
        return c.id


def _cambiar_estado(n, cita_id, estado):
    with n.sesiones() as s:
        s.get(Cita, cita_id).estado_id = next(x.id for x in s.query(EstadoCita) if x.nombre == estado)
        s.commit()


class _Reloj:
    """Sustituye a datetime dentro del módulo con una hora fija para now()."""
    def __init__(self, fija):
        self.fija = fija

    def now(self, tz=None):
        return self.fija

    def __getattr__(self, nombre):
        return getattr(datetime, nombre)


def test_falta_manda_el_texto_y_una_sola_vez(tmp_path, monkeypatch):
    n, store, wa = _n(tmp_path), Store(":memory:"), FakeWA()
    ahora = datetime.now(TZ)
    ahora = ahora.replace(hour=15, minute=0)
    cid = _cita(n, "Pendiente", ahora - timedelta(hours=5))
    assert ciclo(n, store, wa) == 0  # primer repaso: nada que descartar
    _cambiar_estado(n, cid, "No asistió")
    monkeypatch.setattr(avisos_cita, "datetime", _Reloj(ahora))
    assert ciclo(n, store, wa) == 1
    assert ciclo(n, store, wa) == 0
    # sin mensajes previos de la clienta → fuera de las 24 h → plantilla sin variables
    assert wa.plantillas == [("34611000000", "aviso_falta_cita", [avisos_cita.enlace_politica()])] and not wa.textos
    assert store.aviso_cita_reciente("34611000000") == "falta"


def test_lo_que_ya_estaba_al_activar_no_se_avisa(tmp_path):
    n, store, wa = _n(tmp_path), Store(":memory:"), FakeWA()
    _cita(n, "No asistió", datetime.now(TZ) - timedelta(hours=30))
    assert ciclo(n, store, wa) == 0
    assert not wa.plantillas and not wa.textos


def test_anulacion_con_menos_de_24h_avisa_y_con_mas_no(tmp_path):
    n, store, wa = _n(tmp_path), Store(":memory:"), FakeWA()
    ahora = datetime.now(TZ)
    pronto = _cita(n, "Pendiente", ahora + timedelta(hours=5))
    lejos = _cita(n, "Pendiente", ahora + timedelta(hours=40))
    assert ciclo(n, store, wa) == 0
    _cambiar_estado(n, pronto, "Anulada")
    _cambiar_estado(n, lejos, "Anulada")
    assert ciclo(n, store, wa) == 1
    assert wa.plantillas[0][1] == "aviso_anulacion_tardia"


def test_cita_ya_pasada_anulada_no_avisa(tmp_path):
    n, store, wa = _n(tmp_path), Store(":memory:"), FakeWA()
    cid = _cita(n, "Pendiente", datetime.now(TZ) - timedelta(hours=3))
    ciclo(n, store, wa)
    _cambiar_estado(n, cid, "Anulada")
    assert ciclo(n, store, wa) == 0


def test_los_textos_son_los_de_david():
    assert TEXTO_FALTA.startswith("Esperamos que te encuentres bien.") and "*impacto económico*" in TEXTO_FALTA
    assert TEXTO_FALTA.endswith("Saludos cordiales.") and "_¿Te gustaría reprogramar tu cita?_" in TEXTO_FALTA
    assert TEXTO_TARDIA.startswith("Entendemos que pueden surgir cambios") and TEXTO_TARDIA.endswith("Saludos cordiales.")
    assert "_¿Te gustaría reservar una nueva fecha?_" in TEXTO_TARDIA
    assert "{enlace}" in TEXTO_FALTA and "{enlace}" in TEXTO_TARDIA and "pagar el servicio por adelantado" in TEXTO_FALTA
    assert avisos_cita.ES_FALTA.search("No asistió") and not avisos_cita.ES_FALTA.search("Realizada")


def test_apagado(tmp_path, monkeypatch):
    monkeypatch.setenv("AVISOS_CITA_ACTIVO", "no")
    n, store, wa = _n(tmp_path), Store(":memory:"), FakeWA()
    assert ciclo(n, store, wa) == 0


def test_falta_espera_4_horas_y_no_escribe_de_noche(tmp_path, monkeypatch):
    n, store, wa = _n(tmp_path), Store(":memory:"), FakeWA()
    hoy = datetime.now(TZ).replace(hour=12, minute=0, second=0, microsecond=0)
    cid = _cita(n, "Pendiente", hoy)
    ciclo(n, store, wa)
    _cambiar_estado(n, cid, "No asistió")
    for hora, esperado in ((15, 0), (16, 1)):  # a las 15:00 solo han pasado 3 h; a las 16:00, 4
        monkeypatch.setattr(avisos_cita, "datetime", _Reloj(hoy.replace(hour=hora)))
        assert ciclo(n, store, wa) == esperado
    cid2 = _cita(n, "No asistió", hoy.replace(hour=19) - timedelta(days=1))
    monkeypatch.setattr(avisos_cita, "datetime", _Reloj(hoy.replace(hour=23, minute=30)))
    assert ciclo(n, store, wa) == 0  # 23:30: de noche
    monkeypatch.setattr(avisos_cita, "datetime", _Reloj(hoy.replace(hour=9) + timedelta(days=1)))
    assert ciclo(n, store, wa) == 1 and cid2
