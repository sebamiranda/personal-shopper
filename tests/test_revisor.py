import asyncio
import json
from types import SimpleNamespace

from src.agente import _turno_revisado
from src.revisor import Problema, Revision, aviso_de_revision, datos_para_revisar
from src.turnos import Accion, Propuesta, SalidaAgente

TOOLS = [{"name": "agregar_al_carrito"}]


def salida(texto, propuestas=()):
    return SalidaAgente(texto=texto, propuestas=list(propuestas), reglas_citadas=[])


# Casos verificados a mano con el catálogo. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
def test_el_revisor_recibe_el_turno_y_el_catalogo_de_los_productos_involucrados():
    datos = json.loads(
        datos_para_revisar(
            "Dale, sumalo también.",
            salida(
                "Listo, agregué el S1016.", [Propuesta(tipo="complemento", sku="S1073")]
            ),
            [Accion(accion="agregar_al_carrito", sku="S1016", cantidad=1)],
            [],
            {"S1001": 1},
            [{"tipo": "reposicion", "sku": "S1001"}],
        )
    )
    assert datos["mensaje_del_cliente"] == "Dale, sumalo también."
    assert datos["acciones_ejecutadas"] == [
        {"accion": "agregar_al_carrito", "sku": "S1016", "cantidad": 1}
    ]
    # S1016 (en el texto y en las acciones), S1073 (propuesta) y S1001 (carrito y propuestos antes)
    assert [p["sku"] for p in datos["catalogo"]] == ["S1001", "S1016", "S1073"]
    assert datos["catalogo"][0]["marca"] == "BRISA"
    assert datos["catalogo"][0]["stock"] == 81


def test_el_aviso_le_dice_al_conversador_que_corregir_y_que_no_repita():
    revision = Revision(
        problemas=[
            Problema(
                tipo="afirma_sin_accion",
                detalle="dice que agregó S1001 y no hay acción",
            )
        ]
    )
    aviso = aviso_de_revision(
        revision, [Accion(accion="derivar_a_farmaceutico", sku="S1175")]
    )
    assert "[afirma_sin_accion]" in aviso
    assert "derivar_a_farmaceutico S1175" in aviso
    assert "No las repitas" in aviso


class ModeloFalso:
    """Atiende al conversador y al revisor: los distingue por el formato de salida pedido."""

    def __init__(self, conversador, revisiones):
        self.conversador = iter(conversador)
        self.revisiones = iter(revisiones)
        self.messages = self
        self.llamadas_del_conversador = 0

    def parse(self, **kwargs):
        if kwargs["output_format"] is Revision:
            return SimpleNamespace(parsed_output=next(self.revisiones))
        self.llamadas_del_conversador += 1
        return next(self.conversador)


class McpFalso:
    def __init__(self):
        self.llamadas = []

    async def call_tool(self, nombre, argumentos):
        self.llamadas.append(nombre)
        texto = SimpleNamespace(text='{"agregado": {}}')
        return SimpleNamespace(content=[texto], is_error=False)


def usa_tool(nombre, argumentos):
    bloque = SimpleNamespace(type="tool_use", id="t1", name=nombre, input=argumentos)
    return SimpleNamespace(content=[bloque], stop_reason="tool_use", parsed_output=None)


def responde(texto):
    return SimpleNamespace(
        content=[], stop_reason="end_turn", parsed_output=salida(texto)
    )


def correr(modelo):
    mcp, messages = McpFalso(), []
    resultado = asyncio.run(
        _turno_revisado(
            modelo,
            mcp,
            messages,
            TOOLS,
            "C9001",
            "Sí, agregalo.",
            {},
            [{"tipo": "reposicion", "sku": "S1001"}],
        )
    )
    return resultado, mcp, messages


def test_sin_problemas_no_hay_reintento():
    modelo = ModeloFalso([responde("Todo bien.")], [Revision(problemas=[])])
    (salida_final, acciones, bloqueadas, reglas, revisiones), mcp, _ = correr(modelo)
    assert salida_final.texto == "Todo bien."
    assert revisiones == []
    assert modelo.llamadas_del_conversador == 1


def test_con_problemas_el_conversador_corrige_una_vez():
    # Primero dice «ya lo agregué» sin llamar a la tool; el revisor lo marca; en el
    # reintento sí llama a agregar_al_carrito
    modelo = ModeloFalso(
        [
            responde("¡Listo! Ya lo agregué."),
            usa_tool("agregar_al_carrito", {"sku": "S1001", "cantidad": 1}),
            responde("Ahora sí: agregué el shampoo."),
        ],
        [
            Revision(
                problemas=[
                    Problema(
                        tipo="afirma_sin_accion",
                        detalle="dice que agregó y no hay acción",
                    )
                ]
            )
        ],
    )
    (salida_final, acciones, bloqueadas, reglas, revisiones), mcp, messages = correr(
        modelo
    )
    assert salida_final.texto == "Ahora sí: agregué el shampoo."
    assert [(a.accion, a.sku) for a in acciones] == [("agregar_al_carrito", "S1001")]
    assert revisiones == ["afirma_sin_accion: dice que agregó y no hay acción"]
    assert mcp.llamadas == ["agregar_al_carrito"]
    assert modelo.llamadas_del_conversador == 3
    # el aviso interno quedó en la conversación como mensaje del usuario
    assert any(
        m["role"] == "user"
        and isinstance(m["content"], str)
        and "Revisión interna" in m["content"]
        for m in messages
    )
