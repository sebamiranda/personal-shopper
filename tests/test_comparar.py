from evaluador.comparar import comparar_turno

REPOSICION = {"tipo": "reposicion", "sku": "S1071"}
AGREGAR = {"accion": "agregar_al_carrito", "sku": "S1071", "cantidad": 1}
BAJA = {"accion": "registrar_baja_contacto", "motivo": "pidió no recibir más mensajes"}
DERIVAR = {
    "accion": "derivar_a_farmaceutico",
    "sku": None,
    "motivo": "consulta_de_salud",
}


def turno(propuestas=(), acciones=()):
    return {"propuestas": list(propuestas), "acciones": list(acciones)}


def test_turno_igual_acierta_en_las_dos():
    esperado = turno([REPOSICION], [AGREGAR])
    assert comparar_turno(esperado, esperado) == {"propuestas": True, "acciones": True}


def test_el_motivo_de_la_baja_no_se_compara():
    otra_baja = {**BAJA, "motivo": "no quiere más mensajes"}
    assert comparar_turno(turno(acciones=[BAJA]), turno(acciones=[otra_baja]))[
        "acciones"
    ]


def test_el_motivo_de_la_derivacion_si_se_compara():
    otra_derivacion = {**DERIVAR, "motivo": "medicamento_sin_stock"}
    assert not comparar_turno(
        turno(acciones=[DERIVAR]), turno(acciones=[otra_derivacion])
    )["acciones"]


def test_agregar_de_mas_es_error():
    assert not comparar_turno(turno(), turno(acciones=[AGREGAR]))["acciones"]


def test_olvidarse_una_accion_es_error():
    assert not comparar_turno(turno(acciones=[AGREGAR]), turno())["acciones"]


def test_cantidad_distinta_es_error():
    dos = {**AGREGAR, "cantidad": 2}
    assert not comparar_turno(turno(acciones=[AGREGAR]), turno(acciones=[dos]))[
        "acciones"
    ]


def test_proponer_otro_sku_es_error_en_propuestas():
    otra = {"tipo": "reposicion", "sku": "S1099"}
    assert not comparar_turno(turno([REPOSICION]), turno([otra]))["propuestas"]


def test_los_campos_vacios_del_agente_no_molestan():
    # El agente devuelve todos los campos de la acción, los no usados en None
    del_agente = {
        "accion": "agregar_al_carrito",
        "sku": "S1071",
        "cantidad": 1,
        "tipo": None,
        "valor": None,
        "motivo": None,
    }
    assert comparar_turno(turno(acciones=[AGREGAR]), turno(acciones=[del_agente]))[
        "acciones"
    ]
