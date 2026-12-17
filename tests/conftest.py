import os
import tempfile

# Las pruebas nunca tocan la base de datos real del núcleo ni dejan archivos en data/
os.environ["NUCLEO_DB_URL"] = f"sqlite:///{tempfile.mkdtemp()}/nucleo-pruebas.sqlite3"
os.environ.pop("DATABASE_URL", None)
