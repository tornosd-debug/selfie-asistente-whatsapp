from datetime import date, time

from sqlalchemy import select

from app.nucleo import puente_koibox as pk
from app.nucleo.modelos import Cita, Clienta, Profesional, Servicio
from tests.test_nucleo import entorno  # noqa: F401


class FakeK:
    def __init__(self):
        self.llamadas = []

    def crear_cliente(self, **kw):
        self.llamadas.append(("cliente", kw))
        return {"id": 900}

    def crear_cita(self, **kw):
        self.llamadas.append(("cita", kw))
        return [{"id": 5001}, {"id": 5002}] if any(i < 0 for i in kw["servicio_ids"]) else {"id": 5001}


def _montar(n, **sv):
    with n.sesiones() as s:
        p = Profesional(nombre="Maite", koibox_id=3)
        c = Clienta(nombre="Eva", movil="600111222", movil_normalizado="34600111222")
        v = Servicio(nombre="Servicio", **sv)
        s.add_all([p, c, v])
        s.flush()
        ci = Cita(origen="olivia", fecha=date(2027, 1, 5), hora_inicio=time(10), hora_fin=time(11),
                  profesional_id=p.id, clienta_id=c.id, titulo="T")
        ci.servicios = [v]
        s.add(ci)
        s.commit()
        return ci.id, c.id


def test_cita_con_combinado_va_como_combinado_y_guarda_ids(entorno):
    n = entorno[1] if isinstance(entorno, tuple) else entorno
    cid, kid = _montar(n, combinado_koibox_id=7)
    k = FakeK()
    assert pk.pasar_cita(n.sesiones, cid, k) == 5001
    assert k.llamadas[0][0] == "cliente" and k.llamadas[1][1]["servicio_ids"] == [-7]
    with n.sesiones() as s:
        assert s.get(Cita, cid).koibox_id == 5001 and s.get(Clienta, kid).koibox_id == 900
    assert pk.pasar_cita(n.sesiones, cid, k) is None  # no se repite


def test_servicio_sin_koibox_no_se_manda_y_se_anota(entorno):
    n = entorno[1] if isinstance(entorno, tuple) else entorno
    cid, _ = _montar(n)
    k = FakeK()
    assert pk.pasar_cita(n.sesiones, cid, k) is None
    assert not k.llamadas
    with n.sesiones() as s:
        c = s.get(Cita, cid)
        assert c.koibox_id is None and pk.AVISO in c.notas


def test_apagado_por_defecto(monkeypatch):
    monkeypatch.delenv("PUENTE_KOIBOX", raising=False)
    assert pk.activo() is False
