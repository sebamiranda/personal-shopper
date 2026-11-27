import asyncio
from types import SimpleNamespace

from src.agente import _turno
from src.reglas import REGLAS, normalizar, regla_de_motivo
from src.turnos import SalidaAgente


def test_las_reglas_tienen_los_titulos_de_reglas_de_la_casa():
    assert REGLAS[3] == "Regla 3 (Medicamentos y salud)"
    assert REGLAS[7] == "Regla 7 (Descuentos)"


def test_normalizar_unifica_como_se_cita_una_regla():
    assert normalizar("2") == "Regla 2 (Nada se agrega sin confirmación)"
    assert normalizar(" regla 5 ") == "Regla 5 (Complementos)"
    assert normalizar("Regla 6") == "Regla 6 (Preferencias del cliente)"
    largo = "Regla 3 (Medicamentos y salud): el asistente no recomienda medicamentos"
    assert normalizar(largo) == largo  # lo que ya viene completo no se toca


def test_regla_de_motivo_lee_la_regla_que_nombra_el_mensaje_del_codigo():
    assert regla_de_motivo("No se agrega bajo receta (regla 3). Derivalo.") == REGLAS[3]
    assert regla_de_motivo("El cliente rechazó la marca X (regla 6)") == REGLAS[6]
    assert regla_de_motivo("No existe el producto") is None


class ModeloFalso:
    def __init__(self, respuestas):
        self.respuestas = iter(respuestas)
        self.messages = self
        self.pedidos = []

    def parse(self, **pedido):
        self.pedidos.append(pedido)
        return next(self.respuestas)


def usa_tool(nombre, argumentos):
    bloque = SimpleNamespace(type="tool_use", id="t1", name=nombre, input=argumentos)
    return SimpleNamespace(content=[bloque], stop_reason="tool_use", parsed_output=None)


def final():
    salida = SalidaAgente(texto="ok", propuestas=[], reglas_citadas=[])
    return SimpleNamespace(content=[], stop_reason="end_turn", parsed_output=salida)


def test_cuando_el_hook_frena_el_turno_cita_la_regla_por_codigo(monkeypatch):
    import src.agente as agente

    monkeypatch.setattr(agente, "leer_preferencias", lambda cliente: {})
    modelo = ModeloFalso(
        [usa_tool("agregar_al_carrito", {"sku": "S1175", "cantidad": 1}), final()]
    )
    # S1175 (Cardiopres) es de venta bajo receta
    _, acciones, bloqueadas, reglas = asyncio.run(
        _turno(modelo, None, [], [{"name": "agregar_al_carrito"}], "C9005")
    )
    assert acciones == []
    assert reglas == [REGLAS[3]]


def test_cuando_el_buscador_no_encuentra_nada_el_turno_cita_la_regla_4(monkeypatch):
    import src.agente as agente

    monkeypatch.setattr(agente, "leer_preferencias", lambda cliente: {})

    async def buscador(tipo, sku):
        return {"tipo": tipo, "sku": None, "motivo": "no hay talle G"}

    modelo = ModeloFalso(
        [usa_tool("elegir_candidato", {"tipo": "sustituto", "sku": "S1125"}), final()]
    )
    _, _, _, reglas = asyncio.run(
        _turno(
            modelo, None, [], [{"name": "elegir_candidato"}], "C9002", buscador=buscador
        )
    )
    assert reglas == [REGLAS[4]]


def test_el_conversador_pide_cachear_su_prefijo(monkeypatch):
    import src.agente as agente

    monkeypatch.setattr(agente, "leer_preferencias", lambda cliente: {})
    modelo = ModeloFalso([final()])
    asyncio.run(_turno(modelo, None, [], [], "C9001", sistema="PREFIJO"))
    sistema = modelo.pedidos[0]["system"]
    assert sistema[0]["text"] == "PREFIJO"
    assert sistema[0]["cache_control"] == {"type": "ephemeral"}
