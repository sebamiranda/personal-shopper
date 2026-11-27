"""Métricas para el panel de administración: costo, tiempo, caché, controles y calidad de una
corrida guardada (salida/demo), más el gasto del chat en vivo. Solo lee."""

import json
from pathlib import Path

from fastapi import APIRouter

from src.charlas import DIR_DEMO, ETIQUETAS, _guardadas
from src.en_vivo import ESTADISTICAS
from src.medidor import sumar_resumenes

RAIZ = Path(__file__).resolve().parent.parent
RUTA_CONTACTOS = RAIZ / "salida" / "contactos.json"
RUTA_CASOS = RAIZ / "evaluador" / "casos.json"

router = APIRouter()


def _contactos_por_dia(ruta):
    try:
        contactos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    por_dia = {}
    for c in contactos:
        por_dia[c["fecha"]] = por_dia.get(c["fecha"], 0) + 1
    return [{"fecha": f, "contactos": n} for f, n in sorted(por_dia.items())]


def _calidad(directorio, casos):
    """Acierto de acción y de recomendación contra las anotaciones a mano (sin las apartadas)."""
    try:
        from evaluador.comparar import evaluar

        if casos is None:
            casos = json.loads(RUTA_CASOS.read_text(encoding="utf-8"))
        r = evaluar(casos, directorio)
    except (ImportError, OSError, ValueError):
        return None
    return {
        "acierto_de_accion": r["acierto_de_accion"],
        "acierto_de_recomendacion": r["acierto_de_recomendacion"],
        "conversaciones_evaluadas": len(r["conversaciones_evaluadas"]),
        "turnos_con_error": r["turnos_con_error"],
    }


def metricas_de(directorio=None, ruta_contactos=None, casos=None):
    directorio = Path(directorio or DIR_DEMO)
    charlas = _guardadas(directorio)
    uso = sumar_resumenes([c["uso"] for c in charlas])
    turnos = [t for c in charlas for t in c["turnos"]]
    acciones = [a["accion"] for t in turnos for a in t["acciones"]]
    cuenta = lambda nombre: acciones.count(nombre)
    entrada_total = uso["entrada"] + uso["cache_lectura"] + uso["cache_escritura"]
    return {
        "conversaciones": len(charlas),
        "turnos": len(turnos),
        "costo_usd": uso["costo_usd"],
        "costo_por_conversacion": (
            round(uso["costo_usd"] / len(charlas), 6) if charlas else 0
        ),
        "segundos_por_turno": (
            round(sum(c["segundos_reales"] for c in charlas) / len(turnos), 1)
            if turnos
            else 0
        ),
        "cache_lectura_pct": (
            round(100 * uso["cache_lectura"] / entrada_total, 1) if entrada_total else 0
        ),
        "tokens": {
            "entrada": uso["entrada"],
            "salida": uso["salida"],
            "cache_lectura": uso["cache_lectura"],
        },
        "por_agente": uso["por_agente"],
        "por_conversacion": sorted(
            (
                {
                    "id": c["conversacion_id"],
                    "etiqueta": ETIQUETAS.get(c["conversacion_id"], "Conversación"),
                    "turnos": len(c["turnos"]),
                    "costo_usd": c["uso"]["costo_usd"],
                    "segundos": c["segundos_reales"],
                }
                for c in charlas
            ),
            key=lambda c: -c["costo_usd"],
        ),
        "controles": {
            "bloqueadas_por_hooks": sum(len(t.get("bloqueadas", [])) for t in turnos),
            "turnos_marcados_por_el_revisor": sum(
                1 for t in turnos if t.get("revisiones")
            ),
            "alertas_de_cierre": sum(len(t.get("alertas", [])) for t in turnos),
        },
        "que_hizo": {
            "productos_agregados": cuenta("agregar_al_carrito"),
            "productos_quitados": cuenta("quitar_del_carrito"),
            "descuentos_aplicados": cuenta("aplicar_descuento"),
            "preferencias_guardadas": cuenta("guardar_preferencia"),
            "bajas_registradas": cuenta("registrar_baja_contacto"),
            "avisos_de_stock": cuenta("avisar_cuando_haya_stock"),
            "derivaciones": cuenta("derivar_a_farmaceutico"),
        },
        "contactos_por_dia": _contactos_por_dia(ruta_contactos or RUTA_CONTACTOS),
        "calidad": _calidad(directorio, casos),
        "en_vivo": dict(ESTADISTICAS),
    }


@router.get("/api/admin/metricas")
def metricas():
    return metricas_de()
