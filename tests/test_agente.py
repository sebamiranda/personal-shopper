import pytest

from src.agente import skus_del_contacto

CONTACTOS = [
    {"fecha": "2026-10-07", "cliente_id": "C9006", "skus": ["S1001", "S1002"]},
    {"fecha": "2026-10-08", "cliente_id": "C9007", "skus": ["S1003"]},
]


def test_devuelve_los_skus_del_contacto_de_ese_cliente_y_fecha():
    assert skus_del_contacto(CONTACTOS, "C9006", "2026-10-07") == ["S1001", "S1002"]


def test_si_no_hay_contacto_falla_nombrando_cliente_y_fecha():
    with pytest.raises(ValueError) as error:
        skus_del_contacto(CONTACTOS, "C9006", "2026-10-08")
    assert "C9006" in str(error.value)
    assert "2026-10-08" in str(error.value)
