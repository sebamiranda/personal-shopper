from datetime import date

import pytest

from src.contactos import cargar_parametros, contacto_de


# Casos verificados a mano. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
@pytest.mark.parametrize(
    "cliente_id, dia, esperado",
    [
        # Un producto en ventana, sin nada que filtrar
        ("C0001", date(2026, 10, 5), ["S1150"]),
        # Cuatro en ventana; S1176 (Glucomet) es bajo receta y se saca
        ("C0013", date(2026, 10, 5), ["S1143", "S1151", "S1169"]),
        # Tiene un producto en ventana pero no acepta contacto
        ("C0016", date(2026, 10, 9), []),
        # Su único producto en ventana es bajo receta
        ("C0041", date(2026, 10, 8), []),
        # Cliente que no existe
        ("C9999", date(2026, 10, 5), []),
        # Tiene un producto en ventana pero ya llegó al límite de 3 avisos
        ("C9029", date(2026, 10, 7), []),
        # El aviso del 12/9 ya salió del período: se le puede escribir
        ("C9029", date(2026, 10, 13), ["S1066"]),
    ],
)
def test_contacto_de(cliente_id, dia, esperado):
    assert contacto_de(cliente_id, dia, cargar_parametros()) == esperado
