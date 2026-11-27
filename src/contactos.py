"""Ciclo de recompra y ventana de contacto. Código puro, sin modelo ni base de datos."""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from src.db import (
    compras_de,
    contactos_en_periodo,
    skus_de,
    acepta_contacto,
    es_bajo_receta,
    todos_los_clientes,
)

from src.bajas import fecha_de_baja

import yaml

RAIZ = Path(__file__).resolve().parent.parent
PARAMETROS_PATH = RAIZ / "reglas" / "parametros.yaml"


@dataclass(frozen=True)
class Ciclo:
    ciclo: float
    proxima_compra: date
    ventana_inicio: date
    ventana_fin: date


def cargar_parametros(ruta=PARAMETROS_PATH):
    """Lee parametros.yaml: es la única fuente de los números de las reglas."""
    with open(ruta, encoding="utf-8") as f:
        return yaml.safe_load(f)


def redondear_mitad_abajo(numero):
    """Redondea al entero más cercano; si cae justo en la mitad, baja (12,5 -> 12)."""
    return math.ceil(numero - 0.5)


def calcular_ciclo(compras, params):
    """Calcula el ciclo de UN cliente y UN sku.

    compras: lista de (fecha, unidades). Devuelve un Ciclo, o None si no hay
    suficientes compras para calcularlo.
    """
    # Las lineas del mismo dia se suman: son una sola compra
    por_dia = {}
    for fecha, unidades in compras:
        por_dia[fecha] = por_dia.get(fecha, 0) + unidades
    historial = sorted(por_dia.items())

    if len(historial) < params["ciclo_de_recompra"]["compras_minimas"]:
        return None

    # Dias que duro cada unidad, en cada par de compras consecutivas
    dias_por_unidad = [
        (siguiente[0] - actual[0]).days / actual[1]
        for actual, siguiente in zip(historial, historial[1:])
    ]
    ciclo = median(dias_por_unidad)

    ultima_fecha, ultimas_unidades = historial[-1]
    dias_hasta_proxima = redondear_mitad_abajo(ciclo * ultimas_unidades)
    proxima = ultima_fecha + timedelta(days=dias_hasta_proxima)

    ventana = params["ventana_de_contacto"]
    return Ciclo(
        ciclo=ciclo,
        proxima_compra=proxima,
        ventana_inicio=proxima - timedelta(days=ventana["dias_antes"]),
        ventana_fin=proxima + timedelta(days=ventana["dias_despues"]),
    )


def skus_en_ventana(cliente_id, dia, params):
    skus_ventana = []

    for sku in skus_de(cliente_id):
        ciclo_sku = calcular_ciclo(compras_de(cliente_id, sku), params)

        #  devuelve si el ciclo es valido
        if ciclo_sku is None:
            continue

        #  Evalua si el dia cae dentro del rango de la ventana
        if ciclo_sku.ventana_inicio <= dia <= ciclo_sku.ventana_fin:
            skus_ventana.append(sku)

    return skus_ventana


def contacto_de(cliente_id, dia, params, avisos_previos=()):
    """Devuelve los SKUs a avisarle a un cliente en un dia; lista vacia si no corresponde contactarlo."""

    if not acepta_contacto(cliente_id):
        return []

    # Baja pedida por el cliente: se corta recién desde el día siguiente al pedido
    fecha_baja = fecha_de_baja(cliente_id)
    if fecha_baja is not None and dia > fecha_baja:
        return []

    en_ventana = skus_en_ventana(cliente_id, dia, params)
    if not en_ventana:
        return []

    if not dentro_del_limite(cliente_id, dia, params, avisos_previos):
        return []

    return [sku for sku in en_ventana if not es_bajo_receta(sku)]


def contactos_del_dia(dia, params, avisos_previos=()):
    """Devuelve una lista de diccionarios [{"fecha": dia, "cliente_id": cliente_id, "skus": skus}, ...] de los clientes a contactar en un dia."""
    contactos = []
    for cliente_id in todos_los_clientes():
        skus = contacto_de(cliente_id, dia, params, avisos_previos)
        skus_final = quitar_ya_avisados(cliente_id, skus, avisos_previos)
        if skus_final:
            contacto = {"fecha": dia, "cliente_id": cliente_id, "skus": skus_final}
            contactos.append(contacto)
    return contactos


def dentro_del_limite(cliente_id, dia, params, avisos_previos=()):
    """Devuelve True si el cliente no ha sido contactado más de lo permitido en el periodo de contacto."""
    desde = dia - timedelta(days=params["limite_de_contactos"]["periodo_dias"])
    hasta = dia - timedelta(days=1)
    contactos = contactos_en_periodo(cliente_id, desde, hasta)
    contactos_propios = contactos_propios_en_periodo(
        cliente_id, desde, hasta, avisos_previos
    )
    return contactos + contactos_propios < params["limite_de_contactos"]["maximo"]


def quitar_ya_avisados(cliente_id, skus, avisos_previos):
    """Devuelve los skus que todavía no se le avisaron a este cliente."""
    ya_avisados = set()
    for aviso in avisos_previos:
        if aviso["cliente_id"] == cliente_id:
            ya_avisados.update(aviso["skus"])
    return [sku for sku in skus if sku not in ya_avisados]


def contactos_propios_en_periodo(cliente_id, desde, hasta, avisos_previos):
    """Devuelve la cantidad de contactos propios que tuvo un cliente en un periodo, según avisos_previos."""
    return sum(
        1
        for aviso in avisos_previos
        if aviso["cliente_id"] == cliente_id and desde <= aviso["fecha"] <= hasta
    )


def correr_dias(desde, hasta, params):
    """Devuelve una lista de contactos de todos los clientes en un rango de dias."""
    avisos_previos = []

    for dia in (desde + timedelta(days=i) for i in range((hasta - desde).days + 1)):
        avisos_previos.extend(contactos_del_dia(dia, params, avisos_previos))
    return avisos_previos
