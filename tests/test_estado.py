import pytest

from src.estado import (
    agregar_al_carrito,
    nuevo_estado,
    quitar_del_carrito,
    registrar_propuestas,
)
from src.turnos import Propuesta


def estado_con_propuesta(sku="S1071"):
    estado = nuevo_estado()
    registrar_propuestas(estado, [Propuesta(tipo="reposicion", sku=sku)])
    return estado


def test_estado_nuevo_esta_vacio():
    assert nuevo_estado() == {"carrito": {}, "propuestos": []}


def test_registrar_propuestas_guarda_tipo_y_sku():
    estado = estado_con_propuesta()
    assert estado["propuestos"] == [{"tipo": "reposicion", "sku": "S1071"}]


def test_agregar_un_producto_propuesto():
    estado = estado_con_propuesta()
    agregar_al_carrito(estado, "S1071", 1)
    assert estado["carrito"] == {"S1071": 1}


def test_agregar_dos_veces_suma_las_cantidades():
    estado = estado_con_propuesta()
    agregar_al_carrito(estado, "S1071", 1)
    agregar_al_carrito(estado, "S1071", 2)
    assert estado["carrito"] == {"S1071": 3}


def test_agregar_un_producto_no_propuesto_falla_y_no_toca_el_carrito():
    estado = estado_con_propuesta("S1001")
    with pytest.raises(ValueError) as error:
        agregar_al_carrito(estado, "S1099", 1)
    # El mensaje le tiene que dar al modelo lo que intentó y lo que sí puede usar
    assert "S1099" in str(error.value)
    assert "S1001" in str(error.value)
    assert estado["carrito"] == {}


@pytest.mark.parametrize("cantidad", [0, -1])
def test_cantidad_invalida_falla_y_no_toca_el_carrito(cantidad):
    estado = estado_con_propuesta()
    with pytest.raises(ValueError) as error:
        agregar_al_carrito(estado, "S1071", cantidad)
    # El mensaje tiene que mostrar el valor recibido para que el modelo lo corrija
    assert str(cantidad) in str(error.value)
    assert estado["carrito"] == {}


def test_quitar_un_producto_del_carrito_no_toca_los_demas():
    estado = estado_con_propuesta("S1071")
    registrar_propuestas(estado, [Propuesta(tipo="complemento", sku="S1150")])
    agregar_al_carrito(estado, "S1071", 3)
    agregar_al_carrito(estado, "S1150", 1)
    quitar_del_carrito(estado, "S1071")
    # Se saca el SKU entero (sin importar la cantidad) y el otro sigue ahí
    assert estado["carrito"] == {"S1150": 1}


def test_quitar_un_producto_que_no_esta_falla_y_no_toca_el_carrito():
    estado = estado_con_propuesta("S1071")
    agregar_al_carrito(estado, "S1071", 1)
    with pytest.raises(ValueError) as error:
        quitar_del_carrito(estado, "S1099")
    # El mensaje tiene que nombrar lo que intentó y lo que sí hay en el carrito
    assert "S1099" in str(error.value)
    assert "S1071" in str(error.value)
    assert estado["carrito"] == {"S1071": 1}
