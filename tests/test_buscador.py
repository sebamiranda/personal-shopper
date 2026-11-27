import asyncio
import json
from types import SimpleNamespace

from src.buscador import (
    TOOL_ELEGIR_CANDIDATO,
    Eleccion,
    correr_buscador,
    herramientas_por_agente,
    validar_eleccion,
)
from src.complementos import complementos_de
from src.contactos import cargar_parametros
from src.db import sustitutos_de

SIN_PREFERENCIAS = {"sin_fragancia": False, "marcas_rechazadas": []}


def candidatos_de_sustitutos(sku):
    return {c["sku"]: c for c in sustitutos_de(sku, cargar_parametros())}


def validar(base, elegido, preferencias=None, carrito=()):
    return validar_eleccion(
        "sustituto",
        base,
        elegido,
        candidatos_de_sustitutos(base),
        preferencias or SIN_PREFERENCIAS,
        carrito,
    )


# Casos verificados a mano con el catálogo. Usa la base real: antes hay que correr
# `python src/db.py cargar`.
def test_sustituto_de_panales_tiene_que_ser_del_mismo_talle():
    # S1125 es talle G sin stock: S1140 es talle G, S1121 es talle P
    assert validar("S1125", "S1140") is None
    assert "talle P" in validar("S1125", "S1121")


def test_sustituto_tiene_que_servir_para_lo_mismo():
    # S1011 es un acondicionador para rizos: S1027 es para rizos, S1013 para color
    assert validar("S1011", "S1027") is None
    assert "color" in validar("S1011", "S1013")


def test_sustituto_de_solar_con_fps_igual_o_mayor():
    # S1115 es FPS 50+: S1119 es 50+ (sirve), S1114 es 50 y S1113 es 30 (no sirven)
    assert validar("S1115", "S1119") is None
    assert "FPS 50" in validar("S1115", "S1114")
    assert "FPS 30" in validar("S1115", "S1113")


def test_sustituto_respeta_las_preferencias():
    # Si rechazó Nativa, S1027 (rizos, Nativa) no sirve y S1043 (rizos, Alborada) sí
    preferencias = {"sin_fragancia": False, "marcas_rechazadas": ["Nativa"]}
    assert "rechazó la marca" in validar("S1011", "S1027", preferencias)
    assert validar("S1011", "S1043", preferencias) is None


def test_un_sku_que_no_vino_de_las_tools_se_rechaza():
    assert "no figura entre los candidatos" in validar("S1125", "S1001")


def test_no_elegir_nada_es_valido():
    assert validar("S1125", None) is None


def candidatos_de_complementos(cliente, sku):
    return {c["sku"]: c for c in complementos_de(cliente, sku, cargar_parametros())}


def test_complemento_de_una_subcategoria_que_ya_compra_se_rechaza():
    # C0010 compra acondicionador habitualmente y desodorante no
    candidatos = candidatos_de_complementos("C0010", "S1001")
    assert "ya compra habitualmente" in validar_eleccion(
        "complemento", "S1001", "S1016", candidatos, SIN_PREFERENCIAS, {}
    )
    assert (
        validar_eleccion(
            "complemento", "S1001", "S1073", candidatos, SIN_PREFERENCIAS, {}
        )
        is None
    )


def test_complemento_que_ya_esta_en_el_carrito_se_rechaza():
    candidatos = candidatos_de_complementos("C0010", "S1001")
    assert "ya está en el carrito" in validar_eleccion(
        "complemento", "S1001", "S1073", candidatos, SIN_PREFERENCIAS, {"S1073": 1}
    )


def test_el_conversador_no_busca_y_el_buscador_solo_lee():
    tools = [
        {"name": n}
        for n in (
            "agregar_al_carrito",
            "buscar_sustitutos",
            "buscar_complementos",
            "consultar_producto",
            "consultar_preferencias",
            "derivar_a_farmaceutico",
        )
    ]
    conversador, buscador = herramientas_por_agente(tools)
    assert {t["name"] for t in conversador} == {
        "agregar_al_carrito",
        "consultar_producto",
        "consultar_preferencias",
        "derivar_a_farmaceutico",
        "elegir_candidato",
    }
    assert {t["name"] for t in buscador} == {
        "buscar_sustitutos",
        "buscar_complementos",
        "consultar_producto",
        "consultar_preferencias",
    }
    assert TOOL_ELEGIR_CANDIDATO["name"] == "elegir_candidato"


class ModeloFalso:
    def __init__(self, respuestas):
        self.respuestas = iter(respuestas)
        self.messages = self

    def parse(self, **kwargs):
        return next(self.respuestas)


class McpFalso:
    """Devuelve lo que devolvería buscar_sustitutos para S1125."""

    def __init__(self):
        self.llamadas = []

    async def call_tool(self, nombre, argumentos):
        self.llamadas.append(nombre)
        candidatos = sustitutos_de("S1125", cargar_parametros())
        texto = SimpleNamespace(text=json.dumps({"candidatos": candidatos}))
        return SimpleNamespace(content=[texto], is_error=False)


def busca():
    bloque = SimpleNamespace(
        type="tool_use", id="t1", name="buscar_sustitutos", input={"sku": "S1125"}
    )
    return SimpleNamespace(content=[bloque], stop_reason="tool_use", parsed_output=None)


def elige(sku, motivo="porque sí"):
    return SimpleNamespace(
        content=[],
        stop_reason="end_turn",
        parsed_output=Eleccion(sku=sku, motivo=motivo),
    )


def correr(modelo):
    mcp = McpFalso()
    resultado = asyncio.run(
        correr_buscador(
            modelo,
            mcp,
            [{"name": "buscar_sustitutos"}],
            "sustituto",
            "S1125",
            SIN_PREFERENCIAS,
            {},
        )
    )
    return resultado, mcp


def test_el_buscador_consulta_elige_y_el_codigo_lo_acepta():
    resultado, mcp = correr(ModeloFalso([busca(), elige("S1140", "mismo talle G")]))
    assert mcp.llamadas == ["buscar_sustitutos"]
    assert resultado["sku"] == "S1140"
    assert resultado["motivo"] == "mismo talle G"
    assert resultado["producto"]["marca"] == "BEBITO"
    assert resultado["producto"]["talle"] == "G"


def test_si_el_codigo_rechaza_la_eleccion_el_buscador_corrige_una_vez():
    # Primero elige S1121 (talle P): el código lo rechaza; en el segundo intento elige S1140
    resultado, _ = correr(ModeloFalso([busca(), elige("S1121"), elige("S1140")]))
    assert resultado["sku"] == "S1140"


def test_si_insiste_con_una_eleccion_invalida_no_se_propone_nada():
    resultado, _ = correr(ModeloFalso([busca(), elige("S1121"), elige("S1123")]))
    assert resultado["sku"] is None
    assert "Ninguno de los candidatos cumple" in resultado["motivo"]


def test_el_buscador_puede_decir_que_ninguno_sirve():
    resultado, _ = correr(ModeloFalso([busca(), elige(None, "no hay talle G")]))
    assert resultado == {"tipo": "sustituto", "sku": None, "motivo": "no hay talle G"}


def test_el_conversador_pide_el_sustituto_a_traves_de_elegir_candidato():
    from src.agente import _turno
    from src.turnos import SalidaAgente

    pedido = SimpleNamespace(
        type="tool_use",
        id="t9",
        name="elegir_candidato",
        input={"tipo": "sustituto", "sku": "S1125"},
    )
    uso = SimpleNamespace(content=[pedido], stop_reason="tool_use", parsed_output=None)
    final = SimpleNamespace(
        content=[],
        stop_reason="end_turn",
        parsed_output=SalidaAgente(texto="ok", propuestas=[], reglas_citadas=[]),
    )
    pedidos_al_buscador = []

    async def buscador(tipo, sku):
        pedidos_al_buscador.append((tipo, sku))
        return {"tipo": tipo, "sku": "S1140", "motivo": "mismo talle"}

    mcp, messages = McpFalso(), []
    asyncio.run(
        _turno(
            ModeloFalso([uso, final]),
            mcp,
            messages,
            [{"name": "elegir_candidato"}],
            "C9002",
            buscador=buscador,
        )
    )
    assert pedidos_al_buscador == [("sustituto", "S1125")]
    assert mcp.llamadas == []  # no es una tool del servidor
    resultado = messages[1]["content"][0]
    assert resultado["is_error"] is False
    assert json.loads(resultado["content"])["sku"] == "S1140"
