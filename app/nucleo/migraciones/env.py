"""Entorno de Alembic. El núcleo pasa su conexión en config.attributes["connection"];
desde la línea de comandos (alembic.ini) se usa la URL del entorno."""

from alembic import context

from app.nucleo.db import crear_engine, url_desde_entorno
from app.nucleo.modelos import Base

config = context.config
objetivo = Base.metadata


def _ejecutar(conexion) -> None:
    context.configure(connection=conexion, target_metadata=objetivo,
                      render_as_batch=conexion.dialect.name == "sqlite", compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


conexion = config.attributes.get("connection")
if conexion is not None:
    _ejecutar(conexion)
else:
    with crear_engine(url_desde_entorno()).connect() as c:
        _ejecutar(c)
        c.commit()
