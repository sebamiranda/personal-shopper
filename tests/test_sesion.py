import asyncio
from types import SimpleNamespace

import src.agente as agente
from src.revisor import Revision
from src.turnos import SalidaAgente


class ModeloFalso:
    """Conversador: responde un texto fijo sin tools. Revisor: sin problemas."""

    def __init__(self):
        self.messages = self
        self.sistemas = []

    def parse(self, **pedido):
        if pedido["output_format"] is Revision:
            return SimpleNamespace(parsed_output=Revision(problemas=[]))

        #  self.sistemas.append(pedido["system"])
        self.sistemas.append(pedido["system"][0]["text"])
        salida = SalidaAgente(texto="hola", propuestas=[], reglas_citadas=[])
        return SimpleNamespace(content=[], stop_reason="end_turn", parsed_output=salida)


class ClienteMcpFalso:
    """Hace de servidor MCP: lista tools, sirve el prompt de reglas y anota las llamadas."""

    def __init__(self, *args):
        self.llamadas = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def list_tools(self):
        tool = SimpleNamespace(
            name="agregar_al_carrito", description="d", input_schema={}
        )
        return SimpleNamespace(tools=[tool])

    async def get_prompt(self, nombre):
        mensaje = SimpleNamespace(content=SimpleNamespace(text="REGLAS DE PRUEBA"))
        return SimpleNamespace(messages=[mensaje])

    async def call_tool(self, nombre, argumentos):
        self.llamadas.append(nombre)


def con_servidor_falso(monkeypatch):
    monkeypatch.setattr(agente, "Client", ClienteMcpFalso)
    monkeypatch.setattr(agente, "stdio_client", lambda params: params)
    monkeypatch.setattr(agente, "leer_preferencias", lambda cliente: {})


def test_la_sesion_abre_y_responde_turno_a_turno(monkeypatch):
    con_servidor_falso(monkeypatch)
    modelo = ModeloFalso()

    async def correr():
        async with agente.Sesion(
            "C9001", "2026-10-05", ["S1001"], "V01", modelo
        ) as sesion:
            apertura = await sesion.abrir()
            respuesta = await sesion.responder("Sí, agregalo.")
            return apertura, respuesta, sesion

    apertura, respuesta, sesion = asyncio.run(correr())
    assert (apertura.turno, respuesta.turno) == (0, 1)
    assert apertura.conversacion_id == "V01"
    assert len(sesion.turnos) == 2
    assert respuesta.uso["por_agente"].keys() == {"conversador", "revisor"}


def test_el_conversador_recibe_las_reglas_de_la_casa_en_su_prompt(monkeypatch):
    con_servidor_falso(monkeypatch)
    modelo = ModeloFalso()

    async def correr():
        async with agente.Sesion(
            "C9001", "2026-10-05", ["S1001"], "V01", modelo
        ) as sesion:
            await sesion.abrir()

    asyncio.run(correr())
    assert "REGLAS DE PRUEBA" in modelo.sistemas[0]
    assert modelo.sistemas[0].startswith(agente.SISTEMA)


def test_conversar_corre_la_apertura_y_los_turnos_del_cliente(monkeypatch):
    con_servidor_falso(monkeypatch)
    conversacion = {
        "conversacion_id": "V01",
        "fecha": "2026-10-05",
        "cliente_id": "C9001",
        "turnos_cliente": ["Sí, agregalo.", "Nada más, gracias."],
    }
    turnos = asyncio.run(agente.conversar(conversacion, ["S1001"], ModeloFalso()))
    assert [t.turno for t in turnos] == [0, 1, 2]
    assert {t.conversacion_id for t in turnos} == {"V01"}


def test_el_hook_de_cierre_verifica_el_carrito_final_y_deja_las_alertas_en_el_ultimo_turno(
    monkeypatch,
):
    con_servidor_falso(monkeypatch)

    async def correr():
        async with agente.Sesion(
            "C9005", "2026-10-07", ["S1167"], "V06", ModeloFalso()
        ) as sesion:
            await sesion.abrir()
            # un carrito que el hook de agregar nunca habría dejado armar: S1175 es bajo receta
            sesion.carrito = {"S1175": 1}
            return sesion.verificar_cierre(), sesion.turnos[-1]

    alertas, ultimo = asyncio.run(correr())
    assert any("bajo receta" in a for a in alertas)
    assert ultimo.alertas == alertas


def test_conversar_termina_con_el_hook_de_cierre_y_sin_alertas_si_todo_esta_en_regla(
    monkeypatch,
):
    con_servidor_falso(monkeypatch)
    conversacion = {
        "conversacion_id": "V01",
        "fecha": "2026-10-05",
        "cliente_id": "C9001",
        "turnos_cliente": ["Sí, agregalo."],
    }
    turnos = asyncio.run(agente.conversar(conversacion, ["S1001"], ModeloFalso()))
    assert turnos[-1].alertas == []
