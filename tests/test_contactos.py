from datetime import date

import pytest

from src.contactos import (
    Ciclo,
    calcular_ciclo,
    cargar_parametros,
    redondear_mitad_abajo,
)

PARAMS = {
    "ciclo_de_recompra": {"compras_minimas": 3},
    "ventana_de_contacto": {"dias_antes": 2, "dias_despues": 5},
}


@pytest.mark.parametrize(
    "entrada, esperado", [(12.3, 12), (12.5, 12), (12.7, 13), (13.5, 13)]
)
def test_redondear_mitad_abajo(entrada, esperado):
    assert redondear_mitad_abajo(entrada) == esperado


def test_ciclo_con_mitad_justa():
    # Intervalos de 11 y 12 días, 1 unidad cada vez -> mediana 11,5 (caso límite del redondeo)
    compras = [(date(2026, 9, 4), 1), (date(2026, 9, 15), 1), (date(2026, 9, 27), 1)]
    assert calcular_ciclo(compras, PARAMS) == Ciclo(
        ciclo=11.5,
        proxima_compra=date(2026, 10, 8),
        ventana_inicio=date(2026, 10, 6),
        ventana_fin=date(2026, 10, 13),
    )


def test_las_unidades_de_la_primera_compra_dividen_el_intervalo():
    # 20 días / 2 unidades = 10 ; 30 días / 1 unidad = 30 ; mediana = 20
    compras = [(date(2026, 1, 1), 2), (date(2026, 1, 21), 1), (date(2026, 2, 20), 1)]
    resultado = calcular_ciclo(compras, PARAMS)
    assert resultado.ciclo == 20
    assert resultado.proxima_compra == date(2026, 3, 12)


def test_menos_de_tres_compras_no_hay_ciclo():
    compras = [(date(2026, 9, 4), 1), (date(2026, 9, 15), 1)]
    assert calcular_ciclo(compras, PARAMS) is None


def test_lineas_del_mismo_dia_cuentan_como_una_compra():
    # Tres filas pero solo dos días distintos -> no alcanza para un ciclo
    compras = [(date(2026, 9, 4), 1), (date(2026, 9, 15), 1), (date(2026, 9, 15), 1)]
    assert calcular_ciclo(compras, PARAMS) is None


def test_los_parametros_reales_coinciden_con_los_del_test():
    params = cargar_parametros()
    assert params["ciclo_de_recompra"]["compras_minimas"] == 3
    assert params["ventana_de_contacto"]["dias_antes"] == 2
    assert params["ventana_de_contacto"]["dias_despues"] == 5
