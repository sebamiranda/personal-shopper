"""Descuentos (regla 7): el código calcula el tope, el agente propone."""

from src.clientes_nuevos import cupon_disponible, es_cliente_nuevo
from src.db import producto, segmento_de

REGLA_7_SIN_CUPON = (
    "Regla 7 (Descuentos): no hay cupones para medicamentos ni para leches infantiles."
)
REGLA_7_CUPON_USADO = "Regla 7 (Descuentos): el descuento de primera compra ya se usó."


def descuento_para(cliente_id, sku, params):
    """Dice si se le puede ofrecer un cupon a este cliente por este producto y hasta qué porcentaje.

    Un cliente nuevo tiene el descuento de primera compra (una sola vez); el resto, el máximo
    de su segmento. Devuelve {"permitido", "maximo_pct", "motivo"}; motivo es None cuando hay cupon.
    """
    datos = producto(sku)
    if datos is None:
        return {
            "permitido": False,
            "maximo_pct": 0,
            "motivo": f"No existe el producto {sku}.",
        }
    if (
        datos["es_medicamento"].lower() == "si"
        or datos["subcategoria"] == "leche_infantil"
    ):
        return {"permitido": False, "maximo_pct": 0, "motivo": REGLA_7_SIN_CUPON}
    if es_cliente_nuevo(cliente_id):
        if not cupon_disponible(cliente_id):
            return {"permitido": False, "maximo_pct": 0, "motivo": REGLA_7_CUPON_USADO}
        porcentaje = params["descuento_primera_compra"]["porcentaje"]
        return {"permitido": True, "maximo_pct": porcentaje, "motivo": None}
    maximos = params["descuento_maximo_por_segmento"]
    maximo = maximos.get(segmento_de(cliente_id))
    if maximo is None:
        return {
            "permitido": False,
            "maximo_pct": 0,
            "motivo": "El cliente no tiene un segmento con descuento.",
        }
    return {"permitido": True, "maximo_pct": maximo, "motivo": None}


def rechazo_de_descuento(info, porcentaje):
    """Devuelve el motivo por el que no se puede aplicar ese porcentaje, o None si se puede."""
    if not info["permitido"]:
        return info["motivo"]
    if porcentaje <= 0 or porcentaje > info["maximo_pct"]:
        return (
            f"El máximo de descuento para este cliente es {info['maximo_pct']} % "
            f"(regla 7); pediste {porcentaje} %."
        )
    return None
