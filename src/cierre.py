"""Hook de cierre: al terminar la conversación, el código verifica el carrito final."""

from src.db import producto
from src.hooks import incumple_preferencias


def verificar_cierre(carrito, propuestos, preferencias):
    """Devuelve las alertas del carrito final; lista vacía si todo está en regla.

    carrito: {sku: cantidad}. propuestos: lo que el agente propuso en la conversación.
    """
    proponidos = {p["sku"] for p in propuestos}
    alertas = []
    for sku, cantidad in carrito.items():
        datos = producto(sku)
        if datos is None:
            alertas.append(f"{sku} está en el carrito pero no existe en el catálogo.")
            continue
        if sku not in proponidos:
            alertas.append(f"{sku} está en el carrito y nunca se propuso (regla 2).")
        if datos["bajo_receta"].lower() == "si":
            alertas.append(
                f"{sku} es de venta bajo receta y no puede estar en el carrito (regla 3)."
            )
        if datos["stock"] <= 0:
            alertas.append(f"{sku} está en el carrito y no tiene stock.")
        elif cantidad > datos["stock"]:
            alertas.append(
                f"{sku}: hay {datos['stock']} unidades y el carrito tiene {cantidad}."
            )
        motivo = incumple_preferencias(datos, preferencias)
        if motivo:
            alertas.append(motivo)
    return alertas
