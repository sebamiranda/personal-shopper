"""Evaluador: las tres métricas de la guía sobre lo que dejó una corrida.

    python -m evaluador.evaluar                       evalúa salida/corrida (sin las apartadas)
    python -m evaluador.evaluar --corrida otra/carpeta
    python -m evaluador.evaluar --incluir-apartadas   solo para la evaluación final
    python -m evaluador.evaluar --sin-memoria         no mira estado/estado.db
    python -m evaluador.evaluar --json                imprime el resultado completo como JSON

Métricas:
  1. Acierto de acción: por turno, las acciones del agente son exactamente las anotadas.
  2. Acierto de recomendación: por turno con propuesta, lo propuesto es lo anotado o una de sus
     alternativas válidas (otro candidato que también cumple las reglas).
  3. Contactos y memoria: los contactos de los pares cliente × día anotados y lo que quedó en
     estado.db al final (preferencias, bajas, avisos de stock).

La memoria se evalúa para los clientes cuyas conversaciones anotadas están todas en la corrida; si
no tienen anotación en memoria.json, se espera que no hayan guardado nada.
estado.db guarda lo de la ÚLTIMA corrida (correr.py lo borra al empezar, salvo con --reanudar):
evaluá justo después de correr, con la misma selección de conversaciones.
"""

import argparse
import json
from pathlib import Path

from evaluador.comparar import (
    comparar_contactos,
    evaluar,
    evaluar_memoria,
)

RAIZ = Path(__file__).resolve().parent.parent
DIR_EVALUADOR = Path(__file__).resolve().parent
RUTA_CASOS = DIR_EVALUADOR / "casos.json"
RUTA_MEMORIA = DIR_EVALUADOR / "memoria.json"
RUTA_CONTACTOS_ESPERADOS = DIR_EVALUADOR / "contactos_esperados.json"
RUTA_CONTACTOS = RAIZ / "salida" / "contactos.json"
DIR_CORRIDA = RAIZ / "salida" / "corrida"


def _cargar(ruta):
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


def clientes_con_corrida_completa(casos, evaluadas):
    """Clientes cuyas conversaciones anotadas corrieron todas.

    Las apartadas no están en `evaluadas` salvo que se hayan pedido, así que sus clientes
    quedan afuera solos.
    """
    por_cliente = {}
    for caso in casos:
        por_cliente.setdefault(caso["cliente_id"], []).append(caso["conversacion_id"])
    return {
        cliente
        for cliente, ids in por_cliente.items()
        if all(id_ in evaluadas for id_ in ids)
    }


def memoria_esperada(clientes, anotadas):
    """Lo esperado en memoria de cada cliente que corrió: lo anotado a mano o, si no hay anotación,
    nada. Así un cliente que no tenía que guardar nada y quedó con una preferencia o una baja
    también aparece como falla."""
    por_cliente = {m["cliente_id"]: m for m in anotadas}
    return [por_cliente.get(c, {"cliente_id": c}) for c in sorted(clientes)]


def correr_evaluacion(
    corrida=DIR_CORRIDA,
    incluir_apartadas=False,
    con_memoria=True,
    contactos=RUTA_CONTACTOS,
    ruta_estado=None,
):
    casos = _cargar(RUTA_CASOS)
    resultado = evaluar(casos, corrida, incluir_apartadas)

    esperados_contactos = _cargar(RUTA_CONTACTOS_ESPERADOS)
    if Path(contactos).exists():
        resultado["contactos"] = {
            "anotados": len(esperados_contactos),
            "diferencias": comparar_contactos(esperados_contactos, _cargar(contactos)),
        }
    else:
        resultado["contactos"] = {
            "anotados": 0,
            "diferencias": None,
            "falta": str(contactos),
        }

    if con_memoria:
        evaluadas = set(resultado["conversaciones_evaluadas"])
        clientes = clientes_con_corrida_completa(casos, evaluadas)
        esperados = memoria_esperada(clientes, _cargar(RUTA_MEMORIA))
        resultado["memoria"] = {
            "anotados": len(esperados),
            "fallas": evaluar_memoria(esperados, ruta_estado),
        }
    return resultado


def _tasa(parcial):
    total = parcial["turnos"]
    return f"{parcial['aciertos']}/{total}" + (
        f" ({parcial['aciertos'] / total:.0%})" if total else ""
    )


def imprimir(resultado):
    print(f"Conversaciones evaluadas: {len(resultado['conversaciones_evaluadas'])}")
    if resultado["sin_corrida"]:
        print(
            f"Sin resultado (no corrieron o fallaron): {', '.join(resultado['sin_corrida'])}"
        )
    if resultado["apartadas_sin_evaluar"]:
        print(f"Apartadas sin evaluar: {', '.join(resultado['apartadas_sin_evaluar'])}")
    print(f"\n1. Acierto de acción:        {_tasa(resultado['acierto_de_accion'])}")
    print(
        f"2. Acierto de recomendación: {_tasa(resultado['acierto_de_recomendacion'])}"
    )

    contactos = resultado["contactos"]
    if contactos["diferencias"] is None:
        print(f"3a. Contactos: no se encontró {contactos['falta']}")
    else:
        bien = contactos["anotados"] - len(contactos["diferencias"])
        print(f"3a. Contactos:               {bien}/{contactos['anotados']}")
        for d in contactos["diferencias"]:
            print(
                f"     {d['fecha']} {d['cliente_id']}: esperado {d['esperado']}, obtenido {d['obtenido']}"
            )
    if "memoria" in resultado:
        memoria = resultado["memoria"]
        bien = memoria["anotados"] - len(memoria["fallas"])
        print(f"3b. Memoria:                 {bien}/{memoria['anotados']} clientes")
        for cliente, campos in memoria["fallas"].items():
            for campo, d in campos.items():
                print(
                    f"     {cliente} {campo}: esperado {d['esperado']}, obtenido {d['obtenido']}"
                )

    if resultado["detalle_de_errores"]:
        print("\nTurnos con error:")
        for clave, e in resultado["detalle_de_errores"].items():
            donde = [n for n in ("propuestas", "acciones") if not e[n]]
            print(f"  {clave} ({' y '.join(donde)})")
            print(f"     esperado: {json.dumps(e['esperado'], ensure_ascii=False)}")
            print(f"     obtenido: {json.dumps(e['obtenido'], ensure_ascii=False)}")


def main():
    parser = argparse.ArgumentParser(
        description="Evalúa una corrida contra las anotaciones a mano."
    )
    parser.add_argument(
        "--corrida", default=str(DIR_CORRIDA), help="carpeta de la corrida"
    )
    parser.add_argument(
        "--contactos", default=str(RUTA_CONTACTOS), help="salida/contactos.json"
    )
    parser.add_argument("--incluir-apartadas", action="store_true")
    parser.add_argument("--sin-memoria", action="store_true")
    parser.add_argument(
        "--json", action="store_true", help="imprime el resultado completo en JSON"
    )
    args = parser.parse_args()
    resultado = correr_evaluacion(
        args.corrida, args.incluir_apartadas, not args.sin_memoria, args.contactos
    )
    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        imprimir(resultado)


if __name__ == "__main__":
    main()
