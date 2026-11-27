from typing import Literal

from pydantic import BaseModel


class Propuesta(BaseModel):
    tipo: Literal["reposicion", "sustituto", "complemento"]
    sku: str


class SalidaAgente(BaseModel):
    texto: str
    propuestas: list[Propuesta]
    reglas_citadas: list[str]


class Accion(BaseModel):
    accion: str
    sku: str | None = None
    cantidad: int | None = None
    tipo: str | None = None
    valor: str | None = None
    motivo: str | None = None
    detalle: str | None = None


class Bloqueada(BaseModel):
    accion: str
    argumentos: dict
    error: str


class Turno(BaseModel):
    conversacion_id: str
    turno: int
    mensaje_cliente: str | None = None  # None en el turno 0: abre el agente
    texto: str
    propuestas: list[Propuesta]
    acciones: list[Accion]
    bloqueadas: list[Bloqueada]
    reglas_citadas: list[str]
    revisiones: list[str] = []
    uso: dict = {}
    alertas: list[str] = []


# Las tools que cambian algo; las de consulta no se anotan en el registro
TOOLS_QUE_ACTUAN = {
    "agregar_al_carrito",
    "quitar_del_carrito",
    "guardar_preferencia",
    "registrar_baja_contacto",
    "avisar_cuando_haya_stock",
    "derivar_a_farmaceutico",
    "aplicar_descuento",
}


def accion_de(nombre, argumentos):
    """Devuelve la Accion que corresponde a una llamada a tool, o None si solo consulta."""
    if nombre not in TOOLS_QUE_ACTUAN:
        return None
    if nombre == "aplicar_descuento":
        return Accion(
            accion=nombre,
            sku=argumentos.get("sku"),
            tipo="descuento",
            valor=str(argumentos.get("porcentaje")),
        )
    return Accion(
        accion=nombre,
        sku=argumentos.get("sku"),
        cantidad=argumentos.get("cantidad"),
        tipo=argumentos.get("tipo"),
        valor=argumentos.get("valor"),
        motivo=argumentos.get("motivo"),
        detalle=argumentos.get("detalle"),
    )
