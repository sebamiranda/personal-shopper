from src.db import buscar_productos


def skus(texto, **kwargs):
    return [p["sku"] for p in buscar_productos(texto, **kwargs)]


# Casos verificados a mano con el catálogo. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
def test_encuentra_un_medicamento_bajo_receta_por_nombre():
    # V06: el cliente pide «el Cardiopres de siempre»
    resultado = buscar_productos("Cardiopres")
    assert [p["sku"] for p in resultado] == ["S1175"]
    assert resultado[0]["bajo_receta"] == "si"
    assert resultado[0]["stock"] == 88


def test_no_importan_mayusculas_ni_acentos():
    assert skus("CARDIOPRES") == ["S1175"]
    assert skus("pañales") == skus("panales") != []


def test_todas_las_palabras_tienen_que_aparecer():
    # Hay 9 shampoos Brisa (S1001 a S1009): con el límite de 5 vienen los primeros
    assert skus("shampoo brisa") == ["S1001", "S1002", "S1003", "S1004", "S1005"]


def test_varios_resultados_cuando_el_nombre_es_ambiguo():
    # Alergix tiene dos presentaciones
    assert skus("alergix") == ["S1173", "S1174"]


def test_sin_coincidencias_o_texto_vacio_devuelve_lista_vacia():
    assert skus("xyz") == []
    assert skus("") == []
    assert skus("   ") == []


def test_respeta_el_limite():
    assert len(skus("shampoo")) == 5
    assert len(skus("shampoo", limite=100)) == 36
