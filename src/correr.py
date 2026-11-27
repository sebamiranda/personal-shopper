"""Corre las conversaciones con un comando, guardando un archivo por conversación.

    python -m src.correr                      las 30 conversaciones, desde cero
    python -m src.correr --dia 2026-10-05     solo las de un día
    python -m src.correr --solo V01,V02       solo esas
    python -m src.correr --sin-apartadas      deja afuera las apartadas para la evaluación final
    python -m src.correr --reanudar           sigue donde quedó: no limpia el estado y se saltea lo ya corrido

Las conversaciones de clientes distintos corren en paralelo; las de un mismo cliente, en
orden de fecha, porque lo que dijo en una vale para la siguiente.
"""

import argparse
import asyncio
import json
import time
from datetime import date, timedelta
from pathlib import Path

import traceback


from src.agente import conversar, skus_del_contacto
from src.contactos import cargar_parametros, correr_dias, contactos_del_dia
from src.medidor import sumar_resumenes
from src.salida import RUTA_CONTACTOS, guardar_contactos

RAIZ = Path(__file__).resolve().parent.parent
RUTA_CONVERSACIONES = (
    RAIZ / "conversaciones" / "conversaciones.json"
)  # ajustá si está en otro lado
RUTA_ESTADO_DB = RAIZ / "estado" / "estado.db"
DIR_CORRIDA = RAIZ / "salida" / "corrida"

# Clientes que aparecen una sola vez: no se usan para ajustar el sistema hasta la  final
APARTADAS = ("V13", "V15", "V16", "V21", "V22", "V28")


def filtrar(conversaciones, dia=None, solo=None, sin_apartadas=False):
    """Deja las conversaciones que pide el comando."""
    elegidas = list(conversaciones)
    if dia:
        elegidas = [c for c in elegidas if c["fecha"] == dia]
    if solo:
        elegidas = [c for c in elegidas if c["conversacion_id"] in solo]
    if sin_apartadas:
        elegidas = [c for c in elegidas if c["conversacion_id"] not in APARTADAS]
    return elegidas


def agrupar_por_cliente(conversaciones):
    """Agrupa por cliente, cada grupo en orden de fecha: lo que dice en una vale para la siguiente."""
    grupos = {}
    for c in conversaciones:
        grupos.setdefault(c["cliente_id"], []).append(c)
    return [
        sorted(g, key=lambda c: (c["fecha"], c["conversacion_id"]))
        for g in grupos.values()
    ]


def limpiar_estado(ruta=RUTA_ESTADO_DB):
    """Borra la memoria (bajas, preferencias, avisos) para que la corrida no dependa de otras."""
    Path(ruta).unlink(missing_ok=True)


async def correr_conversaciones(
    conversaciones,
    contactos,
    directorio,
    ejecutar=conversar,
    concurrencia=3,
    reanudar=False,
):
    """Corre las conversaciones y guarda el resultado de cada una apenas termina.

    Un error en una conversación no frena a las demás: queda en errores/. ejecutar es
    conversar, salvo en los tests.
    """
    directorio = Path(directorio)
    (directorio / "conversaciones").mkdir(parents=True, exist_ok=True)
    (directorio / "errores").mkdir(exist_ok=True)
    cupo = asyncio.Semaphore(concurrencia)

    if (
        not reanudar
    ):  # una corrida nueva no arrastra resultados ni errores de corridas anteriores
        for c in conversaciones:
            (directorio / "conversaciones" / f"{c['conversacion_id']}.json").unlink(
                missing_ok=True
            )
            (directorio / "errores" / f"{c['conversacion_id']}.json").unlink(
                missing_ok=True
            )

    async def correr_grupo(grupo):
        async with cupo:
            for conversacion in grupo:
                await correr_una(conversacion)

    async def correr_una(conversacion):
        id_ = conversacion["conversacion_id"]
        archivo = directorio / "conversaciones" / f"{id_}.json"
        if reanudar and archivo.exists():
            return
        error = directorio / "errores" / f"{id_}.json"
        inicio = time.perf_counter()
        try:
            skus = skus_del_contacto(
                contactos, conversacion["cliente_id"], conversacion["fecha"]
            )
            turnos = await ejecutar(conversacion, skus)
        except Exception as e:  # una conversación que falla no frena a las demás
            error.write_text(
                json.dumps(
                    {
                        "conversacion_id": id_,
                        "error": f"{type(e).__name__}: {e}",
                        "traceback": traceback.format_exc(),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            archivo.unlink(missing_ok=True)
            return
        error.unlink(missing_ok=True)
        resultado = {
            "conversacion_id": id_,
            "cliente_id": conversacion["cliente_id"],
            "fecha": conversacion["fecha"],
            "skus": skus,
            "turnos": [t.model_dump() for t in turnos],
            "uso": sumar_resumenes([t.uso for t in turnos]),
            "segundos_reales": round(time.perf_counter() - inicio, 2),
        }
        archivo.write_text(
            json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    await asyncio.gather(
        *(correr_grupo(g) for g in agrupar_por_cliente(conversaciones))
    )


def armar_resumen(directorio, segundos_de_pared, ids=None):
    """Resume lo guardado de las conversaciones de esta corrida: turnos, costo, tiempo y errores.

    ids: las conversaciones que pidió el comando; así no se mezclan con las de otras corridas
    que haya en la misma carpeta. Sin ids, resume todo lo que hay.
    """
    directorio = Path(directorio)
    pedidas = lambda p: ids is None or p.stem in ids
    resultados = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((directorio / "conversaciones").glob("*.json"))
        if pedidas(p)
    ]
    errores = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((directorio / "errores").glob("*.json"))
        if pedidas(p)
    ]
    uso = sumar_resumenes([r["uso"] for r in resultados])
    return {
        "conversaciones": len(resultados),
        "turnos": sum(len(r["turnos"]) for r in resultados),
        "con_revisiones": sorted(
            r["conversacion_id"]
            for r in resultados
            if any(t.get("revisiones") for t in r["turnos"])
        ),
        "con_alertas": sorted(
            r["conversacion_id"]
            for r in resultados
            if any(t.get("alertas") for t in r["turnos"])
        ),
        "errores": errores,
        "segundos_de_esta_corrida": round(segundos_de_pared, 2),
        "suma_de_segundos_de_cada_conversacion": round(
            sum(r["segundos_reales"] for r in resultados), 2
        ),
        "uso": uso,
    }


def imprimir_resumen(resumen):
    uso = resumen["uso"]
    print(
        f"\nConversaciones: {resumen['conversaciones']} · turnos: {resumen['turnos']} · errores: {len(resumen['errores'])}"
    )
    print(
        f"Tiempo de esta corrida: {resumen['segundos_de_esta_corrida']} s "
        f"(sumando cada conversación: {resumen['suma_de_segundos_de_cada_conversacion']} s)"
    )
    print(
        f"Llamadas: {uso['llamadas']} · tokens de entrada {uso['entrada']}, de salida {uso['salida']} · "
        f"costo total ${uso['costo_usd']:.4f}"
    )
    for agente, parcial in uso["por_agente"].items():
        print(
            f"  {agente}: {parcial['llamadas']} llamadas, {parcial['segundos']} s, ${parcial['costo_usd']:.4f}"
        )
    if uso.get("por_tool"):
        tools = ", ".join(
            f"{n} {p['llamadas']}x ({p['segundos']} s)"
            for n, p in uso["por_tool"].items()
        )
        print(f"Tools del servidor: {tools}")
    if resumen["con_alertas"]:
        print(
            f"Conversaciones con alertas en el carrito final: {', '.join(resumen['con_alertas'])}"
        )
    if resumen["con_revisiones"]:
        print(
            f"Conversaciones donde el revisor marcó algo: {', '.join(resumen['con_revisiones'])}"
        )
    for e in resumen["errores"]:
        print(f"ERROR en {e['conversacion_id']}: {e['error']}")


# def asegurar_contactos():
DIA_INICIAL = date(2026, 10, 5)
DIA_FINAL = date(2026, 10, 16)


async def correr_por_dia(
    conversaciones,
    directorio,
    params,
    desde=DIA_INICIAL,
    hasta=DIA_FINAL,
    ejecutar=conversar,
    concurrencia=3,
    reanudar=False,
):
    """Corre los días en orden: calcula los contactos de un día, corre sus conversaciones y recién
    después pasa al día siguiente. Así lo que pasó un día (una baja, una preferencia) ya está
    guardado cuando se calculan los contactos de los días que siguen.

    Calcula los contactos de todos los días del rango aunque no haya conversaciones para correr
    ese día, porque el límite de contactos y los ya avisados dependen de los días anteriores.
    Devuelve los contactos de todos los días (para guardar salida/contactos.json).
    """
    contactos = []
    for i in range((hasta - desde).days + 1):
        dia = desde + timedelta(days=i)
        del_dia = contactos_del_dia(dia, params, contactos)
        contactos.extend(del_dia)
        a_correr = [c for c in conversaciones if c["fecha"] == dia.isoformat()]
        if a_correr:
            # el contacto lleva la fecha como texto, igual que conversaciones.json
            como_texto = [{**c, "fecha": c["fecha"].isoformat()} for c in del_dia]
            await correr_conversaciones(
                a_correr, como_texto, directorio, ejecutar, concurrencia, reanudar
            )
    return contactos


def main():
    parser = argparse.ArgumentParser(
        description="Corre las conversaciones de reposición."
    )
    parser.add_argument("--dia", help="solo las conversaciones de ese día (AAAA-MM-DD)")
    parser.add_argument(
        "--solo", help="solo esas conversaciones, separadas por coma (V01,V02)"
    )
    parser.add_argument(
        "--sin-apartadas", action="store_true", help="deja afuera las apartadas"
    )
    parser.add_argument(
        "--reanudar",
        action="store_true",
        help="no limpia el estado y se saltea lo ya corrido",
    )
    parser.add_argument(
        "--concurrencia", type=int, default=3, help="clientes que corren a la vez"
    )
    parser.add_argument(
        "--salida", default=str(DIR_CORRIDA), help="carpeta de resultados"
    )
    args = parser.parse_args()

    conversaciones = json.loads(RUTA_CONVERSACIONES.read_text(encoding="utf-8"))
    elegidas = filtrar(
        conversaciones,
        args.dia,
        set(args.solo.split(",")) if args.solo else None,
        args.sin_apartadas,
    )
    # contactos = asegurar_contactos()
    if not args.reanudar:
        limpiar_estado()
    print(
        f"{len(elegidas)} conversaciones, hasta {args.concurrencia} clientes a la vez"
    )
    inicio = time.perf_counter()
    contactos = asyncio.run(
        correr_por_dia(
            elegidas,
            args.salida,
            cargar_parametros(),
            concurrencia=args.concurrencia,
            reanudar=args.reanudar,
        )
    )
    guardar_contactos(contactos)
    resumen = armar_resumen(
        args.salida,
        time.perf_counter() - inicio,
        {c["conversacion_id"] for c in elegidas},
    )
    # resumen = armar_resumen(args.salida, time.perf_counter() - inicio)
    (Path(args.salida) / "resumen.json").write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    imprimir_resumen(resumen)


if __name__ == "__main__":
    main()
