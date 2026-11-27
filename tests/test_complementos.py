import pytest

from src.complementos import complementos_de, subcategorias_habituales
from src.contactos import cargar_parametros
from src.db import candidatos_de_complemento


def skus(sku, params=None):
    return [
        c["sku"] for c in candidatos_de_complemento(sku, params or cargar_parametros())
    ]


# Casos verificados a mano. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
def test_candidatos_ordenados_por_confianza():
    # S1001 aparece en 130 tickets: S1016 junto en 20 (15,4 %) y S1073 en 10 (7,7 %)
    resultado = candidatos_de_complemento("S1001", cargar_parametros())
    assert [c["sku"] for c in resultado] == ["S1016", "S1073"]
    assert [c["tickets_juntos"] for c in resultado] == [20, 10]
    assert resultado[0]["confianza"] == pytest.approx(20 / 130)


def test_tickets_minimos_deja_afuera_los_que_juntan_menos_de_5():
    # S1021: S1016 junto en 7 tickets y S1060 en 5 (justo el mínimo, entra);
    # el resto aparece menos de 5 veces
    assert skus("S1021") == ["S1016", "S1060"]


def test_solo_otras_subcategorias():
    # S1150 son toallitas; todos sus complementos son pañales
    resultado = candidatos_de_complemento("S1150", cargar_parametros())
    assert {c["subcategoria"] for c in resultado} == {"pañales"}


def test_se_descarta_despues_de_los_cinco_y_puede_devolver_menos():
    # Los cinco de mayor confianza de S1143 son S1151, S1146, S1155, S1147 y S1145.
    # S1155 es leche infantil: se descarta después, así que quedan cuatro (no se
    # reemplaza por un sexto)
    assert skus("S1143") == ["S1151", "S1146", "S1147", "S1145"]


def test_no_devuelve_productos_sin_stock_medicamentos_ni_leches():
    resultado = candidatos_de_complemento("S1143", cargar_parametros())
    assert all(c["stock"] > 0 for c in resultado)
    assert all(c["es_medicamento"] == "no" for c in resultado)
    assert all(c["subcategoria"] != "leche_infantil" for c in resultado)


def test_producto_sin_compras_devuelve_lista_vacia():
    assert skus("S9999") == []


def test_subcategorias_habituales_de_un_cliente():
    # C0010 tiene algún producto con 3 compras o más en estas subcategorías
    assert {"acondicionador", "shampoo"} <= subcategorias_habituales(
        "C0010", cargar_parametros()
    )


@pytest.mark.parametrize(
    "cliente_id, esperado",
    [
        # C0006 compra desodorante habitualmente, acondicionador no
        ("C0006", {"S1016": False, "S1073": True}),
        # C0010 compra acondicionador habitualmente, desodorante no
        ("C0010", {"S1016": True, "S1073": False}),
    ],
)
def test_ya_lo_compra_habitualmente(cliente_id, esperado):
    resultado = complementos_de(cliente_id, "S1001", cargar_parametros())
    assert {c["sku"]: c["ya_lo_compra_habitualmente"] for c in resultado} == esperado
