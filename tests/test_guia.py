"""Guía de uso de la app del equipo: texto, capturas y que se pueda abrir dentro de la propia app."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

GUIA = Path(__file__).resolve().parent.parent / "app" / "equipo"


def test_guia_tiene_todas_sus_capturas():
    md = (GUIA / "guia" / "guia.md").read_text(encoding="utf-8")
    assert md.count("\n## ") >= 10 and md.count("\n### ") > 150
    faltan = [n for n in re.findall(r"\]\(guia/([\w-]+\.webp)\)", md) if not (GUIA / "guia" / n).exists()]
    assert not faltan


def test_guia_se_puede_enmarcar_solo_ella():
    c = TestClient(app)
    assert c.get("/equipo/guia.html").headers["X-Frame-Options"] == "SAMEORIGIN"
    assert c.get("/salud").headers["X-Frame-Options"] == "DENY"
