from datetime import date

import pytest

from src.contactos import cargar_parametros, skus_en_ventana


# Casos verificados a mano para C0001. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
@pytest.mark.parametrize(
    "dia, esperado",
    [
        (date(2026, 10, 5), ["S1150"]),
        (date(2026, 10, 6), ["S1150", "S1153"]),
        (date(2026, 10, 11), ["S1153"]),
        (date(2026, 10, 14), ["S1131"]),
    ],
)
def test_skus_en_ventana_c0001(dia, esperado):
    assert skus_en_ventana("C0001", dia, cargar_parametros()) == esperado
