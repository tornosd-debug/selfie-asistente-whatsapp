"""Copia de seguridad cifrada: volcar → restaurar en una base vacía, poda y clave equivocada."""
from datetime import date, datetime

import pytest
from sqlalchemy import func, select

from app.nucleo import copias
from app.nucleo.cifrado import Cifrador
from app.nucleo.db import crear_engine, fabrica_sesiones
from app.nucleo.modelos import Base, Cita, Clienta, Profesional
from tests.test_nucleo import HOY, entorno  # noqa: F401

CLAVE = "x" * 40


def test_volcar_y_restaurar_en_base_vacia(entorno, tmp_path):
    _, n = entorno
    from datetime import timedelta
    n.sync.citas(HOY, HOY + timedelta(days=1))
    cif = Cifrador(CLAVE)
    datos = copias.volcar(n.engine, cif)
    assert datos.startswith(copias.MAGIA)
    assert b"Luc" not in datos and b"600111222" not in datos  # va cifrada

    destino = crear_engine(f"sqlite:///{tmp_path}/restaurada.sqlite3")
    cuentas = copias.restaurar(datos, destino, cif)
    assert cuentas

    with n.sesiones() as a, fabrica_sesiones(destino)() as b:
        for modelo in (Cita, Clienta, Profesional):
            assert a.scalar(select(func.count()).select_from(modelo)) == b.scalar(select(func.count()).select_from(modelo))
        original = {c.id: (c.fecha_hora if hasattr(c, "fecha_hora") else None) for c in a.scalars(select(Cita))}
        copia = {c.id: (c.fecha_hora if hasattr(c, "fecha_hora") else None) for c in b.scalars(select(Cita))}
        assert original == copia
    # Todas las tablas con filas vuelven con las mismas filas
    with n.engine.connect() as x, destino.connect() as y:
        for t in Base.metadata.sorted_tables:
            assert x.scalar(select(func.count()).select_from(t)) == y.scalar(select(func.count()).select_from(t)), t.name


def test_clave_equivocada_no_abre_la_copia(entorno):
    _, n = entorno
    datos = copias.volcar(n.engine, Cifrador(CLAVE))
    with pytest.raises(ValueError):
        list(copias._flujo_descifrado(datos, Cifrador("y" * 40)))
    with pytest.raises(ValueError):
        list(copias._flujo_descifrado(b"otra cosa", Cifrador(CLAVE)))


def test_poda_conserva_7_dias_domingos_y_dias_1():
    hoy = date(2026, 12, 28)  # lunes
    nombres = [f"olivia_{date.fromordinal(hoy.toordinal() - i).isoformat()}.copia" for i in range(0, 220)] + ["otro.txt"]
    quedan = copias.a_conservar(nombres, hoy)
    assert "otro.txt" not in quedan
    assert all(f"olivia_{date.fromordinal(hoy.toordinal() - i).isoformat()}.copia" in quedan for i in range(7))
    assert "olivia_2026-12-27.copia" in quedan and "olivia_2026-12-20.copia" in quedan  # domingos
    assert "olivia_2026-12-24.copia" in quedan  # dentro de 7 días
    assert "olivia_2026-12-10.copia" not in quedan  # no es domingo ni día 1
    assert "olivia_2026-07-01.copia" in quedan and "olivia_2026-06-01.copia" not in quedan  # 6 meses de días 1
    assert len(quedan) < 40


def test_copia_apagada_por_defecto(entorno, monkeypatch):
    _, n = entorno
    monkeypatch.delenv("COPIAS_DROPBOX", raising=False)
    assert not copias.toca_copia(n)
    monkeypatch.setenv("COPIAS_DROPBOX", "si")
    assert copias.toca_copia(n)
