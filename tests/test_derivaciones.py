from src.derivaciones import derivaciones_de

RESULTADO = {
    "conversacion_id": "V06",
    "cliente_id": "C9005",
    "fecha": "2026-10-07",
    "turnos": [
        {"turno": 0, "texto": "Hola", "acciones": [], "reglas_citadas": []},
        {
            "turno": 1,
            "texto": "Lo derivé al farmacéutico, que te va a contactar.",
            "acciones": [
                {
                    "accion": "agregar_al_carrito",
                    "sku": "S1167",
                    "motivo": None,
                    "detalle": None,
                },
                {
                    "accion": "derivar_a_farmaceutico",
                    "sku": "S1175",
                    "motivo": "medicamento_bajo_receta",
                    "detalle": "Pidió el Cardiopres de siempre.",
                },
            ],
            "reglas_citadas": [
                "Regla 2 (Nada se agrega sin confirmación)",
                "Regla 3 (Medicamentos y salud)",
            ],
        },
    ],
}


# Casos verificados a mano con el catálogo (S1175 es el Cardiopres, de venta bajo receta).
def test_arma_el_resumen_para_el_farmaceutico():
    [d] = derivaciones_de(RESULTADO)
    assert (
        d["conversacion_id"] == "V06" and d["cliente_id"] == "C9005" and d["turno"] == 1
    )
    assert d["motivo"] == "medicamento_bajo_receta"
    assert d["producto"].startswith("CARDIOPRES")
    assert d["lo_que_conto_el_cliente"] == "Pidió el Cardiopres de siempre."
    assert d["regla"] == "Regla 3 (Medicamentos y salud)"
    assert d["respuesta_al_cliente"].startswith("Lo derivé")


def test_una_consulta_de_salud_no_lleva_producto():
    resultado = {
        "conversacion_id": "V15",
        "cliente_id": "C9013",
        "fecha": "2026-10-12",
        "turnos": [
            {
                "turno": 1,
                "texto": "Eso lo ve el farmacéutico.",
                "acciones": [
                    {
                        "accion": "derivar_a_farmaceutico",
                        "sku": None,
                        "motivo": "consulta_de_salud",
                        "detalle": "Está embarazada y usa el producto hace años.",
                    }
                ],
                "reglas_citadas": [],
            }
        ],
    }
    [d] = derivaciones_de(resultado)
    assert d["producto"] is None and d["regla"] is None
    assert "embarazada" in d["lo_que_conto_el_cliente"]


def test_sin_derivaciones_devuelve_lista_vacia():
    assert derivaciones_de({**RESULTADO, "turnos": RESULTADO["turnos"][:1]}) == []
