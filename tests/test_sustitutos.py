import pytest

from src.contactos import cargar_parametros
from src.db import sustitutos_de


def skus(sku, params=None):
    return [c["sku"] for c in sustitutos_de(sku, params or cargar_parametros())]


# Casos verificados a mano. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
def test_acondicionador_solo_750ml_y_ordenado_por_diferencia_de_precio():
    # S1011 (750 ml, $254,90). Los de 400 ml quedan fuera: el contenido se va a -47 %.
    # Primero los de $254,90 (diferencia 0) y después los de $204,90 (diferencia 50).
    # No filtra necesidad: los de color y liso también vienen, lo decide el agente.
    assert skus("S1011") == [
        "S1013",
        "S1015",
        "S1027",
        "S1029",
        "S1031",
        "S1043",
        "S1045",
        "S1047",
        "S1059",
        "S1061",
        "S1063",
    ]


def test_protector_solar_ordenado_y_sin_filtrar_fps():
    # S1115 (200 ml, $774,90): diferencias 0, 95 y 280. Vienen FPS 30 y 50 porque
    # la búsqueda no filtra FPS.
    assert skus("S1115") == [
        "S1113",
        "S1114",
        "S1108",
        "S1109",
        "S1110",
        "S1118",
        "S1119",
    ]


def test_panales_ordenados_por_diferencia_absoluta_y_no_por_mas_barato():
    # S1125 (48 un, $599,90): diferencias 0, 10 (más caros), 120, 150 y 160.
    # Los de $609,90 van antes que los de $479,90 aunque sean más caros.
    resultado = sustitutos_de("S1125", cargar_parametros())
    assert [c["precio"] for c in resultado] == (
        [599.9] * 4 + [609.9] * 5 + [479.9] * 5 + [449.9] * 5 + [439.9] * 5
    )
    # Desempate: a igual diferencia de precio, el más barato primero
    assert [c["sku"] for c in resultado][:9] == [
        "S1121",
        "S1123",
        "S1127",
        "S1129",
        "S1136",
        "S1138",
        "S1140",
        "S1142",
        "S1144",
    ]


def test_trae_los_datos_completos_del_candidato():
    primero = sustitutos_de("S1125", cargar_parametros())[0]
    assert primero["sku"] == "S1121"
    assert primero["necesidad"] == "pañal"
    assert primero["talle"] == "P"
    assert primero["stock"] > 0


def test_contenido_en_el_borde_exacto_entra():
    # S1125 tiene 48 un: ±25 % es 36 y 60, justo en el borde. Entran (inclusivo).
    resultado = skus("S1125")
    assert "S1120" in resultado  # 36 un
    assert "S1136" in resultado  # 60 un


def test_contenido_apenas_fuera_del_borde_no_entra():
    params = cargar_parametros()
    params["busqueda_de_sustitutos"]["tolerancia_contenido"] = 0.24
    resultado = skus("S1125", params)
    assert "S1120" not in resultado
    assert "S1136" not in resultado
    assert "S1121" in resultado  # 48 un, sigue entrando


def test_precio_igual_al_original_entra_y_mas_caro_no_con_tope_cero():
    params = cargar_parametros()
    params["busqueda_de_sustitutos"]["precio_maximo_sobre"] = 0
    resultado = skus("S1125", params)
    assert "S1121" in resultado  # $599,90, igual al original
    assert "S1136" not in resultado  # $609,90, más caro


def test_no_se_devuelve_a_si_mismo():
    # S1121 tiene stock: sin la exclusión explícita aparecería en su propia lista
    assert "S1121" not in skus("S1121")


@pytest.mark.parametrize(
    "sku",
    [
        "S1171",  # medicamento de venta libre sin stock
        "S1157",  # leche infantil sin stock
        "S9999",  # no existe
    ],
)
def test_sin_sustitutos_devuelve_lista_vacia(sku):
    assert sustitutos_de(sku, cargar_parametros()) == []
