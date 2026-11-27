from datetime import date

from src.bajas import fecha_de_baja, guardar_baja


def test_cliente_sin_baja_devuelve_none(tmp_path):
    ruta = tmp_path / "estado.db"
    assert fecha_de_baja("C9012", ruta) is None


def test_guardar_y_leer_la_baja(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_baja("C9012", date(2026, 10, 10), "pidió no recibir más mensajes", ruta)
    assert fecha_de_baja("C9012", ruta) == date(2026, 10, 10)


def test_la_baja_de_un_cliente_no_afecta_a_otro(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_baja("C9012", date(2026, 10, 10), ruta=ruta)
    assert fecha_de_baja("C0001", ruta) is None


def test_con_dos_bajas_devuelve_la_mas_antigua(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_baja("C9012", date(2026, 10, 12), ruta=ruta)
    guardar_baja("C9012", date(2026, 10, 10), ruta=ruta)
    assert fecha_de_baja("C9012", ruta) == date(2026, 10, 10)
