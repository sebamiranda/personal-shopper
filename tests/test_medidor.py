from types import SimpleNamespace

import pytest

from src.medidor import Medidor, costo_usd, sumar_resumenes


def test_costo_con_la_tarifa_base():
    # Haiku 5.5, prompts de hasta 100.000 tokens: $0,10 por millón de entrada,
    # $0,50 de salida y $0,01 de lectura de caché
    assert costo_usd(100_000, 0) == pytest.approx(0.01)
    assert costo_usd(0, 1_000_000) == pytest.approx(0.50)
    assert costo_usd(0, 0, cache_lectura=100_000) == pytest.approx(0.001)
    # 2.000 tokens de entrada y 500 de salida: 0,0002 + 0,00025
    assert costo_usd(2_000, 500) == pytest.approx(0.00045)


def test_con_mas_de_100_mil_tokens_de_prompt_todo_se_cobra_a_la_tarifa_alta():
    # En el límite exacto (100.000) todavía es la tarifa base
    assert costo_usd(100_000, 0) == pytest.approx(0.01)
    # Con 100.001 pasa a $0,50 por millón de entrada y $2,50 de salida
    assert costo_usd(100_001, 1_000) == pytest.approx(
        100_001 * 0.50 / 1e6 + 1_000 * 2.50 / 1e6
    )
    # El prompt cuenta lo que se lee de la caché
    assert costo_usd(1_000, 0, cache_lectura=100_000) == pytest.approx(
        1_000 * 0.50 / 1e6 + 100_000 * 0.05 / 1e6
    )


class ModeloFalso:
    def __init__(self, respuestas):
        self.respuestas = iter(respuestas)
        self.messages = self
        self.pedidos = []

    def parse(self, **pedido):
        self.pedidos.append(pedido)
        return next(self.respuestas)


def respuesta(entrada, salida):
    return SimpleNamespace(
        usage=SimpleNamespace(input_tokens=entrada, output_tokens=salida)
    )


def test_registra_cada_llamada_y_devuelve_la_respuesta_tal_cual():
    esperada = respuesta(2_000, 500)
    modelo = ModeloFalso([esperada])
    medidor = Medidor()
    assert medidor.llamar(modelo, "conversador", model="m", messages=[]) is esperada
    assert modelo.pedidos == [{"model": "m", "messages": []}]
    llamada = medidor.llamadas[0]
    assert (llamada["agente"], llamada["entrada"], llamada["salida"]) == (
        "conversador",
        2_000,
        500,
    )
    assert llamada["costo_usd"] == pytest.approx(0.00045)
    assert llamada["segundos"] >= 0


def test_sin_datos_de_uso_cuenta_ceros():
    medidor = Medidor()
    medidor.llamar(ModeloFalso([SimpleNamespace()]), "revisor")
    assert medidor.llamadas[0]["entrada"] == 0
    assert medidor.llamadas[0]["costo_usd"] == 0


def test_el_resumen_separa_por_agente_y_respeta_el_desde():
    modelo = ModeloFalso(
        [respuesta(1_000, 100), respuesta(2_000, 200), respuesta(3_000, 300)]
    )
    medidor = Medidor()
    medidor.llamar(modelo, "conversador")
    desde = len(medidor.llamadas)
    medidor.llamar(modelo, "conversador")
    medidor.llamar(modelo, "revisor")
    resumen = medidor.resumen(desde)
    assert resumen["llamadas"] == 2
    assert resumen["entrada"] == 5_000
    assert resumen["salida"] == 500
    assert resumen["por_agente"]["conversador"]["entrada"] == 2_000
    assert resumen["por_agente"]["revisor"]["salida"] == 300
    assert resumen["costo_usd"] == pytest.approx(
        5_000 * 0.10 / 1e6 + 500 * 0.50 / 1e6, abs=1e-6
    )


def test_sumar_resumenes_de_varios_turnos():
    modelo = ModeloFalso(
        [respuesta(1_000, 100), respuesta(1_000, 100), respuesta(2_000, 200)]
    )
    medidor = Medidor()
    resumenes = []
    for agente in ("conversador", "revisor", "conversador"):
        desde = len(medidor.llamadas)
        medidor.llamar(modelo, agente)
        resumenes.append(medidor.resumen(desde))
    total = sumar_resumenes(resumenes)
    assert total["llamadas"] == 3
    assert total["entrada"] == 4_000
    assert total["por_agente"]["conversador"]["llamadas"] == 2
    assert total["por_agente"]["revisor"]["llamadas"] == 1


class McpFalso:
    async def call_tool(self, nombre, argumentos):
        return SimpleNamespace(content=[], is_error=False)


def test_mide_el_tiempo_de_cada_tool_sin_mezclarlo_con_el_de_los_agentes():
    import asyncio

    modelo = ModeloFalso([respuesta(1_000, 100)])
    medidor = Medidor()
    medidor.llamar(modelo, "conversador")
    desde = 0
    resultado = asyncio.run(
        medidor.llamar_tool(McpFalso(), "agregar_al_carrito", {"sku": "S1001"})
    )
    asyncio.run(medidor.llamar_tool(McpFalso(), "agregar_al_carrito", {"sku": "S1016"}))
    asyncio.run(medidor.llamar_tool(McpFalso(), "consultar_producto", {"sku": "S1001"}))
    assert resultado.is_error is False
    resumen = medidor.resumen(desde)
    assert resumen["llamadas"] == 1  # solo cuenta las llamadas al modelo
    assert resumen["por_tool"]["agregar_al_carrito"]["llamadas"] == 2
    assert resumen["por_tool"]["consultar_producto"]["llamadas"] == 1
    total = sumar_resumenes([resumen, resumen])
    assert total["por_tool"]["agregar_al_carrito"]["llamadas"] == 4
