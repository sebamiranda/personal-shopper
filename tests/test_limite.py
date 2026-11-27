from datetime import date

import pytest

from src.contactos import cargar_parametros, dentro_del_limite


# C9029 tiene 3 avisos en el historial: 12/9, 20/9 y 29/9.
# Usa la base real: antes hay que correr `python src/db.py cargar`.
@pytest.mark.parametrize(
    "cliente_id, dia, esperado",
    [
        # Tiene 3 avisos en los 30 días anteriores: llegó al límite
        ("C9029", date(2026, 10, 7), False),
        # Borde: el aviso del 12/9 es el día 30 hacia atrás y todavía cuenta
        ("C9029", date(2026, 10, 12), False),
        # Un día después el aviso del 12/9 sale del período: quedan 2
        ("C9029", date(2026, 10, 13), True),
        # Sin avisos previos
        ("C0001", date(2026, 10, 5), True),
    ],
)
def test_dentro_del_limite(cliente_id, dia, esperado):
    assert dentro_del_limite(cliente_id, dia, cargar_parametros()) == esperado
