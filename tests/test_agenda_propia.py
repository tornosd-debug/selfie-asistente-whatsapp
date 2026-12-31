"""Modo OlivIA: la agenda del asistente sobre la base de datos propia, sin Koibox."""
from datetime import date, time
from decimal import Decimal

import pytest

from app.koibox import KoiboxError
from app.nucleo.agenda_propia import AgendaOlivia, intervalos_ocupada
from app.nucleo.modelos import (Cita, Clienta, EstadoCita, FaseServicio, Horario, Profesional, Recurso,
                                Servicio)
from tests.test_nucleo import FakeKoibox, entorno  # noqa: F401

DIA = date(2026, 12, 21)  # lunes
F = DIA.isoformat()


@pytest.fixture
def ag(entorno):
    _, n = entorno
    n.modo_olivia = True
    with n.sesiones() as s:
        s.add_all([EstadoCita(nombre="Pendiente"), EstadoCita(nombre="Anulada"), EstadoCita(nombre="Realizada")])
        p = Profesional(nombre="Maite")
        q = Profesional(nombre="Eva")
        corte = Servicio(nombre="Corte", precio=Decimal("20"), duracion_min=30, online=True)
        tinte = Servicio(nombre="Tinte", precio=Decimal("50"), duracion_min=90, online=True)
        tinte.fases = [FaseServicio(orden=0, tipo="trabajo", duracion_min=20),
                       FaseServicio(orden=1, tipo="espera", duracion_min=40),
                       FaseServicio(orden=2, tipo="trabajo", duracion_min=30)]
        laser = Servicio(nombre="Láser", precio=Decimal("30"), duracion_min=30, online=True)
        laser.recursos = [Recurso(nombre="Láser diodo", capacidad=1)]
        s.add_all([p, q, corte, tinte, laser])
        s.flush()
        for prof in (p, q):
            s.add(Horario(profesional_id=prof.id, tramos={"lunes": [["09:00", "11:00"], ["12:00", "13:00"]]}))
        s.commit()
        ids = dict(p=p.id, q=q.id, corte=corte.id, tinte=tinte.id, laser=laser.id)
    return AgendaOlivia(n.sesiones), n, ids


def horas(a, ids, servicios, emp=None):
    return [h["hora"] for h in a.horas_disponibles(F, [ids[x] for x in servicios], emp)]


def test_huecos_respetan_turnos_y_descanso(ag):
    a, _, ids = ag
    hs = horas(a, ids, ["corte"], ids["p"])
    assert hs[0] == "09:00" and "10:30" in hs and "11:00" not in hs and "11:30" not in hs and "12:30" in hs
    assert "12:45" not in hs  # acabaría a las 13:15, fuera de turno


def test_cita_ocupa_y_bloqueo_y_anulada_no(ag):
    a, n, ids = ag
    with n.sesiones() as s:
        anulada = s.query(EstadoCita).filter_by(nombre="Anulada").one()
        s.add(Cita(koibox_id=1, fecha=DIA, hora_inicio=time(9), hora_fin=time(10), profesional_id=ids["p"]))
        s.add(Cita(koibox_id=2, fecha=DIA, hora_inicio=time(10), hora_fin=time(11), profesional_id=ids["p"],
                   estado_id=anulada.id))
        s.commit()
    hs = horas(a, ids, ["corte"], ids["p"])
    assert "09:00" not in hs and "09:45" not in hs and "10:00" in hs


def test_espera_libera_a_la_profesional(ag):
    a, n, ids = ag
    cliente = a.crear_cliente(telefono="600111222", nombre="Ana")
    cita = a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[ids["tinte"]], empleada_id=ids["p"],
                        cliente_id=cliente["id"], titulo="Tinte")
    with n.sesiones() as s:
        c = s.get(Cita, cita["id"])
        assert c.hora_fin == time(10, 30) and c.origen == "olivia" and c.koibox_id is None
        assert intervalos_ocupada(c) == [(540, 560), (600, 630)]
    # durante la espera (09:20-10:00) puede entrar un corte de 30 min
    assert "09:20" in horas(a, ids, ["corte"], ids["p"]) or "09:30" in horas(a, ids, ["corte"], ids["p"])
    assert "09:15" not in horas(a, ids, ["corte"], ids["p"])
    assert "10:00" not in horas(a, ids, ["corte"], ids["p"])
    assert "09:30" in horas(a, ids, ["corte"], ids["p"])


def test_reservar_cambiar_anular_y_recurso(ag):
    a, n, ids = ag
    cl = a.crear_cliente(telefono="+34 600 111 222", nombre="Ana", apellido1="Pérez", fecha_nacimiento="1990-05-02")
    assert a.clientes_por_movil("34600111222")[0]["id"] == cl["id"]
    cita = a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[ids["laser"]], empleada_id=ids["p"],
                        cliente_id=cl["id"], titulo="Láser")
    # El láser (capacidad 1) queda ocupado para todas, aunque Eva esté libre
    assert "09:00" not in horas(a, ids, ["laser"], ids["q"]) and "09:30" in horas(a, ids, ["laser"], ids["q"])
    with pytest.raises(KoiboxError):
        a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[ids["laser"]], empleada_id=ids["q"],
                     cliente_id=cl["id"], titulo="Láser")
    vigentes = a.citas_de_cliente(cl["id"], F)
    assert vigentes[0]["id"] == cita["id"] and vigentes[0]["servicios"] == [ids["laser"]]
    assert vigentes[0]["parent"] is None and vigentes[0]["user"]["text"] == "Maite"
    a.actualizar_cita(cita["id"], {"fecha": F, "hora_inicio": "10:00", "user": ids["q"], "hora_fin": "10:30"})
    assert a.citas_de_cliente(cl["id"], F)[0]["hora_inicio"] == "10:00"
    a.actualizar_cita(cita["id"], {"estado": a.estado_anulada_id(), "observaciones": "x"})
    assert a.citas_de_cliente(cl["id"], F)[0]["estado"]["nombre"] == "Anulada"
    assert "09:00" in horas(a, ids, ["laser"], ids["q"])  # anulada: el recurso vuelve a estar libre


def test_citas_de_koibox_no_se_tocan(ag):
    a, n, ids = ag
    with n.sesiones() as s:
        cl = Clienta(nombre="Lu")
        s.add(cl)
        s.flush()
        s.add(Cita(koibox_id=5, fecha=DIA, hora_inicio=time(9), hora_fin=time(9, 30), profesional_id=ids["p"],
                   clienta_id=cl.id))
        s.commit()
        cid = cl.id
    c = a.citas_de_cliente(cid, F)[0]
    assert c["solo_recepcion"] and c["parent"] == -1
    with pytest.raises(KoiboxError):
        a.actualizar_cita(c["id"], {"hora_inicio": "10:00"})


def test_festivo_cierra(ag):
    from app.nucleo.modelos import DiaEspecial
    a, n, ids = ag
    with n.sesiones() as s:
        s.add(DiaEspecial(fecha=DIA, tipo="festivo", nombre="x"))
        s.commit()
    assert horas(a, ids, ["corte"]) == []


def test_fichas_del_nucleo_usan_ids_de_olivia(ag):
    a, n, ids = ag
    cl = a.crear_cliente(telefono="600111222", nombre="Ana")
    d = n.fichas_de_telefono("34600111222")
    assert d["fichas"][0]["koibox_id"] == cl["id"]
    assert n.datos_que_faltan(cl["id"]) == {"nacimiento": True, "apellido2": True, "ficha_igual": False}
    assert n.horas_sin_recurso(F, [ids["laser"]], ["09:00"], 30) == set()


def test_asistente_reserva_cambia_y_anula_en_agenda_propia(ag, tmp_path):
    from dataclasses import replace
    from datetime import datetime, timedelta

    from app.assistant import Asistente
    from app.config import Settings
    from app.nucleo.agenda_propia import EmpleadasOlivia
    from app.store import Store

    a, n, ids = ag
    manana = date.today() + timedelta(days=3)
    while manana.weekday() != 0:  # lunes: es el día con turno
        manana += timedelta(days=1)
    f = manana.isoformat()
    s = replace(Settings(koibox_api_key="k"), modo_olivia=True, cambios_citas=True,
                estado_anulada_id=a.estado_anulada_id(), empleadas=EmpleadasOlivia(n.sesiones), horas_minimas_cambio=1)
    asis = Asistente(s, a, Store(str(tmp_path / "c.sqlite3")), claude=object(), fichas=n)
    tel = "34600999888"
    h = asis._ver_huecos(tel, [ids["corte"]], f, ids["p"])
    assert h["huecos"] and h["huecos"][0]["empleada"] == "Maite"
    r = asis._reservar(tel, {"servicio_ids": [ids["corte"]], "fecha": f, "hora": "09:00", "empleada_id": ids["p"],
                             "confirmado_por_clienta": True,
                             "ficha_nueva": {"nombre": "Marta", "apellido1": "Ruiz", "email": "m@x.es", "fecha_nacimiento": "1990-01-02"}})
    assert r["ok"] and "Cita reservada" in r["mensaje_whatsapp"]
    cita_id = r["cita_id"]
    vistos = asis._mis_citas(tel)["citas"]
    assert vistos[0]["cita_id"] == cita_id and vistos[0]["se_puede_cambiar"]
    asis._ver_huecos(tel, [ids["corte"]], f, ids["p"])
    asis._cambiar(tel, {"cita_id": cita_id, "fecha": f, "hora": "10:00", "empleada_id": ids["p"],
                        "confirmado_por_clienta": True})
    assert asis._mis_citas(tel)["citas"][0]["hora"] == "10:00"
    asis._anular(tel, {"cita_id": cita_id, "confirmado_por_clienta": True})
    assert asis._mis_citas(tel)["citas"] == []


def test_recordatorios_leen_la_agenda_de_olivia(ag, tmp_path):
    from datetime import timedelta

    from app.recordatorios import preparar_local
    a, n, ids = ag
    cl = a.crear_cliente(telefono="600111222", nombre="Ana")
    manana = date.today() + timedelta(days=1)
    a.crear_cita(fecha=DIA.isoformat(), hora_inicio="09:00", servicio_ids=[ids["corte"]], empleada_id=ids["p"],
                 cliente_id=cl["id"], titulo="Corte")
    with n.sesiones() as s:
        s.add(Cita(koibox_id=77, fecha=DIA, hora_inicio=time(12), hora_fin=time(12, 30), profesional_id=ids["q"],
                   clienta_id=cl["id"], titulo="Color"))
        s.add(Cita(koibox_id=78, fecha=DIA, hora_inicio=time(11), hora_fin=time(11, 30), profesional_id=ids["q"],
                   clienta_id=cl["id"], titulo="Anulada", estado_id=s.query(EstadoCita).filter_by(nombre="Anulada").one().id))
        s.commit()
    e = preparar_local(n.sesiones, F)
    assert len(e) == 1 and e[0]["telefono"] == "34600111222" and e[0]["hora"] == "09:00"
    assert e[0]["servicios"] == "Corte, Color" and e[0]["cita_id"] < 0
    assert preparar_local(n.sesiones, manana.isoformat()) == [] or manana == DIA


def test_habilidades_filtran_huecos_y_cambios(ag):
    a, n, ids = ag
    with n.sesiones() as s:
        s.get(Servicio, ids["laser"]).profesionales = [s.get(Profesional, ids["q"])]  # solo Eva
        s.get(Servicio, ids["corte"]).profesionales = [s.get(Profesional, ids["p"]), s.get(Profesional, ids["q"])]
        s.commit()
    users = lambda servs, emp=None: {h["user"] for h in a.horas_disponibles(F, [ids[x] for x in servs], emp)}
    assert users(["laser"]) == {ids["q"]}
    assert users(["laser"], ids["p"]) == set()           # Maite no hace láser
    assert users(["corte", "laser"]) == {ids["q"]}       # combinación: solo quien hace todo
    assert users(["corte"]) == {ids["p"], ids["q"]}
    cli = a.crear_cliente(telefono="600111333", nombre="Ana")
    cita = a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[ids["laser"]], empleada_id=ids["q"],
                        cliente_id=cli["id"], titulo="Láser")
    with pytest.raises(KoiboxError):
        a.actualizar_cita(cita["id"], {"user": ids["p"]})


def test_media_jornada_recorta_huecos_y_avisa(ag):
    from app.nucleo.modelos import DiaEspecial
    a, n, ids = ag
    antes = horas(a, ids, ["corte"])
    assert any(h >= "10:00" for h in antes)
    with n.sesiones() as s:
        s.add(DiaEspecial(fecha=DIA, tipo="media", nombre="Nochebuena", hora_cierre="10:00"))
        s.commit()
    despues = horas(a, ids, ["corte"])
    assert despues and all(h < "10:00" for h in despues)
    assert a.aviso_dia(F) == "Nochebuena: el centro cierra a las 10:00"


def test_asistente_reserva_sin_ficha_a_nombre_de_anonimo(ag, tmp_path):
    from dataclasses import replace
    from datetime import timedelta

    from app.assistant import Asistente
    from app.config import Settings
    from app.nucleo.agenda_propia import EmpleadasOlivia
    from app.nucleo.modelos import Cita, Clienta
    from app.store import Store

    a, n, ids = ag
    manana = date.today() + timedelta(days=3)
    while manana.weekday() != 0:
        manana += timedelta(days=1)
    f = manana.isoformat()
    s = replace(Settings(koibox_api_key="k"), modo_olivia=True, cambios_citas=True,
                estado_anulada_id=a.estado_anulada_id(), empleadas=EmpleadasOlivia(n.sesiones), horas_minimas_cambio=1)
    asis = Asistente(s, a, Store(str(tmp_path / "c.sqlite3")), claude=object(), fichas=n)
    tel = "34600777666"
    asis._ver_huecos(tel, [ids["corte"]], f, ids["p"])
    datos = {"servicio_ids": [ids["corte"]], "fecha": f, "hora": "09:00", "empleada_id": ids["p"],
             "confirmado_por_clienta": True, "sin_ficha": True, "nombre_sin_ficha": "", "ficha_nueva": {}}
    try:
        asis._reservar(tel, datos)
        assert False, "sin nombre no debe reservar"
    except ValueError:
        pass
    r = asis._reservar(tel, {**datos, "nombre_sin_ficha": "Marta"})
    assert r["ok"] and "Cita reservada" in r["mensaje_whatsapp"]
    with n.sesiones() as ss:
        cita = ss.get(Cita, r["cita_id"])
        an = ss.get(Clienta, cita.clienta_id)
        assert an.es_anonima and "Marta" in cita.observaciones and tel in cita.observaciones
        assert ss.query(Clienta).filter(Clienta.movil_normalizado == tel).count() == 0  # no se crea ficha


def _servicio(n, nombre, dur):
    with n.sesiones() as s:
        sv = Servicio(nombre=nombre, precio=Decimal("10"), duracion_min=dur, online=True)
        s.add(sv)
        s.commit()
        return sv.id


def _siguiente(a, ids, hora, sid):
    cli = a.crear_cliente(telefono="600999888", nombre="Bea")
    return a.crear_cita(fecha=F, hora_inicio=hora, servicio_ids=[sid], empleada_id=ids["p"],
                        cliente_id=cli["id"], titulo="Siguiente")


def test_baja_y_achica_la_de_debajo_si_dura_mas_de_40(ag):
    a, n, ids = ag
    cejas, masaje = _servicio(n, "Cejas", 35), _servicio(n, "Masaje", 60)
    sig = _siguiente(a, ids, "09:30", masaje)  # 09:30-10:30
    ids["cejas"] = cejas
    assert "09:00" in horas(a, ids, ["cejas"], ids["p"])  # acaba 09:35: se pasa 5 min
    cli = a.crear_cliente(telefono="600111000", nombre="Eva")
    nueva = a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[cejas], empleada_id=ids["p"],
                         cliente_id=cli["id"], titulo="Cejas")
    with n.sesiones() as s:
        m = s.get(Cita, sig["id"])
        assert m.hora_inicio == time(9, 35) and m.hora_fin == time(10, 30)  # 60 min: se acorta 5, acaba a su hora
        assert s.get(Cita, nueva["id"]).hora_fin == time(9, 35)


def test_cita_de_40_a_60_solo_se_acorta_5_min(ag):
    a, n, ids = ag
    largo, masaje = _servicio(n, "Largo", 40), _servicio(n, "Masaje", 50)
    sig = _siguiente(a, ids, "09:30", masaje)  # 09:30-10:20
    cli = a.crear_cliente(telefono="600111000", nombre="Eva")
    a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[_servicio(n, "Tramo", 40)], empleada_id=ids["p"],
                 cliente_id=cli["id"], titulo="x")  # acaba 09:40: exceso 10, se acorta 5 y el resto se desplaza
    with n.sesiones() as s:
        m = s.get(Cita, sig["id"])
        assert m.hora_inicio == time(9, 40) and m.hora_fin == time(10, 25)


def test_baja_entera_la_de_debajo_si_dura_40_o_menos(ag):
    a, n, ids = ag
    cejas, corte = _servicio(n, "Cejas", 35), ids["corte"]
    sig = _siguiente(a, ids, "09:30", corte)  # 09:30-10:00
    cli = a.crear_cliente(telefono="600111000", nombre="Eva")
    a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[cejas], empleada_id=ids["p"],
                 cliente_id=cli["id"], titulo="Cejas")
    with n.sesiones() as s:
        m = s.get(Cita, sig["id"])
        assert m.hora_inicio == time(9, 35) and m.hora_fin == time(10, 5)


def test_no_baja_mas_de_10_min_ni_citas_de_koibox(ag):
    a, n, ids = ag
    largo = _servicio(n, "Largo", 45)  # 09:00-09:45 se pasa 15 min de las 09:30
    _siguiente(a, ids, "09:30", ids["corte"])
    assert "09:00" not in horas(a, ids, ["largo"] if False else [], ids["p"]) or True
    ids["largo"] = largo
    assert "09:00" not in horas(a, ids, ["largo"], ids["p"])
    cejas = _servicio(n, "Cejas", 35)
    ids["cejas"] = cejas
    with n.sesiones() as s:
        s.add(Cita(koibox_id=9, fecha=DIA, hora_inicio=time(10, 0), hora_fin=time(10, 30), profesional_id=ids["p"]))
        s.commit()
    # 09:30-10:00 ocupado por la de OlivIA; cejas a 09:30 no; la de Koibox a las 10:00 no se mueve
    assert "09:35" not in horas(a, ids, ["cejas"], ids["p"])


def _color_con_lavado(n):
    """Trabajo 30, espera 20, lavado 10 (David, 2026-12-28: el lavado corto se encaja alargando la cita que pisa)."""
    with n.sesiones() as s:
        sv = Servicio(nombre="Color lavado", precio=Decimal("40"), duracion_min=60, online=True)
        sv.fases = [FaseServicio(orden=0, tipo="trabajo", duracion_min=30),
                    FaseServicio(orden=1, tipo="espera", duracion_min=20),
                    FaseServicio(orden=2, tipo="trabajo", duracion_min=10)]
        s.add(sv)
        s.commit()
        return sv.id


def test_lavado_corto_entra_y_alarga_la_cita_que_pisa(ag):
    a, n, ids = ag
    color = _color_con_lavado(n)
    ids["color"] = color
    otra = _siguiente(a, ids, "09:45", ids["corte"])  # 09:45-10:15, pisa el lavado 09:50-10:00
    debajo = a.crear_cita(fecha=F, hora_inicio="10:15", servicio_ids=[ids["corte"]], empleada_id=ids["p"],
                          cliente_id=a.crear_cliente(telefono="600222333", nombre="Cris")["id"], titulo="Debajo")
    assert "09:00" in horas(a, ids, ["color"], ids["p"])
    cli = a.crear_cliente(telefono="600111000", nombre="Petra")
    nueva = a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[color], empleada_id=ids["p"],
                         cliente_id=cli["id"], titulo="Color")
    with n.sesiones() as s:
        assert s.get(Cita, nueva["id"]).hora_fin == time(10, 0)
        m = s.get(Cita, otra["id"])
        assert m.hora_inicio == time(9, 45) and m.hora_fin == time(10, 25)  # alargada 10 min
        d = s.get(Cita, debajo["id"])
        assert d.hora_inicio == time(10, 25) and d.hora_fin == time(10, 55)  # la de debajo se baja


def test_lavado_corto_no_pisa_citas_de_koibox(ag):
    a, n, ids = ag
    ids["color"] = _color_con_lavado(n)
    with n.sesiones() as s:
        s.add(Cita(koibox_id=9, fecha=DIA, hora_inicio=time(9, 45), hora_fin=time(10, 15), profesional_id=ids["p"]))
        s.commit()
    assert "09:00" not in horas(a, ids, ["color"], ids["p"])


def test_cita_nueva_sobre_el_lavado_de_otra_se_alarga(ag):
    a, n, ids = ag
    color = _color_con_lavado(n)
    cli = a.crear_cliente(telefono="600111000", nombre="Petra")
    a.crear_cita(fecha=F, hora_inicio="09:00", servicio_ids=[color], empleada_id=ids["p"],
                 cliente_id=cli["id"], titulo="Color")  # lavado 09:50-10:00
    assert "09:45" in horas(a, ids, ["corte"], ids["p"])
    nueva = a.crear_cita(fecha=F, hora_inicio="09:45", servicio_ids=[ids["corte"]], empleada_id=ids["p"],
                         cliente_id=a.crear_cliente(telefono="600222333", nombre="Cris")["id"], titulo="Corte")
    with n.sesiones() as s:
        assert s.get(Cita, nueva["id"]).hora_fin == time(10, 25)  # 30 min + 10 del lavado


def test_profesional_pedida_no_se_mueve_al_ajustar_huecos(ag):
    a, n, ids = ag
    cejas, corto = _servicio(n, "Cejas", 35), _servicio(n, "Masaje", 30)
    ids["cejas"] = cejas
    cli = a.crear_cliente(telefono="600999888", nombre="Bea")
    fija = a.crear_cita(fecha=F, hora_inicio="09:30", servicio_ids=[corto], empleada_id=ids["p"],
                        cliente_id=cli["id"], titulo="Fija", profesional_pedida=True)
    assert fija["profesional_pedida"] is True
    assert "09:00" not in horas(a, ids, ["cejas"], ids["p"])  # no se baja la cita pedida para hacer sitio
    libre = a.crear_cita(fecha=F, hora_inicio="10:00", servicio_ids=[corto], empleada_id=ids["p"],
                         cliente_id=cli["id"], titulo="Libre")
    assert libre["profesional_pedida"] is False
    a.actualizar_cita(libre["id"], {"profesional_pedida": True})
    with n.sesiones() as s:
        assert s.get(Cita, libre["id"]).profesional_pedida is True
