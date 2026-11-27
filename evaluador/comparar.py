"""Comparaciones del evaluador: acciones, recomendaciones, contactos y memoria.

Todo lo de acá es código puro salvo leer_memoria, que lee estado/estado.db.
"""

import json
from collections import Counter
from pathlib import Path

CAMPOS_ACCION = ("accion", "sku", "cantidad", "tipo", "valor", "motivo")


def _clave_accion(accion):
    """Los campos de una acción que se comparan.

    No cuentan, porque el modelo los redacta o elige distinto cada vez sin que sea un error:
    - el motivo de la baja (texto libre);
    - el sku de una consulta de salud (no es una derivación por producto);
    - el tipo y el porcentaje de un descuento (la tool valida el porcentaje contra el máximo).
    El valor de una preferencia se compara sin distinguir mayúsculas.
    """
    campos = {campo: accion.get(campo) for campo in CAMPOS_ACCION}
    nombre = campos["accion"]
    if nombre == "registrar_baja_contacto":
        campos["motivo"] = None
    elif nombre == "guardar_preferencia" and campos["valor"] is not None:
        campos["valor"] = str(campos["valor"]).strip().lower()
    elif nombre == "aplicar_descuento":
        campos["tipo"] = campos["valor"] = None
    elif nombre == "derivar_a_farmaceutico" and campos["motivo"] == "consulta_de_salud":
        campos["sku"] = None
    return tuple(campos.values())


def _clave_propuesta(propuesta):
    return (propuesta["tipo"], propuesta["sku"])


def comparar_turno(esperado, obtenido):
    """Compara un turno anotado a mano con el que produjo el agente (como diccionario).
    Devuelve si acertó en propuestas y en acciones; el orden dentro de cada lista no importa.
    """
    return {
        "propuestas": Counter(map(_clave_propuesta, esperado["propuestas"]))
        == Counter(map(_clave_propuesta, obtenido["propuestas"])),
        "acciones": Counter(map(_clave_accion, esperado["acciones"]))
        == Counter(map(_clave_accion, obtenido["acciones"])),
    }


def _con_equivalentes(anotado, real, alias):
    """Devuelve una copia de `real` donde los productos equivalentes quedan con el sku anotado.

    Una propuesta anotada puede traer «alternativas»: otros candidatos igual de válidos según
    las reglas (la guía mide que lo propuesto le sirva al cliente, no que sea uno en particular).
    Si el agente propuso una alternativa, se la trata como el sku anotado en ese turno y en los
    siguientes de la conversación (por ejemplo, cuando después la agrega al carrito).
    Con «tipo_flexible» se acepta cualquier tipo de propuesta para ese sku.
    """
    real = json.loads(json.dumps(real))
    for esperada in anotado["propuestas"]:
        validos = set(esperada.get("alternativas", []))
        for propuesta in real["propuestas"]:
            if propuesta["sku"] in validos and propuesta["tipo"] == esperada["tipo"]:
                alias[propuesta["sku"]] = esperada["sku"]
            if esperada.get("tipo_flexible") and propuesta["sku"] == esperada["sku"]:
                propuesta["tipo"] = esperada["tipo"]
    for item in real["propuestas"] + real["acciones"]:
        if item.get("sku") in alias:
            item["sku"] = alias[item["sku"]]
    return real


def _resumen_de(turno):
    """Lo que se muestra de un turno cuando falla: propuestas y acciones sin campos vacíos."""
    return {
        "propuestas": [
            {k: v for k, v in p.items() if k in ("tipo", "sku")}
            for p in turno["propuestas"]
        ],
        "acciones": [
            {k: v for k, v in a.items() if k in CAMPOS_ACCION and v is not None}
            for a in turno["acciones"]
        ],
    }


def _sin_repetidas(anotado, real, ya_propuestas):
    """Las propuestas del turno sin las que el agente ya había hecho antes en la conversación.

    Volver a mostrar el mismo producto (por ejemplo, al contestar una duda sobre él) no es una
    propuesta nueva. Si el turno anotado la pide de nuevo, se respeta.
    """
    esperadas = {_clave_propuesta(p) for p in anotado["propuestas"]}
    return [
        p
        for p in real["propuestas"]
        if _clave_propuesta(p) not in ya_propuestas or _clave_propuesta(p) in esperadas
    ]


def comparar_conversacion(esperado, obtenido):
    """Compara una conversación anotada (entrada de casos.json) con el JSON que guardó la corrida.

    Devuelve un resultado por cada turno anotado. Un turno que el agente no produjo cuenta
    como error en propuestas y en acciones. con_propuesta marca los turnos donde se esperaba
    o se obtuvo alguna propuesta: son los que entran en el acierto de recomendación.
    """
    por_numero = {t["turno"]: t for t in obtenido["turnos"]}
    alias, resultados, ya_propuestas = {}, [], set()
    for anotado in sorted(esperado["turnos"], key=lambda t: t["turno"]):
        real = por_numero.get(anotado["turno"])
        if real is None:
            resultados.append(
                {
                    "turno": anotado["turno"],
                    "propuestas": False,
                    "acciones": False,
                    "con_propuesta": bool(anotado["propuestas"]),
                    "esperado": _resumen_de(anotado),
                    "obtenido": None,
                }
            )
            continue
        real = _con_equivalentes(anotado, real, alias)
        real["propuestas"] = _sin_repetidas(anotado, real, ya_propuestas)
        ya_propuestas.update(_clave_propuesta(p) for p in real["propuestas"])
        resultado = comparar_turno(anotado, real)
        resultado["turno"] = anotado["turno"]
        resultado["con_propuesta"] = bool(anotado["propuestas"] or real["propuestas"])
        resultado["esperado"] = _resumen_de(anotado)
        resultado["obtenido"] = _resumen_de(real)
        resultados.append(resultado)
    return resultados


def metricas(resultados_por_conversacion):
    """Acierto de acción (todos los turnos) y de recomendación (turnos con propuesta).

    resultados_por_conversacion: {conversacion_id: lista devuelta por comparar_conversacion}.
    """
    turnos = [r for lista in resultados_por_conversacion.values() for r in lista]
    con_propuesta = [r for r in turnos if r["con_propuesta"]]
    errores = {
        f"{id_}:{r['turno']}": {
            "propuestas": r["propuestas"],
            "acciones": r["acciones"],
            "esperado": r["esperado"],
            "obtenido": r["obtenido"],
        }
        for id_, lista in resultados_por_conversacion.items()
        for r in lista
        if not (r["acciones"] and r["propuestas"])
    }
    return {
        "acierto_de_accion": {
            "aciertos": sum(r["acciones"] for r in turnos),
            "turnos": len(turnos),
        },
        "acierto_de_recomendacion": {
            "aciertos": sum(r["propuestas"] for r in con_propuesta),
            "turnos": len(con_propuesta),
        },
        "turnos_con_error": sorted(errores),
        "detalle_de_errores": errores,
    }


def evaluar(casos, directorio_corrida, incluir_apartadas=False):
    """Evalúa los casos anotados contra lo que guardó la corrida en directorio_corrida/conversaciones/.

    Las apartadas (apartada: true) quedan afuera salvo que se pidan. Un caso sin archivo de
    resultado (no se corrió o falló) no entra en las métricas: queda en sin_corrida para que no
    pase por un acierto.
    """
    directorio = Path(directorio_corrida) / "conversaciones"
    resultados, sin_corrida, apartadas = {}, [], []
    for caso in casos:
        if caso.get("apartada") and not incluir_apartadas:
            apartadas.append(caso["conversacion_id"])
            continue
        archivo = directorio / f"{caso['conversacion_id']}.json"
        if not archivo.exists():
            sin_corrida.append(caso["conversacion_id"])
            continue
        obtenido = json.loads(archivo.read_text(encoding="utf-8"))
        resultados[caso["conversacion_id"]] = comparar_conversacion(caso, obtenido)
    resumen = metricas(resultados)
    resumen["conversaciones_evaluadas"] = sorted(resultados)
    resumen["sin_corrida"] = sin_corrida
    resumen["apartadas_sin_evaluar"] = apartadas
    return resumen


def comparar_contactos(esperados, obtenidos):
    """Compara los contactos anotados a mano con los que calculó el código.

    esperados: [{"fecha", "cliente_id", "skus"}]. Un par cliente × fecha con skus [] significa
    «ese día no había que contactarlo». obtenidos: la lista de salida/contactos.json.
    Devuelve los pares donde no coinciden; lista vacía = todo bien.
    """
    por_par = {(c["fecha"], c["cliente_id"]): sorted(c["skus"]) for c in obtenidos}
    diferencias = []
    for esperado in esperados:
        par = (esperado["fecha"], esperado["cliente_id"])
        real = por_par.get(par, [])
        if sorted(esperado["skus"]) != real:
            diferencias.append(
                {
                    "fecha": par[0],
                    "cliente_id": par[1],
                    "esperado": sorted(esperado["skus"]),
                    "obtenido": real,
                }
            )
    return diferencias


def leer_memoria(cliente_id, ruta=None):
    """Lee de estado.db lo que quedó guardado de un cliente: preferencias, baja y avisos de stock."""
    from src.avisos_stock import avisos_de_stock_de
    from src.bajas import ESTADO_DB_PATH, fecha_de_baja
    from src.preferencias import leer_preferencias

    ruta = ruta or ESTADO_DB_PATH
    prefs = leer_preferencias(cliente_id, ruta)
    return {
        "sin_fragancia": prefs["sin_fragancia"],
        "marcas_rechazadas": prefs["marcas_rechazadas"],
        "baja": fecha_de_baja(cliente_id, ruta) is not None,
        "avisos_de_stock": [sku for sku, _ in avisos_de_stock_de(cliente_id, ruta)],
    }


def comparar_memoria(esperado, obtenido):
    """Compara lo anotado a mano de un cliente con lo que quedó en memoria.

    Las marcas se comparan sin distinguir mayúsculas y sin importar el orden, igual que
    los avisos de stock. Devuelve los campos que no coinciden; {} = todo bien.
    """

    def normalizado(d):
        return {
            "sin_fragancia": bool(d.get("sin_fragancia", False)),
            "marcas_rechazadas": sorted(
                m.strip().lower() for m in d.get("marcas_rechazadas", [])
            ),
            "baja": bool(d.get("baja", False)),
            "avisos_de_stock": sorted(d.get("avisos_de_stock", [])),
        }

    e, o = normalizado(esperado), normalizado(obtenido)
    return {
        campo: {"esperado": e[campo], "obtenido": o[campo]}
        for campo in e
        if e[campo] != o[campo]
    }


def evaluar_memoria(esperados, ruta=None, leer=leer_memoria):
    """Compara la memoria final de cada cliente anotado. Devuelve {cliente_id: diferencias} solo con los que fallan."""
    fallas = {}
    for esperado in esperados:
        diferencias = comparar_memoria(esperado, leer(esperado["cliente_id"], ruta))
        if diferencias:
            fallas[esperado["cliente_id"]] = diferencias
    return fallas
