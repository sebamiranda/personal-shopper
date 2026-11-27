import pytest

from src.preferencias import guardar_preferencia, leer_preferencias

SIN_PREFERENCIAS = {"sin_fragancia": False, "marcas_rechazadas": []}


def test_cliente_sin_preferencias(tmp_path):
    ruta = tmp_path / "estado.db"
    assert leer_preferencias("C9003", ruta) == SIN_PREFERENCIAS


def test_guardar_sin_fragancia(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_preferencia("C9003", "sin_fragancia", "si", ruta)
    assert leer_preferencias("C9003", ruta) == {
        "sin_fragancia": True,
        "marcas_rechazadas": [],
    }


def test_dos_marcas_rechazadas_se_acumulan(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_preferencia("C9007", "marca_rechazada", "Marca A", ruta)
    guardar_preferencia("C9007", "marca_rechazada", "Marca B", ruta)
    assert leer_preferencias("C9007", ruta)["marcas_rechazadas"] == [
        "Marca A",
        "Marca B",
    ]


def test_marca_repetida_no_se_duplica(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_preferencia("C9007", "marca_rechazada", "Marca A", ruta)
    guardar_preferencia("C9007", "marca_rechazada", "marca a", ruta)
    assert leer_preferencias("C9007", ruta)["marcas_rechazadas"] == ["Marca A"]


def test_las_preferencias_de_un_cliente_no_afectan_a_otro(tmp_path):
    ruta = tmp_path / "estado.db"
    guardar_preferencia("C9003", "sin_fragancia", "si", ruta)
    assert leer_preferencias("C0001", ruta) == SIN_PREFERENCIAS


def test_tipo_invalido_falla_y_no_guarda(tmp_path):
    ruta = tmp_path / "estado.db"
    with pytest.raises(ValueError) as error:
        guardar_preferencia("C9003", "alergia", "si", ruta)
    # El mensaje nombra lo que intentó y lo que sí puede usar
    assert "alergia" in str(error.value)
    assert "sin_fragancia" in str(error.value)
    assert leer_preferencias("C9003", ruta) == SIN_PREFERENCIAS


def test_marca_rechazada_con_valor_vacio_falla_y_no_guarda(tmp_path):
    ruta = tmp_path / "estado.db"
    with pytest.raises(ValueError) as error:
        guardar_preferencia("C9007", "marca_rechazada", "  ", ruta)
    assert "marca_rechazada" in str(error.value)
    assert leer_preferencias("C9007", ruta) == SIN_PREFERENCIAS
