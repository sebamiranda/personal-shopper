"""Resumen para el farmacéutico: lo que el cliente ya contó cuando el agente lo derivó.

python -m src.derivaciones            lee salida/corrida y escribe salida/corrida/derivaciones.json
"""

import json
from pathlib import Path

from src.db import producto

RAIZ = Path(__file__).resolve().parent.parent
DIR_CORRIDA = RAIZ / "salida" / "corrida"


def derivaciones_de(resultado):
    """Devuelve las derivaciones de una conversación guardada, listas para el farmacéutico."""
    derivaciones = []
    for turno in resultado["turnos"]:
        for accion in turno["acciones"]:
            if accion["accion"] != "derivar_a_farmaceutico":
                continue
            datos = producto(accion["sku"]) if accion["sku"] else None
            derivaciones.append(
                {
                    "conversacion_id": resultado["conversacion_id"],
                    "cliente_id": resultado["cliente_id"],
                    "fecha": resultado["fecha"],
                    "turno": turno["turno"],
                    "motivo": accion["motivo"],
                    "sku": accion["sku"],
                    "producto": datos["descripcion"] if datos else None,
                    "lo_que_conto_el_cliente": accion["detalle"],
                    "regla": next(
                        (r for r in turno["reglas_citadas"] if r.startswith("Regla 3")),
                        None,
                    ),
                    "respuesta_al_cliente": turno["texto"],
                }
            )
    return derivaciones


def todas_las_derivaciones(directorio=DIR_CORRIDA):
    derivaciones = []
    for archivo in sorted((Path(directorio) / "conversaciones").glob("*.json")):
        derivaciones.extend(
            derivaciones_de(json.loads(archivo.read_text(encoding="utf-8")))
        )
    return derivaciones


def main():
    derivaciones = todas_las_derivaciones()
    (DIR_CORRIDA / "derivaciones.json").write_text(
        json.dumps(derivaciones, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for d in derivaciones:
        print(
            f"{d['conversacion_id']} · {d['cliente_id']} · {d['motivo']} · {d['producto'] or '-'}"
        )
        print(f"    el cliente contó: {d['lo_que_conto_el_cliente']}")
    print(f"\n{len(derivaciones)} derivaciones")


if __name__ == "__main__":
    main()
