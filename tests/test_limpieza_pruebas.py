from datetime import date, datetime, time, timezone

from sqlalchemy import select

from app.nucleo import copias
from app.nucleo.modelos import Cita, Clienta, Conversacion, Profesional
from tests.test_equipo import ADMIN
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401


def _datos(n):
    with n.sesiones() as s:
        maite = Profesional(nombre="Maite")
        prueba = Clienta(nombre="Nia", creado=datetime(2026, 12, 23, tzinfo=timezone.utc))
        importada = Clienta(nombre="Importada", creado=datetime(2026, 12, 17, tzinfo=timezone.utc))
        real = Clienta(nombre="Real", koibox_id=7, codigo="100")
        s.add_all([maite, prueba, importada, real])
        s.flush()
        s.add_all([Cita(origen="olivia", fecha=date(2026, 12, 30), hora_inicio=time(10), profesional_id=maite.id, clienta_id=prueba.id),
                   Cita(origen="olivia", fecha=date(2026, 12, 30), hora_inicio=time(11), profesional_id=maite.id, bloqueo=True),
                   Cita(origen="c", koibox_id=5, fecha=date(2026, 12, 30), hora_inicio=time(12), profesional_id=maite.id, clienta_id=real.id),
                   Conversacion(canal="whatsapp", contacto="34600", clienta_id=prueba.id)])
        s.commit()


def test_listar_y_borrar_con_copia(cliente_api, monkeypatch):
    k, n, c = cliente_api
    _datos(n)
    r = c.get("/api/v1/limpieza-pruebas", headers=ADMIN).json()
    assert [f["nombre"] for f in r["fichas"]] == ["Nia"] and len(r["citas"]) == 1
    # Si la copia falla, no se borra nada
    monkeypatch.setattr(copias, "hacer_copia", lambda n_: {"ok": False, "error": "sin Dropbox"})
    assert c.post("/api/v1/limpieza-pruebas/borrar", headers=ADMIN).status_code == 409
    assert len(c.get("/api/v1/limpieza-pruebas", headers=ADMIN).json()["citas"]) == 1
    monkeypatch.setattr(copias, "hacer_copia", lambda n_: {"ok": True})
    r = c.post("/api/v1/limpieza-pruebas/borrar", headers=ADMIN).json()
    assert r["citas"] == 1 and r["fichas"] == 1
    with n.sesiones() as s:
        assert [x.nombre for x in s.scalars(select(Clienta))] == ["Importada", "Real"]
        assert s.scalar(select(Cita).where(Cita.koibox_id == 5)) is not None
        assert s.scalar(select(Cita).where(Cita.bloqueo.is_(True))) is not None
        assert s.scalar(select(Conversacion)).clienta_id is None
