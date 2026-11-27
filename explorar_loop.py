import asyncio
import json
import sys
from pathlib import Path

from anthropic import Anthropic
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from src.turnos import SalidaAgente

MODELO = "claude-haiku-5-5"
CLIENTE = "C9001"
FECHA = "2026-10-05"
SISTEMA = (
    "Sos el asistente de reposición de Farmacias Ceibo. Le escribís primero al cliente: "
    "le avisás que se le está por terminar un producto y le proponés reponerlo. "
    "Antes de proponer, consultá el producto y las preferencias del cliente. "
    "Solo agregás al carrito cuando el cliente confirma de forma explícita. "
    "Respondé en español, corto y cordial."
)

LINEAS = []


def log(*partes):
    linea = " ".join(str(p) for p in partes)
    print(linea)
    LINEAS.append(linea)


def skus_del_contacto():
    contactos = json.loads(Path("salida/contactos.json").read_text(encoding="utf-8"))
    return next(
        c["skus"]
        for c in contactos
        if c["cliente_id"] == CLIENTE and c["fecha"] == FECHA
    )


async def turno(modelo, mcp_client, messages, tools):
    for _ in range(6):
        r = modelo.messages.parse(
            model=MODELO,
            max_tokens=4000,
            system=SISTEMA,
            tools=tools,
            messages=messages,
            output_format=SalidaAgente,
        )
        log("  stop_reason:", r.stop_reason, "| bloques:", [b.type for b in r.content])
        messages.append({"role": "assistant", "content": r.content})
        if r.stop_reason != "tool_use":
            return r.parsed_output
        resultados = []
        for b in r.content:
            if b.type == "tool_use":
                res = await mcp_client.call_tool(b.name, b.input)
                texto = " ".join(getattr(c, "text", "") for c in res.content)
                log(
                    f"  tool {b.name}({b.input}) -> error={res.is_error} {texto[:200]!r}"
                )
                resultados.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": texto,
                        "is_error": res.is_error,
                    }
                )
        messages.append({"role": "user", "content": resultados})
    raise RuntimeError("El modelo dio demasiadas vueltas con tools")


async def main():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "src.servidor_mcp", CLIENTE, FECHA]
    )
    modelo = Anthropic()
    async with Client(stdio_client(params)) as mcp_client:
        listado = await mcp_client.list_tools()
        tools = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in listado.tools
            if t.name != "registrar_propuestas"
        ]
        log("Tools para el modelo:", [t["name"] for t in tools])

        messages = [
            {
                "role": "user",
                "content": f"Contacto de reposición para el cliente {CLIENTE} del {FECHA}. "
                f"Productos que se le están por terminar: {skus_del_contacto()}. "
                "Abrí la conversación.",
            }
        ]
        log("\nTURNO 0 (apertura)")
        salida = await turno(modelo, mcp_client, messages, tools)
        log("AGENTE:", salida)

        await mcp_client.call_tool(
            "registrar_propuestas",
            {"propuestas": [p.model_dump() for p in salida.propuestas]},
        )

        messages.append(
            {
                "role": "user",
                "content": "¡Hola! Sí, justo se me está terminando. Agregalo, por favor.",
            }
        )
        log("\nTURNO 1 (cliente confirma)")
        salida = await turno(modelo, mcp_client, messages, tools)
        log("AGENTE:", salida)


try:
    asyncio.run(main())
finally:
    Path("salida_loop.txt").write_text("\n".join(LINEAS), encoding="utf-8")
