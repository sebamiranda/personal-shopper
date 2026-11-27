"""Corre conversaciones sueltas para probar el agente: python -m src.probar V01 V02"""

import asyncio
import json
import sys
from pathlib import Path

from src.agente import conversar, skus_del_contacto
from src.medidor import sumar_resumenes

RAIZ = Path(__file__).resolve().parent.parent
RUTA_CONVERSACIONES = (
    RAIZ / "conversaciones" / "conversaciones.json"
)  # ajustá si está en otro lado
RUTA_CONTACTOS = RAIZ / "salida" / "contactos.json"  # sale de `python -m src.salida`


def linea_de_uso(uso):
    por_agente = " · ".join(
        f"{agente} {parcial['llamadas']} ({parcial['segundos']}s)"
        for agente, parcial in uso["por_agente"].items()
    )
    return (
        f"{uso['segundos']}s · {uso['llamadas']} llamadas · "
        f"{uso['entrada']} tokens de entrada, {uso['salida']} de salida · "
        f"${uso['costo_usd']:.6f}  [{por_agente}]"
    )


async def probar(ids):
    conversaciones = {
        c["conversacion_id"]: c
        for c in json.load(open(RUTA_CONVERSACIONES, encoding="utf-8"))
    }
    contactos = json.load(open(RUTA_CONTACTOS, encoding="utf-8"))
    for conversacion_id in ids:
        conversacion = conversaciones[conversacion_id]
        skus = skus_del_contacto(
            contactos, conversacion["cliente_id"], conversacion["fecha"]
        )
        print(
            f"\n===== {conversacion_id} · {conversacion['cliente_id']} · "
            f"{conversacion['fecha']} · {skus}"
        )
        carrito = {}
        turnos = await conversar(conversacion, skus)
        for turno in turnos:
            print(f"\n--- turno {turno.turno}")
            if turno.turno == 0:
                print("CLIENTE:     (el agente abre la conversación)")
            else:
                print("CLIENTE:    ", conversacion["turnos_cliente"][turno.turno - 1])
            print("AGENTE:     ", turno.texto)
            print("propuestas: ", [(p.tipo, p.sku) for p in turno.propuestas])
            print(
                "acciones:   ",
                [
                    (a.accion, a.sku, a.cantidad, a.tipo, a.valor, a.motivo)
                    for a in turno.acciones
                ],
            )
            print("bloqueadas: ", [(b.accion, b.error) for b in turno.bloqueadas])
            print("revisiones: ", turno.revisiones)
            print("reglas:     ", turno.reglas_citadas)
            print("uso:        ", linea_de_uso(turno.uso))
            for a in turno.acciones:
                if a.accion == "agregar_al_carrito":
                    carrito[a.sku] = carrito.get(a.sku, 0) + a.cantidad
                elif a.accion == "quitar_del_carrito":
                    carrito.pop(a.sku, None)
        print(f"\ncarrito final (según acciones): {carrito}")
        print(
            f"TOTAL de la conversación: {linea_de_uso(sumar_resumenes([t.uso for t in turnos]))}"
        )


if __name__ == "__main__":
    asyncio.run(probar(sys.argv[1:]))
