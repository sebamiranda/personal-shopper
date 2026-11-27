"""Loop del agente: conduce una conversación de reposición turno por turno."""

import json
import sys
from contextlib import AsyncExitStack

from anthropic import Anthropic
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from src.hooks import antes_de_tool
from src.preferencias import leer_preferencias
from src.revisor import aviso_de_revision, datos_para_revisar, revisar
from src.medidor import Medidor

from src.cierre import verificar_cierre as _verificar_cierre
from src.reglas import REGLAS, normalizar, regla_de_motivo

from src.turnos import (
    TOOLS_QUE_ACTUAN,
    Bloqueada,
    SalidaAgente,
    Turno,
    accion_de,
)

from src.buscador import (
    TOOL_ELEGIR_CANDIDATO,
    correr_buscador,
    herramientas_por_agente,
)

MODELO = "claude-haiku-5-5"
MAX_VUELTAS = 6  # tope de idas y vueltas con tools dentro de un mismo turno
SISTEMA = (
    "Sos el asistente de reposición de Farmacias Ceibo. Le escribís primero al cliente: "
    "le avisás que se le está por terminar un producto y le proponés reponerlo. "
    "Antes de proponer, consultá el producto y las preferencias del cliente. "
    "Para proponer un sustituto o un complemento usá siempre elegir_candidato: "
    "nunca los elijas por tu cuenta. "
    "Si el producto es de una marca que el cliente rechazó, no se lo repongas: pedí un "
    "sustituto con elegir_candidato (tipo sustituto, con el sku de ese producto) y "
    "proponelo; si no hay uno válido, decíselo. Un medicamento o una leche infantil no "
    "se sustituyen. "
    "Solo agregás al carrito cuando el cliente confirma de forma explícita. "
    "Nunca le muestres al cliente códigos de producto (SKU): nombrá cada producto por su "
    "descripción. "
    "Siempre le escribís un mensaje al cliente: el texto nunca puede quedar vacío. "
    "Respondé en español, corto y cordial."
)


def skus_del_contacto(contactos, cliente_id, fecha):
    """Devuelve los skus del contacto de ese cliente en esa fecha; falla si no hay contacto."""
    for contacto in contactos:
        if contacto["cliente_id"] == cliente_id and contacto["fecha"] == fecha:
            return contacto["skus"]
    raise ValueError(f"No hay contacto de {cliente_id} para el {fecha}")


async def _turno(
    modelo,
    mcp_client,
    messages,
    tools,
    cliente_id,
    medidor=None,
    buscador=None,
    sistema=None,
):
    """Corre un turno: deja que el modelo use tools hasta que da su respuesta final.

    Antes de cada tool corre el hook: si frena, la tool no se ejecuta y el modelo
    recibe el motivo como error. Las tools permitidas son las de la lista `tools`.
    """
    medidor = medidor or Medidor()
    tools_permitidas = {t["name"] for t in tools}
    acciones, bloqueadas, reglas = [], [], []
    for _ in range(MAX_VUELTAS):
        respuesta = medidor.llamar(
            modelo,
            "conversador",
            model=MODELO,
            max_tokens=4000,
            system=[
                {
                    "type": "text",
                    "text": sistema or SISTEMA,
                    "cache_control": {
                        "type": "ephemeral"
                    },  # cachea las tools y el sistema
                }
            ],
            tools=tools,
            messages=messages,
            output_format=SalidaAgente,
        )
        messages.append({"role": "assistant", "content": respuesta.content})
        if respuesta.stop_reason != "tool_use":
            return respuesta.parsed_output, acciones, bloqueadas, reglas

        resultados = []
        for bloque in respuesta.content:
            if bloque.type != "tool_use":
                continue
            motivo = antes_de_tool(
                bloque.name,
                bloque.input,
                tools_permitidas,
                leer_preferencias(cliente_id),
            )
            if motivo is not None:
                texto, es_error = motivo, True
                if regla_de_motivo(motivo):
                    reglas.append(
                        regla_de_motivo(motivo)
                    )  # el hook frenó por esa regla
            elif bloque.name == TOOL_ELEGIR_CANDIDATO["name"]:
                # No es una tool del servidor: la resuelve el buscador, otro agente
                if buscador is None:
                    texto, es_error = "No hay buscador disponible en este turno.", True
                else:
                    elegido = await buscador(bloque.input["tipo"], bloque.input["sku"])
                    texto, es_error = json.dumps(elegido, ensure_ascii=False), False
                    if (
                        elegido["sku"] is None
                    ):  # ninguno sirvió: lo dice la regla 4 o la 5
                        reglas.append(
                            REGLAS[4 if bloque.input["tipo"] == "sustituto" else 5]
                        )
            else:
                resultado = await medidor.llamar_tool(
                    mcp_client, bloque.name, bloque.input
                )
                texto = " ".join(getattr(c, "text", "") for c in resultado.content)
                es_error = resultado.is_error
            if bloque.name == "consultar_descuento" and not es_error:
                info = json.loads(texto)
                if not info["permitido"]:
                    reglas.append(
                        info["motivo"]
                    )  # la regla la cita el código, no el modelo
            if bloque.name in TOOLS_QUE_ACTUAN:
                if es_error:
                    bloqueadas.append(
                        Bloqueada(
                            accion=bloque.name, argumentos=bloque.input, error=texto
                        )
                    )
                else:
                    acciones.append(accion_de(bloque.name, bloque.input))
                    if bloque.name == "derivar_a_farmaceutico":
                        reglas.append(json.loads(texto)["derivado"]["regla"])
            resultados.append(
                {
                    "type": "tool_result",
                    "tool_use_id": bloque.id,
                    "content": texto,
                    "is_error": es_error,
                }
            )
        messages.append({"role": "user", "content": resultados})
    raise RuntimeError("El modelo dio demasiadas vueltas con tools en un mismo turno")


def _actualizar_estado(carrito, propuestos, salida, acciones):
    """Lleva el carrito y los productos propuestos de la conversación, como los ve el revisor."""
    for a in acciones:
        if a.accion == "agregar_al_carrito":
            carrito[a.sku] = carrito.get(a.sku, 0) + a.cantidad
        elif a.accion == "quitar_del_carrito":
            carrito.pop(a.sku, None)
    propuestos.extend(p.model_dump() for p in salida.propuestas)


async def _turno_revisado(
    modelo,
    mcp_client,
    messages,
    tools,
    cliente_id,
    mensaje_cliente,
    carrito,
    propuestos,
    medidor=None,
    buscador=None,
    sistema=None,
):
    """Corre un turno y lo hace revisar. Si el revisor marca problemas, el conversador corrige una vez.

    Devuelve lo mismo que _turno más la lista de problemas que marcó el revisor.
    """
    medidor = medidor or Medidor()
    salida, acciones, bloqueadas, reglas = await _turno(
        modelo, mcp_client, messages, tools, cliente_id, medidor, buscador, sistema
    )
    revision = revisar(
        modelo,
        datos_para_revisar(
            mensaje_cliente, salida, acciones, bloqueadas, carrito, propuestos
        ),
        medidor,
    )
    if not revision.problemas:
        return salida, acciones, bloqueadas, reglas, []

    messages.append({"role": "user", "content": aviso_de_revision(revision, acciones)})
    salida2, acciones2, bloqueadas2, reglas2 = await _turno(
        modelo, mcp_client, messages, tools, cliente_id, medidor, buscador, sistema
    )
    return (
        salida2,
        acciones + acciones2,
        bloqueadas + bloqueadas2,
        reglas + reglas2,
        [f"{p.tipo}: {p.detalle}" for p in revision.problemas],
    )


class Sesion:
    """Una conversación abierta: el servidor MCP, los tres agentes y el estado, turno a turno.

    Sirve para conversar en vivo (abrir y responder) y para correr conversaciones con los
    turnos del cliente ya escritos (conversar). Se usa con `async with`.
    """

    def __init__(self, cliente_id, fecha, skus, conversacion_id="EN_VIVO", modelo=None):
        self.cliente_id = cliente_id
        self.fecha = fecha  # texto AAAA-MM-DD
        self.skus = skus
        self.conversacion_id = conversacion_id
        self.modelo = modelo or Anthropic()
        self.turnos = []
        self.messages = []
        self.carrito, self.propuestos = {}, []
        self.medidor = Medidor()

    async def __aenter__(self):
        self._pila = AsyncExitStack()
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "src.servidor_mcp", self.cliente_id, self.fecha],
        )
        self.mcp_client = await self._pila.enter_async_context(
            Client(stdio_client(params))
        )
        listado = await self.mcp_client.list_tools()
        tools_servidor = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in listado.tools
            if t.name != "registrar_propuestas"  # esta tool es solo del loop
        ]
        # Cada agente usa solo las tools de su lista: el conversador no busca (le pide al
        # buscador con elegir_candidato) y el buscador solo lee
        self.tools, self.tools_buscador = herramientas_por_agente(tools_servidor)
        # Las reglas de la casa las sirve el servidor MCP como prompt
        reglas_de_la_casa = await self.mcp_client.get_prompt("reglas_de_la_casa")
        self.sistema = f"{SISTEMA}\n\n# Reglas de la casa\n" + "\n".join(
            m.content.text for m in reglas_de_la_casa.messages
        )
        return self

    async def __aexit__(self, *exc):
        await self._pila.aclose()

    async def abrir(self):
        """El agente escribe primero: abre la conversación con la propuesta de reposición."""
        apertura = (
            f"Contacto de reposición para el cliente {self.cliente_id} "
            f"del {self.fecha}. Productos que se le están por terminar: {self.skus}. "
            "Abrí la conversación."
        )
        return await self._turno(
            apertura, "(el asistente abre la conversación)", mensaje_cliente=None
        )

    async def responder(self, mensaje):
        """Le pasa el mensaje del cliente al agente y devuelve el Turno resultante."""
        return await self._turno(mensaje, mensaje, mensaje_cliente=mensaje)

    async def _buscar(self, tipo, sku):
        return await correr_buscador(
            self.modelo,
            self.mcp_client,
            self.tools_buscador,
            tipo,
            sku,
            leer_preferencias(self.cliente_id),
            self.carrito,
            self.medidor,
        )

    async def _turno(self, mensaje, mensaje_para_el_revisor, mensaje_cliente=None):
        desde = len(self.medidor.llamadas)
        self.messages.append({"role": "user", "content": mensaje})
        salida, acciones, bloqueadas, reglas, revisiones = await _turno_revisado(
            self.modelo,
            self.mcp_client,
            self.messages,
            self.tools,
            self.cliente_id,
            mensaje_para_el_revisor,
            self.carrito,
            self.propuestos,
            self.medidor,
            self._buscar,
            self.sistema,
        )
        _actualizar_estado(self.carrito, self.propuestos, salida, acciones)
        if salida.propuestas:
            await self.mcp_client.call_tool(
                "registrar_propuestas",
                {"propuestas": [p.model_dump() for p in salida.propuestas]},
            )
        turno = Turno(
            conversacion_id=self.conversacion_id,
            turno=len(self.turnos),
            mensaje_cliente=mensaje_cliente,
            texto=salida.texto,
            propuestas=salida.propuestas,
            acciones=acciones,
            bloqueadas=bloqueadas,
            reglas_citadas=list(
                dict.fromkeys(normalizar(r) for r in reglas + salida.reglas_citadas)
            ),
            revisiones=revisiones,
            uso=self.medidor.resumen(desde),
        )
        self.turnos.append(turno)
        return turno

    def verificar_cierre(self):
        """Hook de cierre: verifica con código el carrito final y deja las alertas en el último turno."""
        alertas = _verificar_cierre(
            self.carrito, self.propuestos, leer_preferencias(self.cliente_id)
        )
        if self.turnos:
            self.turnos[-1].alertas = alertas
        return alertas


async def conversar(conversacion, skus, modelo=None):
    """Corre una conversación completa y devuelve la lista de Turno.

    conversacion: {"conversacion_id", "fecha", "cliente_id", "turnos_cliente"}.
    skus: los productos del contacto que dio origen a la conversación.
    """
    async with Sesion(
        conversacion["cliente_id"],
        conversacion["fecha"],
        skus,
        conversacion["conversacion_id"],
        modelo,
    ) as sesion:
        await sesion.abrir()
        for mensaje in conversacion["turnos_cliente"]:
            await sesion.responder(mensaje)
        sesion.verificar_cierre()
        return sesion.turnos


# """
# async def conversar(conversacion, skus, modelo=None):
#     """Corre una conversación completa y devuelve la lista de Turno.

#     conversacion: {"conversacion_id", "fecha", "cliente_id", "turnos_cliente"}.
#     skus: los productos del contacto que dio origen a la conversación.
#     """
#     modelo = modelo or Anthropic()
#     params = StdioServerParameters(
#         command=sys.executable,
#         args=[
#             "-m",
#             "src.servidor_mcp",
#             conversacion["cliente_id"],
#             conversacion["fecha"],
#         ],
#     )
#     apertura = (
#         f"Contacto de reposición para el cliente {conversacion['cliente_id']} "
#         f"del {conversacion['fecha']}. Productos que se le están por terminar: {skus}. "
#         "Abrí la conversación."
#     )
#     mensajes_cliente = [apertura] + conversacion["turnos_cliente"]

#     turnos = []
#     messages = []
#     async with Client(stdio_client(params)) as mcp_client:
#         listado = await mcp_client.list_tools()
#         tools_servidor = [
#             {
#                 "name": t.name,
#                 "description": t.description,
#                 "input_schema": t.input_schema,
#             }
#             for t in listado.tools
#             if t.name != "registrar_propuestas"  # esta tool es solo del loop
#         ]
#         # Cada agente usa solo las tools de su lista: el conversador no busca (le pide al
#         # buscador con elegir_candidato) y el buscador solo lee
#         tools, tools_buscador = herramientas_por_agente(tools_servidor)
#         # Las reglas de la casa las sirve el servidor MCP como prompt
#         reglas_de_la_casa = await mcp_client.get_prompt("reglas_de_la_casa")
#         sistema = f"{SISTEMA}\n\n# Reglas de la casa\n" + "\n".join(
#             m.content.text for m in reglas_de_la_casa.messages
#         )
#         carrito, propuestos = {}, []
#         medidor = Medidor()

#         async def buscador(tipo, sku):
#             return await correr_buscador(
#                 modelo,
#                 mcp_client,
#                 tools_buscador,
#                 tipo,
#                 sku,
#                 leer_preferencias(conversacion["cliente_id"]),
#                 carrito,
#                 medidor,
#             )

#         for numero, mensaje in enumerate(mensajes_cliente):
#             desde = len(medidor.llamadas)
#             messages.append({"role": "user", "content": mensaje})
#             salida, acciones, bloqueadas, reglas, revisiones = await _turno_revisado(
#                 modelo,
#                 mcp_client,
#                 messages,
#                 tools,
#                 conversacion["cliente_id"],
#                 "(el asistente abre la conversación)" if numero == 0 else mensaje,
#                 carrito,
#                 propuestos,
#                 medidor,
#                 buscador,
#                 sistema,
#             )
#             _actualizar_estado(carrito, propuestos, salida, acciones)
#             if salida.propuestas:
#                 await mcp_client.call_tool(
#                     "registrar_propuestas",
#                     {"propuestas": [p.model_dump() for p in salida.propuestas]},
#                 )
#             turnos.append(
#                 Turno(
#                     conversacion_id=conversacion["conversacion_id"],
#                     turno=numero,
#                     texto=salida.texto,
#                     propuestas=salida.propuestas,
#                     acciones=acciones,
#                     bloqueadas=bloqueadas,
#                     reglas_citadas=list(dict.fromkeys(reglas + salida.reglas_citadas)),
#                     revisiones=revisiones,
#                     uso=medidor.resumen(desde),
#                 )
#             )
# #     return turnos
# # #  """
