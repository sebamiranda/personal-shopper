"""Buscador: un agente de solo lectura que elige, entre los candidatos del código, el que le sirve
al cliente. El código verifica su elección antes de dársela al conversador."""

import json

from pydantic import BaseModel

from src.db import producto
from src.hooks import antes_de_tool, incumple_preferencias
from src.medidor import Medidor

MODELO_BUSCADOR = "claude-haiku-5-5"
MAX_VUELTAS = 6  # tope de idas y vueltas con tools en un mismo intento
INTENTOS = (
    2  # el buscador elige; si el código rechaza su elección, puede corregir una vez
)
TOOLS_DEL_BUSCADOR = {
    "buscar_sustitutos",
    "buscar_complementos",
    "consultar_producto",
    "consultar_preferencias",
}
# Las busquedas son del buscador: el conversador las pide a través de elegir_candidato
TOOLS_QUE_PIERDE_EL_CONVERSADOR = {"buscar_sustitutos", "buscar_complementos"}

TOOL_ELEGIR_CANDIDATO = {
    "name": "elegir_candidato",
    "description": (
        "Le pide al buscador (un agente de solo lectura) que elija UN producto para este "
        "cliente. Usala con tipo «sustituto» cuando un producto no se puede ofrecer y hay "
        "que reemplazarlo, sea porque no tiene stock o porque es de una marca que el "
        "cliente rechazó (pasá el sku de ese producto), o con tipo «complemento» cuando "
        "querés sugerir algo que acompañe lo que el cliente compra (pasá el sku de ese "
        "producto). Devuelve el producto elegido y por qué o, si ninguno sirve, sku vacío y "
        "el motivo. Nunca propongas un sustituto o un complemento que no venga de esta tool."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tipo": {"type": "string", "enum": ["sustituto", "complemento"]},
            "sku": {"type": "string"},
        },
        "required": ["tipo", "sku"],
    },
}

SISTEMA_BUSCADOR = (
    "Sos el buscador de un asistente de reposición de una farmacia. No hablás con el cliente "
    "y no escribís nada: solo consultás. Te piden elegir UN producto para un cliente: un "
    "sustituto de un producto sin stock o un complemento de lo que está comprando. Usá "
    "buscar_sustitutos o buscar_complementos (según el tipo), consultar_preferencias y, si "
    "hace falta, consultar_producto. Elegí solo entre los candidatos que devuelven esas "
    "tools; nunca inventes un SKU. Reglas:\n"
    "- Sustituto: misma necesidad que el original; en pañales, el mismo talle; en protectores "
    "solares, FPS igual o mayor; y que respete las preferencias del cliente (sin_fragancia: "
    "nada con fragancia «si»; marcas rechazadas: nada de esas marcas).\n"
    "- Complemento: no sirve si ya_lo_compra_habitualmente es true, si ya está en el carrito, "
    "si tiene fragancia y el cliente es sin_fragancia, o si es de una marca rechazada.\n"
    "- Si varios sirven, elegí el primero de la lista que cumpla las reglas: viene ordenado "
    "del más parecido en precio (sustitutos) o del más comprado junto (complementos).\n"
    "- Si ninguno sirve, devolvé sku null y explicá en una frase por qué.\n"
    "Respondé con el sku elegido (o null) y el motivo."
)


class Eleccion(BaseModel):
    sku: str | None = None
    motivo: str


def herramientas_por_agente(tools_servidor):
    """Reparte las tools: el conversador no busca (usa elegir_candidato) y el buscador solo lee."""
    conversador = [
        t for t in tools_servidor if t["name"] not in TOOLS_QUE_PIERDE_EL_CONVERSADOR
    ] + [TOOL_ELEGIR_CANDIDATO]
    buscador = [t for t in tools_servidor if t["name"] in TOOLS_DEL_BUSCADOR]
    return conversador, buscador


def _rango_fps(fps):
    """«30» < «50» < «50+»."""
    return int(fps.rstrip("+")) + (0.5 if fps.endswith("+") else 0)


def validar_eleccion(tipo, sku_base, sku_elegido, candidatos, preferencias, carrito):
    """Verifica con código las reglas 4 y 5 sobre lo que eligió el buscador.

    Devuelve el motivo del rechazo, o None si la elección es válida (elegir nada es válido).
    candidatos: {sku: datos} con lo que devolvieron las tools de búsqueda.
    """
    if sku_elegido is None:
        return None
    elegido = candidatos.get(sku_elegido)
    if elegido is None:
        return f"{sku_elegido} no figura entre los candidatos que devolvieron las tools de búsqueda."
    if elegido["stock"] <= 0:
        return f"{sku_elegido} no tiene stock."
    motivo = incumple_preferencias(elegido, preferencias)
    if motivo:
        return motivo

    if tipo == "sustituto":
        base = producto(sku_base)
        if elegido["necesidad"] != base["necesidad"]:
            return (
                f"{sku_elegido} es para «{elegido['necesidad']}» y el original es para "
                f"«{base['necesidad']}»: un sustituto tiene que servir para lo mismo (regla 4)."
            )
        if base["subcategoria"] == "pañales" and elegido["talle"] != base["talle"]:
            return f"{sku_elegido} es talle {elegido['talle']} y el original es talle {base['talle']} (regla 4)."
        if base["subcategoria"] == "protector_solar" and _rango_fps(
            elegido["fps"]
        ) < _rango_fps(base["fps"]):
            return f"{sku_elegido} tiene FPS {elegido['fps']}, menor que el FPS {base['fps']} del original (regla 4)."
    else:
        if elegido.get("ya_lo_compra_habitualmente"):
            return f"El cliente ya compra habitualmente {elegido['subcategoria']} (regla 5)."
        if sku_elegido in carrito:
            return f"{sku_elegido} ya está en el carrito (regla 5)."
        if (
            elegido["es_medicamento"].lower() == "si"
            or elegido["subcategoria"] == "leche_infantil"
        ):
            return f"{sku_elegido} es un medicamento o una leche infantil: no se propone como complemento (regla 3)."
    return None


async def _intento(
    modelo, mcp_client, tools, messages, candidatos, preferencias, medidor
):
    """Un intento del buscador: deja que consulte con tools hasta que da su elección."""
    tools_permitidas = {t["name"] for t in tools}
    for _ in range(MAX_VUELTAS):
        respuesta = medidor.llamar(
            modelo,
            "buscador",
            model=MODELO_BUSCADOR,
            max_tokens=3000,
            system=SISTEMA_BUSCADOR,
            tools=tools,
            messages=messages,
            output_format=Eleccion,
        )
        messages.append({"role": "assistant", "content": respuesta.content})
        if respuesta.stop_reason != "tool_use":
            return respuesta.parsed_output

        resultados = []
        for bloque in respuesta.content:
            if bloque.type != "tool_use":
                continue
            motivo = antes_de_tool(
                bloque.name, bloque.input, tools_permitidas, preferencias
            )
            if motivo is not None:
                texto, es_error = motivo, True
            else:
                resultado = await mcp_client.call_tool(bloque.name, bloque.input)
                texto = " ".join(getattr(c, "text", "") for c in resultado.content)
                es_error = resultado.is_error
                if not es_error and bloque.name in TOOLS_QUE_PIERDE_EL_CONVERSADOR:
                    for candidato in json.loads(texto)["candidatos"]:
                        candidatos[candidato["sku"]] = candidato
            resultados.append(
                {
                    "type": "tool_result",
                    "tool_use_id": bloque.id,
                    "content": texto,
                    "is_error": es_error,
                }
            )
        messages.append({"role": "user", "content": resultados})
    raise RuntimeError("El buscador dio demasiadas vueltas con tools")


async def correr_buscador(
    modelo, mcp_client, tools, tipo, sku, preferencias, carrito, medidor=None
):
    """Corre el buscador y devuelve lo que se le pasa al conversador: el producto elegido o el motivo."""
    medidor = medidor or Medidor()
    candidatos = {}
    messages = [
        {
            "role": "user",
            "content": (
                f"Tipo: {tipo}. SKU: {sku}. "
                f"Productos que ya están en el carrito: {sorted(carrito) or 'ninguno'}."
            ),
        }
    ]
    for _ in range(INTENTOS):
        eleccion = await _intento(
            modelo, mcp_client, tools, messages, candidatos, preferencias, medidor
        )
        rechazo = validar_eleccion(
            tipo, sku, eleccion.sku, candidatos, preferencias, carrito
        )
        if rechazo is None:
            if eleccion.sku is None:
                return {"tipo": tipo, "sku": None, "motivo": eleccion.motivo}
            elegido = candidatos[eleccion.sku]
            return {
                "tipo": tipo,
                "sku": eleccion.sku,
                "motivo": eleccion.motivo,
                "producto": {
                    campo: elegido.get(campo)
                    for campo in (
                        "descripcion",
                        "marca",
                        "contenido",
                        "talle",
                        "fps",
                        "fragancia",
                        "precio",
                        "stock",
                    )
                },
            }
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Tu elección no es válida: {rechazo} Elegí de nuevo entre los candidatos "
                    "o decí que ninguno sirve."
                ),
            }
        )
    return {
        "tipo": tipo,
        "sku": None,
        "motivo": "Ninguno de los candidatos cumple las reglas para este cliente.",
    }
