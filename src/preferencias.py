"""Preferencias del cliente (sin_fragancia, marca_rechazada). Se guardan en estado/estado.db."""

import sqlite3
from contextlib import closing

from src.bajas import ESTADO_DB_PATH

TIPOS_VALIDOS = ("sin_fragancia", "marca_rechazada")


def _conectar(ruta):
    """Abre estado.db; crea la carpeta y la tabla si todavía no existen."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.execute(
        "CREATE TABLE IF NOT EXISTS preferencias "
        "(cliente_id TEXT, tipo TEXT, valor TEXT)"
    )
    return con


def guardar_preferencia(cliente_id, tipo, valor, ruta=ESTADO_DB_PATH):
    """Guarda una preferencia del cliente. Si ya existe la misma, no la repite."""
    if tipo not in TIPOS_VALIDOS:
        raise ValueError(
            f"No se guardó la preferencia: el tipo '{tipo}' no es válido. "
            f"Los tipos válidos son: {', '.join(TIPOS_VALIDOS)}."
        )
    if tipo == "marca_rechazada" and not (valor and valor.strip()):
        raise ValueError(
            "No se guardó la preferencia: para 'marca_rechazada' el valor tiene que ser el nombre de la marca."
        )
    if tipo == "sin_fragancia":
        valor = "si"
    with closing(_conectar(ruta)) as con:
        existe = con.execute(
            "SELECT 1 FROM preferencias "
            "WHERE cliente_id = ? AND tipo = ? AND valor = ? COLLATE NOCASE",
            (cliente_id, tipo, valor),
        ).fetchone()
        if existe is None:
            con.execute(
                "INSERT INTO preferencias (cliente_id, tipo, valor) VALUES (?, ?, ?)",
                (cliente_id, tipo, valor),
            )
            con.commit()


def leer_preferencias(cliente_id, ruta=ESTADO_DB_PATH):
    """Devuelve las preferencias del cliente ya armadas; siempre trae las dos claves."""
    with closing(_conectar(ruta)) as con:
        filas = con.execute(
            "SELECT tipo, valor FROM preferencias WHERE cliente_id = ? ORDER BY rowid",
            (cliente_id,),
        ).fetchall()
    return {
        "sin_fragancia": any(tipo == "sin_fragancia" for tipo, _ in filas),
        "marcas_rechazadas": [
            valor for tipo, valor in filas if tipo == "marca_rechazada"
        ],
    }
