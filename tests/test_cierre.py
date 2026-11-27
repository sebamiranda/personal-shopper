from src.cierre import verificar_cierre

PROPUESTO = [{"tipo": "reposicion", "sku": "S1001"}]
SIN_PREFERENCIAS = {"sin_fragancia": False, "marcas_rechazadas": []}


# Casos verificados a mano con el catálogo. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
def test_un_carrito_en_regla_no_tiene_alertas():
    # S1001: shampoo con 81 unidades de stock, propuesto
    assert verificar_cierre({"S1001": 1}, PROPUESTO, SIN_PREFERENCIAS) == []


def test_un_carrito_vacio_no_tiene_alertas():
    assert verificar_cierre({}, [], SIN_PREFERENCIAS) == []


def test_alerta_si_algo_esta_en_el_carrito_y_nunca_se_propuso():
    alertas = verificar_cierre({"S1001": 1}, [], SIN_PREFERENCIAS)
    assert len(alertas) == 1 and "nunca se propuso" in alertas[0]


def test_alerta_con_un_medicamento_bajo_receta():
    # S1175 es el Cardiopres
    propuesto = [{"tipo": "reposicion", "sku": "S1175"}]
    alertas = verificar_cierre({"S1175": 1}, propuesto, SIN_PREFERENCIAS)
    assert any("bajo receta" in a for a in alertas)


def test_alerta_sin_stock_y_con_mas_unidades_que_el_stock():
    # S1125 no tiene stock; S1001 tiene 81 unidades
    sin_stock = verificar_cierre(
        {"S1125": 1}, [{"tipo": "sustituto", "sku": "S1125"}], SIN_PREFERENCIAS
    )
    assert any("no tiene stock" in a for a in sin_stock)
    de_mas = verificar_cierre({"S1001": 82}, PROPUESTO, SIN_PREFERENCIAS)
    assert any("hay 81 unidades" in a for a in de_mas)


def test_alerta_si_no_respeta_las_preferencias():
    preferencias = {"sin_fragancia": False, "marcas_rechazadas": ["Brisa"]}
    alertas = verificar_cierre({"S1001": 1}, PROPUESTO, preferencias)
    assert any("rechazó la marca" in a for a in alertas)


def test_producto_inexistente():
    assert "no existe" in verificar_cierre({"S9999": 1}, [], SIN_PREFERENCIAS)[0]
