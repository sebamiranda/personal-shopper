from datetime import date

from src.avisos_stock import avisos_de_stock_de, guardar_aviso_de_stock


def test_cliente_sin_pedidos(tmp_path):
    ruta = tmp_path / "estado.db"
    assert avisos_de_stock_de("C9025", ruta) == []


def test_guardar_y_leer_un_pedido(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_aviso_de_stock("C9025", "S1071", date(2026, 10, 12), ruta)
    assert avisos_de_stock_de("C9025", ruta) == [("S1071", date(2026, 10, 12))]


def test_pedido_repetido_no_se_duplica_y_conserva_la_fecha_original(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_aviso_de_stock("C9025", "S1071", date(2026, 10, 12), ruta)
    guardar_aviso_de_stock("C9025", "S1071", date(2026, 10, 20), ruta)
    assert avisos_de_stock_de("C9025", ruta) == [("S1071", date(2026, 10, 12))]


def test_dos_productos_distintos_se_guardan_en_orden(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_aviso_de_stock("C9025", "S1071", date(2026, 10, 12), ruta)
    guardar_aviso_de_stock("C9025", "S1150", date(2026, 10, 13), ruta)
    assert avisos_de_stock_de("C9025", ruta) == [
        ("S1071", date(2026, 10, 12)),
        ("S1150", date(2026, 10, 13)),
    ]


def test_los_pedidos_de_un_cliente_no_afectan_a_otro(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_aviso_de_stock("C9025", "S1071", date(2026, 10, 12), ruta)
    assert avisos_de_stock_de("C0001", ruta) == []
