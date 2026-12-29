from app.nucleo import tarjeta_video as t


def test_voz_solo_nombre_de_pila():
    f = t.guion("Encarna López", "tu hermana Inmaculada", ["Higiene hidra facial"])
    assert f[0] == "Para Encarna."
    assert "López" not in " ".join(f)
    assert "Higiene hidra facial".lower() in f[2].lower()


def test_codigo_cinco_cifras():
    assert all(t.codigo_valido(t.codigo_5()) for _ in range(50))


def test_video_sin_voz(monkeypatch):
    monkeypatch.delenv("GOOGLE_TTS_CREDENTIALS", raising=False)
    mp4 = t.generar("Ana Ruiz", "Luis", ["Masaje", "Facial"], "12345", "29/12/2026", "29/03/2027")
    assert mp4[4:8] == b"ftyp"
