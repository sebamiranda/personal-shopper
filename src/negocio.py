"""Panel de negocio: costos, contactos, compras, bajas y derivaciones, para quien dirige la farmacia.

Sale de las conversaciones guardadas (las de la demo y las del chat en vivo), de los contactos que
calculó el código y de la base de clientes. Solo lee.
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter

from src.charlas import _guardadas, _nombre_de, resumen_de_venta
from src.db import DB_PATH

RUTA_CONTACTOS = Path(__file__).resolve().parent.parent / "salida" / "contactos.json"
ORIGENES = ("reposicion", "complemento", "sustituto", "otro")

router = APIRouter()


def _contactos(ruta):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _base_de_clientes(ruta_db):
    """Cuántos clientes hay y cuántos aceptan recibir mensajes; None si no se puede leer la base."""
    try:
        with closing(sqlite3.connect(ruta_db or DB_PATH)) as con:
            total, aceptan = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(LOWER(acepta_contacto) = 'si'), 0) FROM clientes"
            ).fetchone()
    except sqlite3.Error:
        return None
    return {
        "total": total,
        "aceptan_contacto": aceptan,
        "pct": round(100 * aceptan / total, 1) if total else 0,
    }


def _acciones(charlas, nombre):
    """Las acciones de ese tipo de todas las charlas: [(charla, accion), ...]."""
    return [
        (c, a)
        for c in charlas
        for t in c["turnos"]
        for a in t["acciones"]
        if a["accion"] == nombre
    ]


def negocio_de(
    mes="todos", dia=None, directorio=None, ruta_contactos=None, ruta_db=None
):
    """Los números del negocio de un mes (AAAA-MM) o de todo el período, o de un solo día de ese período.

    Con un día, todo el panel (compras, descuentos, contactos, bajas, derivaciones y costos) pasa a ser de
    ese día; solo los gráficos siguen mostrando todos los días para tener contexto.
    """
    todas = _guardadas(directorio)
    todos_contactos = _contactos(ruta_contactos or RUTA_CONTACTOS)
    meses = sorted(
        {c["fecha"][:7] for c in todas} | {c["fecha"][:7] for c in todos_contactos}
    )
    if mes != "todos" and mes not in meses:
        mes = "todos"
    en_mes = lambda fecha: mes == "todos" or fecha[:7] == mes
    charlas_mes = [c for c in todas if en_mes(c["fecha"])]
    contactos_mes = [c for c in todos_contactos if en_mes(c["fecha"])]
    dias = sorted(
        {c["fecha"] for c in charlas_mes} | {c["fecha"] for c in contactos_mes}
    )
    if dia not in dias:
        dia = None  # sin día: se ve todo el período
    charlas = [c for c in charlas_mes if dia is None or c["fecha"] == dia]
    contactos = [c for c in contactos_mes if dia is None or c["fecha"] == dia]

    # cada charla se analiza una sola vez: su carrito final, de dónde vino cada producto y si terminó en compra
    analisis = {}
    for c in charlas_mes:
        carrito, origen = resumen_de_venta(c)
        vendida = bool(c["compra"]) if "compra" in c else bool(carrito["lineas"])
        analisis[c["conversacion_id"]] = (carrito, origen, vendida)

    # los gráficos muestran todos los días del período, aunque se esté mirando un solo día
    actividad = {}  # fecha -> contactos, compras y costo de ese día
    dia_vacio = lambda f: actividad.setdefault(
        f, {"fecha": f, "contactos": 0, "compras": 0, "costo_usd": 0.0}
    )
    for c in contactos_mes:
        dia_vacio(c["fecha"])["contactos"] += 1
    for c in charlas_mes:
        dia_vacio(c["fecha"])["costo_usd"] += (c.get("uso") or {}).get("costo_usd", 0)
        if analisis[c["conversacion_id"]][2]:
            dia_vacio(c["fecha"])["compras"] += 1

    con_venta, vendidas, por_origen, productos = (
        [],
        set(),
        dict.fromkeys(ORIGENES, 0.0),
        {},
    )
    for c in charlas:
        carrito, origen, vendida = analisis[c["conversacion_id"]]
        if not vendida:
            continue
        vendidas.add(c["conversacion_id"])
        con_venta.append(carrito)
        for linea in carrito["lineas"]:
            tipo = origen.get(linea["sku"], "otro")
            por_origen[tipo] += linea["total"]
            p = productos.setdefault(
                linea["descripcion"],
                {"descripcion": linea["descripcion"], "unidades": 0, "monto": 0.0},
            )
            p["unidades"] += linea["cantidad"]
            p["monto"] += linea["total"]

    monto = sum(v["total"] for v in con_venta)
    descuento = sum(v["descuento"] for v in con_venta)
    derivaciones = _acciones(charlas, "derivar_a_farmaceutico")
    por_motivo = {}
    for _, a in derivaciones:
        por_motivo[a["motivo"]] = por_motivo.get(a["motivo"], 0) + 1
    bajas = {}  # un cliente, una baja
    for c, _ in _acciones(charlas, "registrar_baja_contacto"):
        bajas.setdefault(
            c["cliente_id"],
            {
                "cliente_id": c["cliente_id"],
                "nombre": _nombre_de(c),
                "fecha": c["fecha"],
            },
        )
    nuevos = {c["cliente_id"]: c["conversacion_id"] for c in charlas if c.get("nuevo")}
    costo = sum((c.get("uso") or {}).get("costo_usd", 0) for c in charlas)

    por_dia_contactos = {}
    for c in contactos_mes:
        por_dia_contactos[c["fecha"]] = por_dia_contactos.get(c["fecha"], 0) + 1
    return {
        "mes": mes,
        "meses": meses,
        "dia": dia,
        "dias": dias,
        "charlas": {
            "total": len(charlas),
            "con_venta": len(con_venta),
            "con_descuento": sum(1 for v in con_venta if v["descuento"] > 0),
            "derivadas": len({c["conversacion_id"] for c, _ in derivaciones}),
            "con_baja": len(
                {
                    c["conversacion_id"]
                    for c, _ in _acciones(charlas, "registrar_baja_contacto")
                }
            ),
        },
        "ventas": {
            "monto_total": round(monto, 2),
            "ticket_promedio": round(monto / len(con_venta), 2) if con_venta else 0,
            "unidades": sum(l["cantidad"] for v in con_venta for l in v["lineas"]),
            "por_origen": {k: round(v, 2) for k, v in por_origen.items()},
        },
        "descuentos": {
            "monto_total": round(descuento, 2),
            "pct_de_las_ventas": (
                round(100 * descuento / (monto + descuento), 1)
                if monto + descuento
                else 0
            ),
        },
        "derivaciones": {
            "total": len(derivaciones),
            "clientes": len({c["cliente_id"] for c, _ in derivaciones}),
            "por_motivo": por_motivo,
        },
        "bajas": {
            "total": len(bajas),
            "clientes": sorted(
                bajas.values(), key=lambda b: (b["fecha"], b["cliente_id"])
            ),
        },
        "clientes_nuevos": {
            "total": len(nuevos),
            "con_compra": sum(
                1 for conversacion in nuevos.values() if conversacion in vendidas
            ),
        },
        "base_de_clientes": _base_de_clientes(ruta_db),
        "avisos_de_stock": len(_acciones(charlas, "avisar_cuando_haya_stock")),
        "top_productos": sorted(
            ({**p, "monto": round(p["monto"], 2)} for p in productos.values()),
            key=lambda p: (-p["unidades"], p["descripcion"]),
        )[:5],
        "contactos": {
            "total": len(contactos),
            "clientes": len({c["cliente_id"] for c in contactos}),
            "productos_avisados": sum(len(c["skus"]) for c in contactos),
            "total_periodo": len(contactos_mes),
            "promedio_por_dia": (
                round(len(contactos_mes) / len(por_dia_contactos), 1)
                if por_dia_contactos
                else 0
            ),
            "por_dia": [
                {"fecha": f, "contactos": n}
                for f, n in sorted(por_dia_contactos.items())
            ],
        },
        "por_dia": [
            {**a, "costo_usd": round(a["costo_usd"], 6)}
            for _, a in sorted(actividad.items())
        ],
        "costo_del_asistente": {
            "total_usd": round(costo, 6),
            "por_charla_usd": round(costo / len(charlas), 6) if charlas else 0,
            "por_venta_usd": round(costo / len(con_venta), 6) if con_venta else 0,
        },
    }


@router.get("/api/admin/negocio")
def negocio(mes: str = "todos", dia: str | None = None):
    return negocio_de(mes, dia)
