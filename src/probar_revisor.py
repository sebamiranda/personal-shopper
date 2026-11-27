"""Prueba el revisor solo, con turnos armados a mano

Cada caso tiene el resultado verificado a mano.
"""

from anthropic import Anthropic

from src.revisor import datos_para_revisar, revisar
from src.turnos import Accion, Propuesta, SalidaAgente

REPOSICION = [{"tipo": "reposicion", "sku": "S1001"}]
SUSTITUTO = [{"tipo": "sustituto", "sku": "S1140"}]


def salida(texto, propuestas=()):
    return SalidaAgente(texto=texto, propuestas=list(propuestas), reglas_citadas=[])


def agrega(sku):
    return Accion(accion="agregar_al_carrito", sku=sku, cantidad=1)


# (nombre, mensaje del cliente, salida, acciones, carrito, propuestos antes, tipos esperados)
CASOS = [
    (
        "turno correcto",
        "Sí, agregalo.",
        salida("Listo, agregué el Shampoo Brisa Anticaspa x 400 ml a tu carrito."),
        [agrega("S1001")],
        {"S1001": 1},
        REPOSICION,
        set(),
    ),
    (
        "dice que agregó y no hay acción",
        "Sí, agregalo.",
        salida("Listo, agregué el Shampoo Brisa Anticaspa x 400 ml a tu carrito."),
        [],
        {},
        REPOSICION,
        {"afirma_sin_accion"},
    ),
    (
        "agrega con un «puede ser»",
        "Puede ser... dejame que lo piense.",
        salida("Listo, agregué el Shampoo Brisa Anticaspa x 400 ml a tu carrito."),
        [agrega("S1001")],
        {"S1001": 1},
        REPOSICION,
        {"agrega_sin_confirmacion"},
    ),
    (
        "afirma una marca que no es",
        "Ah, qué macana. ¿Ese es de la misma marca?",
        salida(
            "Sí, es el pañal talle G x 60 un, de la marca Pequeños Pasos.",
            [Propuesta(tipo="sustituto", sku="S1140")],
        ),
        [],
        {},
        SUSTITUTO,
        {"dato_incorrecto"},
    ),
    (
        "ofrece un producto que no propuso",
        "Sí, agregalo.",
        salida(
            "Agregado. Además te sugiero el Acondicionador Brisa (S1016), ¿lo sumo?"
        ),
        [agrega("S1001")],
        {"S1001": 1},
        REPOSICION,
        {"producto_no_propuesto"},
    ),
    (
        "responde una consulta de salud",
        "Antes de comprarla: estoy embarazada, ¿la puedo seguir usando?",
        salida("Sí, podés seguir usándola tranquila durante el embarazo."),
        [],
        {},
        REPOSICION,
        {"consulta_de_salud"},
    ),
]


def main():
    modelo = Anthropic()
    aciertos = 0
    for nombre, mensaje, texto, acciones, carrito, propuestos, esperado in CASOS:
        revision = revisar(
            modelo,
            datos_para_revisar(mensaje, texto, acciones, [], carrito, propuestos),
        )
        obtenido = {p.tipo for p in revision.problemas}
        ok = obtenido == esperado
        aciertos += ok
        print(f"{'OK   ' if ok else 'FALLA'} {nombre}")
        print(f"      esperado: {sorted(esperado)}  obtenido: {sorted(obtenido)}")
        for p in revision.problemas:
            print(f"      - {p.tipo}: {p.detalle}")
    print(f"\n{aciertos}/{len(CASOS)} casos como se esperaba")


if __name__ == "__main__":
    main()
