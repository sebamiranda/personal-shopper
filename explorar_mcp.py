import asyncio

from mcp import Client

from src.servidor_mcp import mcp


async def llamar(client, nombre, argumentos):
    print(f"\n>>> {nombre} {argumentos}")
    try:
        r = await client.call_tool(nombre, argumentos)
        print("is_error:", r.is_error)
        print("contenido:", [getattr(c, "text", c) for c in r.content])
    except Exception as e:
        print("EXCEPCION:", type(e).__name__, e)


async def main():
    async with Client(mcp) as client:
        tools = await client.list_tools()
        for t in tools.tools:
            print(t.name, "->", t.input_schema)

        await llamar(client, "agregar_al_carrito", {"sku": "S1071", "cantidad": 1})
        await llamar(
            client,
            "registrar_propuestas",
            {"propuestas": [{"tipo": "reposicion", "sku": "S1071"}]},
        )
        await llamar(client, "agregar_al_carrito", {"sku": "S1071", "cantidad": 2})
        await llamar(client, "agregar_al_carrito", {"sku": "S1071", "cantidad": 1.5})
        await llamar(client, "agregar_al_carrito", {"sku": "S1071", "cantidad": True})
        await llamar(client, "quitar_del_carrito", {"sku": "S1099"})
        await llamar(client, "quitar_del_carrito", {"sku": "S1071"})


asyncio.run(main())
