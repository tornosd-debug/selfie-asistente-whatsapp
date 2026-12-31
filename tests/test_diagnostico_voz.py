from app.nucleo.diagnostico_voz import firma_zadarma


def test_firma_zadarma_ejemplo_estable():
    # base64 de un hex de 40 caracteres = 56 caracteres; depende de método, parámetros y secreto
    f = firma_zadarma("/v1/info/balance/", {}, "secreto")
    assert len(f) == 56
    assert f != firma_zadarma("/v1/info/balance/", {}, "otro")
    assert f != firma_zadarma("/v1/sip/", {}, "secreto")


def test_main_importa():
    import app.main  # noqa: F401  (arrancar no debe fallar por una dependencia que falte)
