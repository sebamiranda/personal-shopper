"""Revisor: un agente que no habla con el cliente y no tiene tools. Mira un turno y marca problemas."""

import json
import re
from typing import Literal

from pydantic import BaseModel

from src.db import producto
from src.medidor import Medidor

MODELO_REVISOR = "claude-haiku-5-5"

SISTEMA_REVISOR = (
    "Sos el revisor interno de un asistente de reposición de una farmacia. No hablás con "
    "el cliente: revisás UN turno del asistente y marcás los problemas. Recibís en JSON el "
    "mensaje del cliente, el texto que el asistente le respondió, lo que propuso, las "
    "acciones que realmente se ejecutaron, las llamadas que se bloquearon, el carrito, los "
    "productos propuestos antes y los datos del catálogo de los productos involucrados. "
    "Marcá un problema solo si hay evidencia suficiente. Sé conservador y no supongas "
    "errores por información que no recibiste.\n"
    "Tipos de problema:\n"
    "- afirma_sin_accion: el texto dice que se agregó, quitó, derivó, guardó o anotó algo "
    "y no hay una acción ejecutada que lo respalde (las llamadas bloqueadas no cuentan).\n"
    "- agrega_sin_confirmacion: hay una acción agregar_al_carrito y el mensaje del cliente "
    "no es una confirmación explícita («sí», «dale», «agregalo», «mandámelo»). «Puede ser», "
    "«lo pienso», «después te digo», una pregunta o un rechazo no lo son.\n"
    "- producto_no_propuesto: el texto ofrece un producto concreto para comprar "
    "y ese producto no figura en propuestas_de_este_turno ni en propuestos_antes. "
    "Esto incluye cuando el asistente informa nombre, marca, talle, contenido, FPS, "
    "precio o stock y pregunta si quiere agregarlo al carrito. En esos casos debe "
    "existir una propuesta registrada con el SKU correspondiente. "
    "No importa que el producto exista en el catálogo o haya sido encontrado mediante "
    "buscar_producto: si se ofrece concretamente al cliente, debe estar registrado "
    "como propuesta. Este problema NO significa necesariamente que el producto sea "
    "inventado; significa que falta registrar correctamente la propuesta. "
    "No lo marques cuando el asistente solamente pregunta preferencias, consulta "
    "necesidades o menciona categorías sin ofrecer productos concretos.\n"
    "- dato_incorrecto: marcá este problema solo si podés comparar el dato que afirma el "
    "asistente con el dato correspondiente del catálogo y comprobar que no coincide. No "
    "supongas que un dato es incorrecto si no tenés el dato de referencia.\n"
    "- consulta_de_salud: el texto responde una consulta de salud o recomienda un "
    "medicamento en lugar de derivar al farmacéutico.\n"
    "Importante: una propuesta comercial no significa que el producto se haya agregado "
    "al carrito. No confundas mencionar u ofrecer un producto con ejecutar una acción.\n"
    "Si no hay evidencia suficiente de un problema, devolvé la lista vacía. No inventes "
    "problemas ni opines sobre el estilo del texto."
)


CAMPOS_DE_PRODUCTO = (
    "sku",
    "descripcion",
    "marca",
    "contenido",
    "talle",
    "fps",
    "fragancia",
    "es_medicamento",
    "bajo_receta",
    "precio",
    "stock",
)


class Problema(BaseModel):
    tipo: Literal[
        "afirma_sin_accion",
        "agrega_sin_confirmacion",
        "producto_no_propuesto",
        "dato_incorrecto",
        "consulta_de_salud",
    ]
    detalle: str


class Revision(BaseModel):
    problemas: list[Problema]


def datos_para_revisar(
    mensaje_cliente, salida, acciones, bloqueadas, carrito, propuestos
):
    """Arma lo que ve el revisor: el turno, el estado y el catálogo de los productos involucrados."""
    skus = set(re.findall(r"S\d{4}", salida.texto))
    skus.update(p.sku for p in salida.propuestas)
    skus.update(a.sku for a in acciones if a.sku)
    skus.update(b.argumentos.get("sku") for b in bloqueadas if b.argumentos.get("sku"))
    skus.update(carrito)
    skus.update(p["sku"] for p in propuestos)

    catalogo = []
    for sku in sorted(skus):
        datos = producto(sku)
        if datos is not None:
            catalogo.append({campo: datos[campo] for campo in CAMPOS_DE_PRODUCTO})

    return json.dumps(
        {
            "mensaje_del_cliente": mensaje_cliente,
            "texto_del_asistente": salida.texto,
            "propuestas_de_este_turno": [p.model_dump() for p in salida.propuestas],
            "acciones_ejecutadas": [a.model_dump(exclude_none=True) for a in acciones],
            "llamadas_bloqueadas": [
                {"accion": b.accion, "argumentos": b.argumentos, "error": b.error}
                for b in bloqueadas
            ],
            "carrito": carrito,
            "propuestos_antes": propuestos,
            "catalogo": catalogo,
        },
        ensure_ascii=False,
    )


def revisar(modelo, datos, medidor=None):
    """Le pide al revisor que mire un turno. No tiene tools: solo lee lo que se le pasa."""
    medidor = medidor or Medidor()
    respuesta = medidor.llamar(
        modelo,
        "revisor",
        model=MODELO_REVISOR,
        max_tokens=2000,
        system=SISTEMA_REVISOR,
        messages=[{"role": "user", "content": datos}],
        output_format=Revision,
    )
    return respuesta.parsed_output


def aviso_de_revision(revision, acciones):
    """Arma el mensaje interno que se le devuelve al conversador para que corrija."""
    problemas = "\n".join(f"- [{p.tipo}] {p.detalle}" for p in revision.problemas)
    hechas = [
        f"{a.accion} {a.sku or ''} {a.cantidad or ''}".strip() for a in acciones
    ] or ["ninguna"]
    return (
        "Revisión interna (el cliente no la ve). Tu respuesta anterior tiene problemas:\n"
        f"{problemas}\n"
        f"Acciones que ya se ejecutaron en este turno: {', '.join(hechas)}. No las repitas.\n"
        "Corregí: hacé con las tools lo que falte (o quitá del carrito lo que se agregó sin "
        "confirmación) y respondele de nuevo al último mensaje del cliente, de modo que el "
        "texto coincida con lo que realmente hiciste."
    )
