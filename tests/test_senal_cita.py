"""Señal de una cita por enlace de pago: crear, retener el hueco, confirmar al pagar y liberar si no se paga."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from app.nucleo import senal_cita
from app.nucleo.modelos import Cita, Clienta, EstadoCita, PagoRedsys, Servicio
from app.nucleo.nucleo import Nucleo
from tests.test_nucleo import url_de_pruebas


class Cfg:
    entorno = "pruebas"
    url_publica = "https://app.test"
    lista = True
    cobro_clientas = True


def _n(tmp_path):
    n = Nucleo(url_de_pruebas(tmp_path), pausa=0)
    with n.sesiones() as s:
        c = Clienta(nombre="Ana", movil="611000000", movil_normalizado="34611000000", activa=True)
        s.add(c)
        s.add(EstadoCita(nombre="Pendiente"))
        largo = Servicio(nombre="Corporal", precio=Decimal("80"), duracion_min=60)
        corto = Servicio(nombre="Lavado", precio=Decimal("10"), duracion_min=10)
        s.add_all([largo, corto])
        s.flush()
        cita = Cita(fecha=date.today() + timedelta(days=3), hora_inicio=time(10), hora_fin=time(11), clienta_id=c.id,
                    titulo="Corporal", origen="olivia")
        cita.servicios = [largo, corto]
        s.add(cita)
        s.commit()
    return n


def _cita_id(n):
    with n.sesiones() as s:
        return s.query(Cita).one().id


def _estado(n):
    with n.sesiones() as s:
        return s.query(Cita).one().estado.nombre


def test_senal_solo_de_servicios_largos_y_cita_queda_pendiente_de_pago(tmp_path):
    n = _n(tmp_path)
    with n.sesiones() as s:
        p = senal_cita.crear_senal(s, Cfg(), _cita_id(n), retener=True, creado_por="t")
        s.commit()
        assert p.importe_cent == 4000 and p.cita_id and p.libera_en is not None  # 50 % de 80 €; el lavado no lleva señal
    assert _estado(n) == senal_cita.ESTADO_PENDIENTE_PAGO


def test_pagada_vuelve_a_pendiente_y_no_se_libera(tmp_path):
    n = _n(tmp_path)
    with n.sesiones() as s:
        p = senal_cita.crear_senal(s, Cfg(), _cita_id(n), retener=True, creado_por="t")
        s.commit()
        p.estado = "pagado"
        senal_cita.al_pagar(s, p)
    assert _estado(n) == "Pendiente"
    assert senal_cita.liberar_vencidas(n) == 0


def test_sin_pagar_a_tiempo_se_libera_sin_anular(tmp_path):
    n = _n(tmp_path)
    with n.sesiones() as s:
        p = senal_cita.crear_senal(s, Cfg(), _cita_id(n), retener=True, creado_por="t")
        p.libera_en = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.commit()
    assert senal_cita.liberar_vencidas(n) == 1
    assert _estado(n) == senal_cita.ESTADO_LIBERADA  # no «Anulada»: no dispara el aviso de anulación tardía
    with n.sesiones() as s:
        assert s.query(PagoRedsys).one().estado == "anulado"


def test_sin_retener_no_toca_la_cita_y_servicio_corto_no_lleva_senal(tmp_path):
    n = _n(tmp_path)
    with n.sesiones() as s:
        p = senal_cita.crear_senal(s, Cfg(), _cita_id(n), retener=False, creado_por="t")
        s.commit()
        assert p.libera_en is None
    with n.sesiones() as s:
        assert s.query(Cita).one().estado is None  # sin retener no se toca
    with n.sesiones() as s:
        c = s.query(Cita).one()
        c.servicios = [sv for sv in c.servicios if sv.nombre == "Lavado"]
        s.commit()
        assert senal_cita.crear_senal(s, Cfg(), c.id, retener=True, creado_por="t") is None
        assert senal_cita.crear_senal(s, Cfg(), c.id, retener=True, creado_por="t", importe_cent=1500).importe_cent == 1500


def test_automatica_apagada_con_cobro_clientas_no(tmp_path, monkeypatch):
    n = _n(tmp_path)
    monkeypatch.setenv("REDSYS_FUC", "123456789")
    monkeypatch.setenv("REDSYS_CLAVE", "c2Vjcg==")
    monkeypatch.delenv("COBRO_CLIENTAS", raising=False)
    assert senal_cita.crear_senal_automatica(n, _cita_id(n)) is None
    monkeypatch.setenv("COBRO_CLIENTAS", "si")
    enlace, minutos = senal_cita.crear_senal_automatica(n, _cita_id(n))
    assert "/pagar/" in enlace and minutos == 30


def test_definicion_de_plantilla_tiene_boton_y_ejemplos():
    d = senal_cita.definicion_plantilla()
    assert d["category"] == "UTILITY" and d["components"][1]["buttons"][0]["url"].endswith("/pagar/{{1}}")
    assert len(d["components"][0]["example"]["body_text"][0]) == 3
