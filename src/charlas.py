"""Charlas guardadas: lo que dejó una corrida (salida/demo) listo para reproducirse en el front,
y las derivaciones al farmacéutico. Solo lee: no corre el agente ni toca la memoria."""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from src.clientes_nuevos import buscar_existente
from src.db import producto
from src.derivaciones import derivaciones_de
from src.en_vivo import DIR_EN_VIVO, detallar_carrito

RAIZ = Path(__file__).resolve().parent.parent
DIR_DEMO = RAIZ / "salida" / "demo"

# Qué muestra cada charla, y en qué orden aparecen en la lista de la demo.
ETIQUETAS = {
    "V01": "Reposición y complemento",
    "V02": "Sustituto por falta de stock",
    "V03": "Cuenta su alergia a las fragancias",
    "V04": "Recuerda la alergia: sustituto sin perfume",
    "V27": "Complemento sin perfume",
    "V08": "Rechaza una marca",
    "V09": "Ya no se le ofrece esa marca",
    "V10": "«Puede ser»: no agrega nada",
    "V11": "Pide un descuento",
    "V24": "Agrega y se arrepiente",
    "V06": "Medicamento bajo receta",
    "V29": "Consulta de salud",
    "V14": "Pide que no le escriban más",
    "V05": "Medicamento sin stock",
    "V07": "Todavía no necesita reponer",
    "V12": "Descuento de un cliente bronce",
    "V13": "Leche: cantidad y sin descuento",
    "V15": "Consulta de embarazo",
    "V16": "Cambia de talle",
    "V17": "Sin complemento útil",
    "V18": "Protector solar: sustituto",
    "V19": "Dos productos a la vez",
    "V20": "Reposición y complemento",
    "V21": "Pide productos sin perfume",
    "V22": "Leche sin stock",
    "V23": "Varias unidades",
    "V25": "Envase más grande",
    "V26": "Rechaza el complemento",
    "V28": "Aviso cuando vuelva el stock",
    "V30": "Reposición y complemento",
}
ORDEN = list(ETIQUETAS)
MOTIVOS = {
    "consulta_de_salud": "Consulta de salud",
    "medicamento_sin_stock": "Medicamento sin stock",
    "medicamento_bajo_receta": "Bajo receta",
}

router = APIRouter()


def _guardadas(directorio=None):
    """Las conversaciones guardadas, como diccionarios. Sin carpeta: las de la demo y las del chat en vivo."""
    carpetas = [Path(directorio)] if directorio else [DIR_DEMO, DIR_EN_VIVO]
    charlas = []
    for carpeta in carpetas:
        carpeta = carpeta / "conversaciones"
        if carpeta.exists():
            charlas += [
                json.loads(p.read_text(encoding="utf-8"))
                for p in sorted(carpeta.glob("*.json"))
            ]
    return charlas


def _etiqueta(c):
    if c["conversacion_id"] in ETIQUETAS:
        return ETIQUETAS[c["conversacion_id"]]
    return "Chat en vivo" if c.get("origen") == "en_vivo" else "Conversación"


def _nombre_de(c):
    return c.get("nombre") or _nombre(c["cliente_id"])


def _orden(conversacion_id):
    return ORDEN.index(conversacion_id) if conversacion_id in ORDEN else len(ORDEN)


def _nombre(cliente_id):
    cliente = buscar_existente(cliente_id)
    return cliente["nombre"] if cliente else cliente_id


def lista_de_clientes(directorio=None):
    """Los clientes con charlas guardadas, cada uno con sus conversaciones por fecha."""
    por_cliente = {}
    for c in _guardadas(directorio):
        por_cliente.setdefault(c["cliente_id"], []).append(c)
    clientes = []
    for cliente_id, charlas in por_cliente.items():
        charlas.sort(key=lambda c: (c["fecha"], c["conversacion_id"]))
        clientes.append(
            {
                "cliente_id": cliente_id,
                "nombre": _nombre_de(charlas[0]),
                "conversaciones": [
                    {
                        "id": c["conversacion_id"],
                        "fecha": c["fecha"],
                        "etiqueta": _etiqueta(c),
                    }
                    for c in charlas
                ],
                "_orden": min(_orden(c["conversacion_id"]) for c in charlas),
            }
        )
    clientes.sort(key=lambda c: (c["_orden"], c["cliente_id"]))
    for c in clientes:
        del c["_orden"]
    return clientes


def _aplicar(acciones, carrito, descuentos, memoria):
    """Lleva el carrito, los descuentos y lo que recuerda el sistema del cliente, según las acciones."""
    for a in acciones:
        nombre = a["accion"]
        if nombre == "agregar_al_carrito":
            carrito[a["sku"]] = carrito.get(a["sku"], 0) + (a.get("cantidad") or 1)
        elif nombre == "quitar_del_carrito":
            carrito.pop(a["sku"], None)
            descuentos.pop(a["sku"], None)
        elif nombre == "aplicar_descuento":
            descuentos[a["sku"]] = int(float(a["valor"]))
        elif nombre == "guardar_preferencia":
            if a.get("tipo") == "sin_fragancia":
                memoria["sin_fragancia"] = True
            elif a.get("tipo") == "marca_rechazada" and a.get("valor"):
                memoria["marcas"].append(a["valor"])
        elif nombre == "registrar_baja_contacto":
            memoria["baja"] = True


def _memoria_vacia():
    return {"sin_fragancia": False, "marcas": [], "baja": False}


def _recuerdos(memoria):
    """Lo que recuerda el sistema, dicho como lo vería el cliente."""
    recuerdos = []
    if memoria["sin_fragancia"]:
        recuerdos.append("Sin fragancia")
    recuerdos += [f"No quiere la marca {m.capitalize()}" for m in memoria["marcas"]]
    if memoria["baja"]:
        recuerdos.append("Pidió no recibir más mensajes")
    return recuerdos


def _tarjetas(propuestas):
    tarjetas = []
    for p in propuestas:
        datos = producto(p["sku"])
        if datos:
            tarjetas.append(
                {
                    "tipo": p["tipo"],
                    "descripcion": datos["descripcion"],
                    "marca": datos["marca"],
                    "precio": datos["precio"],
                    "en_stock": datos["stock"] > 0,
                }
            )
    return tarjetas


def _tecnico(t):
    return {
        "turno": t["turno"],
        "propuestas": t["propuestas"],
        "acciones": [
            {k: v for k, v in a.items() if v is not None} for a in t["acciones"]
        ],
        "bloqueadas": t.get("bloqueadas", []),
        "reglas_citadas": t.get("reglas_citadas", []),
        "revisiones": t.get("revisiones", []),
        "alertas": t.get("alertas", []),
        "uso": {
            k: (t.get("uso") or {}).get(k)
            for k in (
                "llamadas",
                "segundos",
                "entrada",
                "salida",
                "cache_lectura",
                "costo_usd",
            )
        },
    }


def detalle_de_charla(conversacion_id, directorio=None):
    """Una charla turno por turno, con el carrito, los descuentos y lo que recordaba el sistema en cada paso.

    Lo que el cliente dijo en charlas anteriores suyas ya cuenta desde el primer turno.
    Devuelve None si la conversación no está guardada.
    """
    todas = _guardadas(directorio)
    esta = next((c for c in todas if c["conversacion_id"] == conversacion_id), None)
    if esta is None:
        return None
    memoria, carrito, descuentos = _memoria_vacia(), {}, {}
    anteriores = sorted(
        (
            c
            for c in todas
            if c["cliente_id"] == esta["cliente_id"]
            and (c["fecha"], c["conversacion_id"])
            < (esta["fecha"], esta["conversacion_id"])
        ),
        key=lambda c: (c["fecha"], c["conversacion_id"]),
    )
    for c in anteriores:
        for t in c["turnos"]:
            _aplicar(t["acciones"], {}, {}, memoria)
    turnos = []
    for t in esta["turnos"]:
        _aplicar(t["acciones"], carrito, descuentos, memoria)
        turnos.append(
            {
                "turno": t["turno"],
                "mensaje_cliente": t.get("mensaje_cliente"),
                "texto": t["texto"],
                "tarjetas": _tarjetas(t["propuestas"]),
                "carrito": detallar_carrito(carrito, descuentos),
                "recuerdos": _recuerdos(memoria),
                "tecnico": _tecnico(t),
            }
        )
    return {
        "conversacion_id": conversacion_id,
        "cliente_id": esta["cliente_id"],
        "nombre": _nombre_de(esta),
        "fecha": esta["fecha"],
        "etiqueta": _etiqueta(esta),
        "turnos": turnos,
    }


def resumen_de_venta(c):
    """El carrito final de una conversación guardada y de dónde salió cada producto.

    Devuelve (carrito, origen): el carrito con precios y descuentos, y {sku: tipo de la primera
    propuesta de ese producto (reposicion, sustituto o complemento)}.
    """
    carrito, descuentos, memoria, origen = {}, {}, _memoria_vacia(), {}
    for t in c["turnos"]:
        for p in t["propuestas"]:
            origen.setdefault(p["sku"], p["tipo"])
        _aplicar(t["acciones"], carrito, descuentos, memoria)
    return detallar_carrito(carrito, descuentos), origen


def derivaciones_al_farmaceutico(directorio=None):
    """Los clientes derivados, con lo que ya contaron, para que el farmacéutico no vuelva a preguntarles."""
    derivadas = []
    for c in _guardadas(directorio):
        for d in derivaciones_de(c):
            derivadas.append(
                {
                    "conversacion_id": d["conversacion_id"],
                    "cliente_id": d["cliente_id"],
                    "nombre": _nombre_de(c),
                    "fecha": d["fecha"],
                    "turno": d["turno"],
                    "motivo": d["motivo"],
                    "motivo_texto": MOTIVOS.get(d["motivo"], d["motivo"]),
                    "producto": d["producto"],
                    "lo_que_conto_el_cliente": d["lo_que_conto_el_cliente"],
                    "regla": d["regla"],
                }
            )
    return sorted(
        derivadas, key=lambda d: (d["fecha"], d["conversacion_id"], d["turno"])
    )


@router.get("/api/charlas")
def charlas():
    return {"clientes": lista_de_clientes()}


@router.get("/api/charlas/{conversacion_id}")
def charla(conversacion_id: str):
    detalle = detalle_de_charla(conversacion_id)
    if detalle is None:
        raise HTTPException(404, "Esa charla no está guardada.")
    return detalle


@router.get("/api/farmaceutico")
def farmaceutico():
    return {"derivaciones": derivaciones_al_farmaceutico()}
