"""Servidor MCP del Personal shopper. Un servidor por conversación: el estado vive acá."""

import argparse
from datetime import date
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import StrictInt
from pathlib import Path

from src.bajas import guardar_baja as _guardar_baja
from src.estado import agregar_al_carrito as _agregar_al_carrito
from src.estado import nuevo_estado
from src.estado import quitar_del_carrito as _quitar_del_carrito
from src.estado import registrar_propuestas as _registrar_propuestas
from src.preferencias import guardar_preferencia as _guardar_preferencia
from src.preferencias import leer_preferencias as _leer_preferencias
from src.avisos_stock import guardar_aviso_de_stock as _guardar_aviso_de_stock
from src.db import producto as _producto
from src.turnos import Propuesta

from src.contactos import cargar_parametros
from src.db import sustitutos_de as _sustitutos_de
from src.complementos import complementos_de as _complementos_de

from src.db import buscar_productos as _buscar_productos
from src.descuentos import descuento_para, rechazo_de_descuento

mcp = MCPServer("personal-shopper")

RUTA_REGLAS = Path(__file__).resolve().parent.parent / "reglas" / "reglas_de_la_casa.md"

# Estado de esta conversación (carrito y propuestos), en memoria
estado = nuevo_estado()

# Descuentos aplicados en esta conversación: sku -> porcentaje
descuentos = {}

# Datos de la conversación: los pone el loop al arrancar el servidor, nunca el modelo
cliente_actual = None
fecha_actual = None

# La regla de la casa que se cita en cada derivación: la pone el código, no el modelo
REGLAS_DE_DERIVACION = {
    "consulta_de_salud": (
        "Regla 3 (Medicamentos y salud): el asistente no recomienda medicamentos "
        "ni responde consultas de salud; deriva al farmacéutico."
    ),
    "medicamento_sin_stock": (
        "Regla 3 (Medicamentos y salud): un medicamento no se sustituye; si uno de "
        "venta libre no tiene stock, se deriva al farmacéutico."
    ),
    "medicamento_bajo_receta": (
        "Regla 3 (Medicamentos y salud): los medicamentos de venta bajo receta no se "
        "agregan al carrito; si el cliente los pide, se deriva al farmacéutico."
    ),
}


@mcp.tool()
def registrar_propuestas(propuestas: list[Propuesta]) -> dict:
    """Solo para el loop, no se le muestra al modelo: anota lo que se propuso en el turno."""
    _registrar_propuestas(estado, propuestas)
    return {"propuestos": list(estado["propuestos"])}


@mcp.tool()
def agregar_al_carrito(sku: str, cantidad: StrictInt) -> dict:
    """Agrega al carrito un producto que ya propusiste, solo después de que el cliente
    lo confirmó de forma explícita («sí», «dale», «agregalo»). «Puede ser» o «lo pienso»
    no son confirmación. La cantidad es la que pide el cliente; si no dice nada, es 1.
    """
    try:
        _agregar_al_carrito(estado, sku, cantidad)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {
        "agregado": {"sku": sku, "cantidad": cantidad},
        "carrito": dict(estado["carrito"]),
    }


@mcp.tool()
def quitar_del_carrito(sku: str) -> dict:
    """Saca del carrito el producto completo (todas sus unidades), cuando el cliente
    se arrepiente y pide quitarlo."""
    try:
        _quitar_del_carrito(estado, sku)
    except ValueError as error:
        raise ToolError(str(error)) from error
    descuentos.pop(sku, None)
    return {"quitado": sku, "carrito": dict(estado["carrito"])}


@mcp.tool()
def guardar_preferencia(
    tipo: Literal["sin_fragancia", "marca_rechazada"], valor: str
) -> dict:
    """Guarda algo que el cliente dijo sobre sí mismo y vale para todas las conversaciones
    siguientes. Usá «sin_fragancia» con valor «si» si tiene alergia a las fragancias o pide
    que no tenga perfume. Usá «marca_rechazada» con el nombre de la marca si dice que una
    marca no le gustó o no la quiere más."""
    try:
        _guardar_preferencia(cliente_actual, tipo, valor)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {"guardada": {"tipo": tipo, "valor": valor}}


@mcp.tool()
def registrar_baja_contacto(motivo: str) -> dict:
    """Registra que el cliente pidió que no lo contacten más. El motivo es lo que dijo,
    en pocas palabras."""
    _guardar_baja(cliente_actual, fecha_actual, motivo)
    return {"baja": {"cliente_id": cliente_actual, "fecha": fecha_actual.isoformat()}}


@mcp.tool()
def avisar_cuando_haya_stock(sku: str) -> dict:
    """Anota que el cliente quiere que le avisen cuando vuelva el stock de un producto.
    Ofrecelo solo cuando el producto no tiene stock y no hay un reemplazo adecuado, y
    usala únicamente si el cliente acepta que le avisen."""
    _guardar_aviso_de_stock(cliente_actual, sku, fecha_actual)
    return {"aviso": {"sku": sku, "fecha": fecha_actual.isoformat()}}


@mcp.tool()
def derivar_a_farmaceutico(
    motivo: Literal[
        "consulta_de_salud", "medicamento_sin_stock", "medicamento_bajo_receta"
    ],
    detalle: str,
    sku: str | None = None,
) -> dict:
    """Deriva al farmacéutico lo que vos no podés resolver. Usala cuando el cliente hace
    una consulta de salud o pide que le recomiendes un medicamento («consulta_de_salud»),
    cuando un medicamento de venta libre no tiene stock («medicamento_sin_stock») o cuando
    el cliente pide un medicamento de venta bajo receta («medicamento_bajo_receta»). En
    esos casos no respondas la consulta, no ofrezcas otro medicamento y no agregues nada
    al carrito. Mandá el sku solo si la derivación es por un producto. En detalle escribí
    en una frase lo que contó el cliente, para que el farmacéutico no tenga que volver a
    preguntarle. Después explicale al cliente, con tus palabras, que lo ve el farmacéutico.
    """
    return {
        "derivado": {
            "motivo": motivo,
            "sku": sku,
            "detalle": detalle,
            "regla": REGLAS_DE_DERIVACION[motivo],
        }
    }


@mcp.tool()
def consultar_producto(sku: str) -> dict:
    """Consulta (sin modificar nada) los datos de un producto del catálogo: descripción,
    marca, necesidad, fragancia, talle, FPS, si es medicamento, si va bajo receta, precio
    y stock. Usala antes de proponer un producto, para saber qué es y si se puede ofrecer.
    """
    datos = _producto(sku)
    if datos is None:
        raise ToolError(
            f"No existe el producto {sku} en el catálogo. "
            f"Usá solo los SKUs que te dio el sistema o que devolvieron las otras tools."
        )
    return datos


@mcp.tool()
def buscar_producto(texto: str) -> dict:
    """Consulta (sin modificar nada) el catálogo por nombre. Usala cuando el cliente
    nombra un producto sin decir el código (por ejemplo «el Cardiopres de siempre»):
    pasá solo el nombre del producto, sin palabras de más. Devuelve hasta cinco
    productos con su descripción, marca, si es medicamento, si va bajo receta, precio
    y stock. Si el cliente pide un medicamento de venta bajo receta, derivalo al
    farmacéutico con ese SKU; si la lista viene vacía o hay varios parecidos, preguntale
    cuál quiere en lugar de adivinar.
    """
    return {"productos": _buscar_productos(texto)}


@mcp.tool()
def buscar_sustitutos(sku: str) -> dict:
    """Consulta (sin modificar nada) los candidatos para reemplazar un producto sin stock.
    Los candidatos son de la misma subcategoría, con stock, de contenido y precio
    comparables, ordenados del más parecido en precio al menos parecido. La búsqueda NO
    filtra necesidad, talle ni FPS: elegí vos uno que sirva para lo mismo (misma
    necesidad; en pañales, el mismo talle; en protectores solares, FPS igual o mayor)
    y que respete las preferencias del cliente. Si ninguno es válido, o la lista viene
    vacía, decile al cliente que no hay un reemplazo adecuado y ofrecele avisarle cuando
    vuelva el stock. Un medicamento o una leche infantil nunca tienen sustitutos: la
    lista vacía en esos casos no significa que haya que ofrecer otra cosa.
    """
    return {"candidatos": _sustitutos_de(sku, cargar_parametros())}


@mcp.tool()
def buscar_complementos(sku: str) -> dict:
    """Consulta (sin modificar nada) los productos que se suelen comprar junto con el
    producto que le estás proponiendo al cliente. Elegí UNO que le sirva a este cliente
    y proponelo. No sirve un candidato si: ya_lo_compra_habitualmente es true, ya está
    en el carrito, tiene fragancia y el cliente es sin_fragancia, o es de una marca que
    el cliente rechazó (consultá sus preferencias). Si ninguno sirve, o la lista viene
    vacía, no propongas nada. Nunca propongas un producto que no esté en esta lista.
    """
    return {"candidatos": _complementos_de(cliente_actual, sku, cargar_parametros())}


@mcp.prompt()
def reglas_de_la_casa() -> str:
    """Las reglas de la casa de Farmacias Ceibo para el canal de reposición."""
    return RUTA_REGLAS.read_text(encoding="utf-8")


@mcp.tool()
def consultar_descuento(sku: str) -> dict:
    """Consulta (sin modificar nada) si a este cliente se le puede ofrecer un cupon de
    descuento por un producto y hasta que porcentaje (el maximo depende de su segmento).
    Usala solo cuando el cliente pregunta por un descuento o duda por el precio. Si
    «permitido» es false, decile que no hay descuento para ese producto y por que
    (regla 7); no ofrezcas nada. Si es true, ofrece un cupon de hasta «maximo_pct».
    """
    return descuento_para(cliente_actual, sku, cargar_parametros())


@mcp.tool()
def aplicar_descuento(sku: str, porcentaje: StrictInt) -> dict:
    """Aplica un cupon de descuento (en porcentaje) a un producto que ya esta en el carrito,
    hasta el maximo que devuelve consultar_descuento. Usala solo despues de que el cliente
    acepto el descuento y de haber agregado el producto. Nunca en medicamentos ni en
    leches infantiles."""
    if sku not in estado["carrito"]:
        raise ToolError(
            f"{sku} no está en el carrito: primero agregalo (con la confirmacion del "
            "cliente) y después aplica el descuento."
        )
    info = descuento_para(cliente_actual, sku, cargar_parametros())
    rechazo = rechazo_de_descuento(info, porcentaje)
    if rechazo is not None:
        raise ToolError(rechazo)
    descuentos[sku] = porcentaje
    return {
        "descuento": {"sku": sku, "porcentaje": porcentaje},
        "descuentos": dict(descuentos),
        "carrito": dict(estado["carrito"]),
    }


@mcp.tool()
def consultar_preferencias() -> dict:
    """Consulta (sin modificar nada) lo que el cliente de esta conversación dijo antes sobre
    sí mismo: si no tolera las fragancias y qué marcas rechazó. Usala antes de proponer un
    producto, para no ofrecerle nada que no respete esas preferencias."""
    return _leer_preferencias(cliente_actual)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cliente_id")
    parser.add_argument("fecha", type=date.fromisoformat)
    args = parser.parse_args()
    cliente_actual = args.cliente_id
    fecha_actual = args.fecha
    mcp.run(transport="stdio")
