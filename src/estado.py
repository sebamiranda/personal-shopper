def nuevo_estado():
    return {"carrito": {}, "propuestos": []}  # sku, cantidad  # tipo, sku


def registrar_propuestas(estado, propuestas):
    for p in propuestas:
        estado["propuestos"].append({"tipo": p.tipo, "sku": p.sku})


def agregar_al_carrito(estado, sku, cantidad):
    if cantidad <= 0:
        raise ValueError(
            f"No se puede agregar {cantidad} unidades de {sku} al carrito: la cantidad tiene que ser un entero mayor a cero."
        )
    skus_propuestos = [p["sku"] for p in estado["propuestos"]]
    if sku not in skus_propuestos:
        raise ValueError(
            f"No se agregó {sku} al carrito: en esta conversación todavía no se propuso ese producto. "
            f"Productos propuestos hasta ahora: {', '.join(skus_propuestos) or 'ninguno'}. "
            f"Si el cliente confirmó uno de esos, agregalo; si pidió otro producto, primero "
            f"proponéselo en tu respuesta (campo propuestas) y esperá su confirmación."
        )
    estado["carrito"][sku] = estado["carrito"].get(sku, 0) + cantidad


def quitar_del_carrito(estado, sku):
    if sku not in estado["carrito"]:
        raise ValueError(
            f"No se quitó {sku} del carrito: ese producto no se encuentra en el carrito. "
            f"Carrito actual: {', '.join(estado['carrito']) or 'ninguno'}."
        )
    del estado["carrito"][sku]
