"""Conexión a la base de datos del núcleo.

En Railway se usa Postgres (variable DATABASE_URL que crea el propio Railway).
Sin ella, un archivo SQLite en el volumen (data/nucleo.sqlite3), que sirve para
pruebas y para arrancar. El código es el mismo para los dos.
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

SQLITE_POR_DEFECTO = "sqlite:///data/nucleo.sqlite3"


def url_desde_entorno() -> str:
    url = (os.environ.get("NUCLEO_DB_URL") or os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        return SQLITE_POR_DEFECTO
    # Railway da "postgresql://..." (o el antiguo "postgres://"); el driver es psycopg 3
    for prefijo in ("postgres://", "postgresql://"):
        if url.startswith(prefijo):
            return "postgresql+psycopg://" + url[len(prefijo):]
    return url


def crear_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        ruta = url.removeprefix("sqlite:///")
        if ruta and ruta != ":memory:" and not ruta.startswith("file:"):
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _claves_ajenas(conexion, _):  # SQLite no comprueba las claves ajenas si no se le pide
            conexion.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def migrar(engine: Engine) -> None:
    """Crea o actualiza las tablas con las migraciones de Alembic (app/nucleo/migraciones)."""
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migraciones"))
    with engine.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, "head")


def fabrica_sesiones(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
