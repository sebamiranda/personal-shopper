from src.contactos import calcular_ciclo
from src.db import candidatos_de_complemento, compras_de, producto, skus_de


def subcategorias_habituales(cliente_id, params):
    """Devuelve las subcategorías en las que el cliente tiene algún producto con ciclo de recompra."""
    subcategorias = set()
    for sku in skus_de(cliente_id):
        if calcular_ciclo(compras_de(cliente_id, sku), params) is not None:
            subcategorias.add(producto(sku)["subcategoria"])
    return subcategorias


def complementos_de(cliente_id, sku, params):
    """Devuelve los candidatos a complemento de un sku, marcando los que el cliente ya compra habitualmente."""
    habituales = subcategorias_habituales(cliente_id, params)
    candidatos = candidatos_de_complemento(sku, params)
    for candidato in candidatos:
        candidato["ya_lo_compra_habitualmente"] = (
            candidato["subcategoria"] in habituales
        )
    return candidatos
