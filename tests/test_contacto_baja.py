from datetime import date

from src.contactos import cargar_parametros, contacto_de


def test_la_baja_corta_los_contactos_desde_el_dia_siguiente(monkeypatch):
    monkeypatch.setattr(
        "src.contactos.fecha_de_baja", lambda cliente_id: date(2026, 10, 10)
    )
    params = cargar_parametros()
    # El mismo día de la baja todavía se contacta (de ahí nace V14)
    assert contacto_de("C9012", date(2026, 10, 10), params) != []
    # Desde el día siguiente, no
    assert contacto_de("C9012", date(2026, 10, 11), params) == []
    assert contacto_de("C9012", date(2026, 10, 13), params) == []


def test_sin_baja_se_contacta_normalmente(monkeypatch):
    monkeypatch.setattr("src.contactos.fecha_de_baja", lambda cliente_id: None)
    assert contacto_de("C0001", date(2026, 10, 5), cargar_parametros()) == ["S1150"]
