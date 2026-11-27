from src.db import producto

CAMPOS = {
    "sku",
    "descripcion",
    "categoria",
    "subcategoria",
    "marca",
    "variante",
    "contenido",
    "unidad",
    "necesidad",
    "fragancia",
    "talle",
    "etapa",
    "fps",
    "es_medicamento",
    "bajo_receta",
    "precio",
    "stock",
}


def test_producto_trae_todos_los_campos_del_catalogo_y_el_stock():
    assert set(producto("S1176")) == CAMPOS


def test_producto_conocido_es_bajo_receta():
    # S1176 (Glucomet) es bajo receta, según tus tests de contacto_de
    assert producto("S1176")["bajo_receta"].lower() == "si"


def test_el_stock_es_un_entero_no_negativo():
    stock = producto("S1176")["stock"]
    assert isinstance(stock, int) and stock >= 0


def test_sku_que_no_existe_devuelve_none():
    assert producto("S9999") is None
