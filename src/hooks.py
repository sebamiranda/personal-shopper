"""Hooks del loop: reglas que no pueden depender del modelo.

Código puro: reciben lo que necesitan y devuelven un motivo (texto) si hay que frenar
la llamada, o None si puede seguir. El motivo le llega al modelo como error, así que
dice qué pasó y qué hacer en cambio.
"""

from src.db import marcas_del_catalogo, producto


def antes_de_tool(nombre, argumentos, tools_permitidas, preferencias):
    """Devuelve el motivo por el que hay que frenar una llamada a tool, o None si puede seguir.

    preferencias: lo que devuelve leer_preferencias del cliente de la conversación.
    """
    if nombre not in tools_permitidas:
        return (
            f"La tool {nombre} no está en tu lista de tools. "
            f"Usá solo: {', '.join(sorted(tools_permitidas))}."
        )
    if nombre == "agregar_al_carrito":
        return _frenar_agregado(argumentos, preferencias)
    if nombre == "guardar_preferencia":
        return _frenar_preferencia(argumentos)
    if nombre == "derivar_a_farmaceutico":
        return _frenar_derivacion(argumentos)
    if nombre == "avisar_cuando_haya_stock":
        return _frenar_aviso(argumentos)
    return None


def _frenar_agregado(argumentos, preferencias):
    sku = argumentos.get("sku")
    datos = producto(sku)
    if datos is None:
        return f"No existe el producto {sku} en el catálogo. Usá solo SKUs que te dio una tool."
    if datos["bajo_receta"].lower() == "si":
        return (
            f"{sku} es un medicamento de venta bajo receta y no se agrega al carrito "
            "(regla 3). Derivalo al farmacéutico con el motivo medicamento_bajo_receta "
            "y explicale al cliente que lo ve el farmacéutico."
        )
    if datos["stock"] <= 0:
        return (
            f"{sku} no tiene stock y no se puede agregar. Si es un medicamento, "
            "derivalo (medicamento_sin_stock); si es una leche infantil, no se sustituye; "
            "en otro caso buscá un sustituto válido o, si no hay, ofrecé avisarle cuando vuelva."
        )
    cantidad = argumentos.get("cantidad")
    if isinstance(cantidad, int) and cantidad > datos["stock"]:
        return (
            f"Solo hay {datos['stock']} unidades de {sku} y el cliente pidió {cantidad}. "
            "Decile cuántas hay y preguntale si quiere esa cantidad."
        )
    return incumple_preferencias(datos, preferencias)


def incumple_preferencias(datos, preferencias):
    """Devuelve el motivo si un producto no respeta las preferencias del cliente (regla 6), o None."""
    marcas = {m.lower() for m in preferencias.get("marcas_rechazadas", [])}
    if datos["marca"].lower() in marcas:
        return (
            f"El cliente rechazó la marca {datos['marca']} (regla 6): no se le agrega nada "
            "de esa marca, ni siquiera la reposición. Ofrecele otra cosa si corresponde."
        )
    if preferencias.get("sin_fragancia") and datos["fragancia"].lower() == "si":
        return (
            f"{datos['sku']} tiene fragancia y el cliente pidió productos sin fragancia "
            "(regla 6). Buscá una alternativa sin fragancia."
        )
    return None


def _frenar_preferencia(argumentos):
    """Una marca rechazada tiene que ser una marca del catálogo: el valor vuelve al prompt."""
    if argumentos.get("tipo") != "marca_rechazada":
        return None
    valor = argumentos.get("valor")
    if (
        not isinstance(valor, str)
        or valor.strip().casefold() not in marcas_del_catalogo()
    ):
        return (
            "No se guardó la preferencia: esa marca no figura en el catálogo. Guardá solo el "
            "nombre exacto de la marca de un producto que ya consultaste o propusiste."
        )
    return None


def _frenar_derivacion(argumentos):
    motivo = argumentos.get("motivo")
    if motivo == "consulta_de_salud":
        return None
    sku = argumentos.get("sku")
    if sku is None:
        return f"El motivo {motivo} se deriva por un producto: mandá el sku."
    datos = producto(sku)
    if datos is None:
        return f"No existe el producto {sku} en el catálogo."
    es_medicamento = datos["es_medicamento"].lower() == "si"
    bajo_receta = datos["bajo_receta"].lower() == "si"
    if motivo == "medicamento_bajo_receta" and not bajo_receta:
        return (
            f"{sku} no es de venta bajo receta, así que ese motivo no corresponde. "
            "Si el cliente lo pidió y no hay stock, buscá un sustituto (no aplica a medicamentos)."
        )
    if motivo == "medicamento_sin_stock":
        if not es_medicamento:
            return (
                f"{sku} no es un medicamento, así que no se deriva al farmacéutico. "
                "Si no tiene stock, buscá un sustituto válido o, si no hay, "
                "ofrecé avisarle cuando vuelva."
            )
        if bajo_receta:
            return f"{sku} es de venta bajo receta: el motivo correcto es medicamento_bajo_receta."
        if datos["stock"] > 0:
            return f"{sku} tiene stock ({datos['stock']} unidades): no hace falta derivarlo."
    return None


def _frenar_aviso(argumentos):
    sku = argumentos.get("sku")
    datos = producto(sku)
    if datos is None:
        return f"No existe el producto {sku} en el catálogo."
    if datos["stock"] > 0:
        return (
            f"{sku} tiene stock ({datos['stock']} unidades): el aviso es solo para "
            "productos sin stock."
        )
    return None
