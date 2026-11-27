from src.turnos import Accion, accion_de


def test_agregar_al_carrito_es_una_accion_con_sku_y_cantidad():
    assert accion_de("agregar_al_carrito", {"sku": "S1001", "cantidad": 2}) == Accion(
        accion="agregar_al_carrito", sku="S1001", cantidad=2
    )


def test_guardar_preferencia_lleva_tipo_y_valor():
    accion = accion_de(
        "guardar_preferencia", {"tipo": "marca_rechazada", "valor": "Marca A"}
    )
    assert accion == Accion(
        accion="guardar_preferencia", tipo="marca_rechazada", valor="Marca A"
    )


def test_derivar_lleva_el_motivo_y_el_sku():
    accion = accion_de(
        "derivar_a_farmaceutico",
        {
            "motivo": "medicamento_bajo_receta",
            "detalle": "pide su remedio",
            "sku": "S1176",
        },
    )
    assert accion == Accion(
        accion="derivar_a_farmaceutico",
        motivo="medicamento_bajo_receta",
        sku="S1176",
        detalle="pide su remedio",
    )


def test_la_baja_lleva_el_motivo():
    accion = accion_de("registrar_baja_contacto", {"motivo": "no quiere más mensajes"})
    assert accion == Accion(
        accion="registrar_baja_contacto", motivo="no quiere más mensajes"
    )


def test_las_consultas_no_son_acciones():
    assert accion_de("consultar_producto", {"sku": "S1001"}) is None
    assert accion_de("consultar_preferencias", {}) is None
