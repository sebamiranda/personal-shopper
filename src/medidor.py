"""Mide tiempo, tokens y costo de las llamadas al modelo, por agente, y el tiempo de cada tool."""

import time

# USD por millón de tokens. Claude Haiku 5.5, precios de lista consultados en noviembre de
# 2026 (https://platform.claude.com/docs/en/about-claude/pricing). Si el prompt de un
# request pasa de 100.000 tokens, todo ese request se cobra a la tarifa alta.
UMBRAL_PROMPT = 100_000
PRECIOS = {
    "base": {"entrada": 0.10, "salida": 0.50, "cache_lectura": 0.01},
    "alta": {"entrada": 0.50, "salida": 2.50, "cache_lectura": 0.05},
}

FACTOR_ESCRITURA_CACHE = 1.25

CAMPOS = (
    "segundos",
    "entrada",
    "salida",
    "cache_lectura",
    "cache_escritura",
    "costo_usd",
)


def costo_usd(entrada, salida, cache_lectura=0, cache_escritura=0):
    """Costo en dólares de una llamada, según el tamaño de su prompt."""
    prompt = entrada + cache_lectura + cache_escritura
    precios = PRECIOS["alta" if prompt > UMBRAL_PROMPT else "base"]
    return (
        entrada * precios["entrada"]
        + salida * precios["salida"]
        + cache_lectura * precios["cache_lectura"]
        + cache_escritura * precios["entrada"] * FACTOR_ESCRITURA_CACHE
    ) / 1_000_000


class Medidor:
    """Registra cada llamada al modelo (quién, cuánto tardó, tokens, costo) y cada tool (cuánto tardó)."""

    def __init__(self):
        self.llamadas = []

    def llamar(self, modelo, agente, **pedido):
        """Hace la llamada (messages.parse) y la registra. Devuelve la respuesta tal cual."""
        inicio = time.perf_counter()
        respuesta = modelo.messages.parse(**pedido)
        segundos = time.perf_counter() - inicio
        uso = getattr(respuesta, "usage", None)
        entrada = getattr(uso, "input_tokens", 0) or 0
        salida = getattr(uso, "output_tokens", 0) or 0
        cache_lectura = getattr(uso, "cache_read_input_tokens", 0) or 0
        cache_escritura = getattr(uso, "cache_creation_input_tokens", 0) or 0
        self.llamadas.append(
            {
                "tipo": "modelo",
                "agente": agente,
                "segundos": segundos,
                "entrada": entrada,
                "salida": salida,
                "cache_lectura": cache_lectura,
                "cache_escritura": cache_escritura,
                "costo_usd": costo_usd(entrada, salida, cache_lectura, cache_escritura),
            }
        )
        return respuesta

    async def llamar_tool(self, mcp_client, nombre, argumentos):
        """Llama a una tool del servidor y registra cuánto tardó. Devuelve el resultado tal cual."""
        inicio = time.perf_counter()
        resultado = await mcp_client.call_tool(nombre, argumentos)
        self.llamadas.append(
            {"tipo": "tool", "nombre": nombre, "segundos": time.perf_counter() - inicio}
        )
        return resultado

    def resumen(self, desde=0):
        """Resume las llamadas registradas desde la posición `desde`: total, por agente y por tool."""
        total = _vacio()
        por_agente = {}
        por_tool = {}
        for llamada in self.llamadas[desde:]:
            if llamada.get("tipo") == "tool":
                parcial = por_tool.setdefault(
                    llamada["nombre"], {"llamadas": 0, "segundos": 0}
                )
                parcial["llamadas"] += 1
                parcial["segundos"] += llamada["segundos"]
                continue
            parcial = por_agente.setdefault(llamada["agente"], _vacio())
            for acumulado in (total, parcial):
                acumulado["llamadas"] += 1
                for campo in CAMPOS:
                    acumulado[campo] += llamada[campo]
        resultado = _redondear(total)
        resultado["por_agente"] = {a: _redondear(p) for a, p in por_agente.items()}
        resultado["por_tool"] = {
            n: {"llamadas": p["llamadas"], "segundos": round(p["segundos"], 2)}
            for n, p in por_tool.items()
        }
        return resultado


def sumar_resumenes(resumenes):
    """Suma varios resúmenes (por ejemplo, los de todos los turnos de una conversación)."""
    total = _vacio()
    por_agente = {}
    por_tool = {}
    for resumen in resumenes:
        _sumar_en(total, resumen)
        for agente, parcial in resumen.get("por_agente", {}).items():
            _sumar_en(por_agente.setdefault(agente, _vacio()), parcial)
        for nombre, parcial in resumen.get("por_tool", {}).items():
            acumulado = por_tool.setdefault(nombre, {"llamadas": 0, "segundos": 0})
            acumulado["llamadas"] += parcial["llamadas"]
            acumulado["segundos"] += parcial["segundos"]
    resultado = _redondear(total)
    resultado["por_agente"] = {a: _redondear(p) for a, p in por_agente.items()}
    resultado["por_tool"] = {
        n: {"llamadas": p["llamadas"], "segundos": round(p["segundos"], 2)}
        for n, p in por_tool.items()
    }
    return resultado


def _vacio():
    return {"llamadas": 0, **{campo: 0 for campo in CAMPOS}}


def _sumar_en(destino, origen):
    destino["llamadas"] += origen.get("llamadas", 0)
    for campo in CAMPOS:
        destino[campo] += origen.get(campo, 0)


def _redondear(resumen):
    return {
        **resumen,
        "segundos": round(resumen["segundos"], 2),
        "costo_usd": round(resumen["costo_usd"], 6),
    }
