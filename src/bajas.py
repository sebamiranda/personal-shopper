"""Bajas de contacto. Se guardan en estado/estado.db, separado de ceibo.db."""

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ESTADO_DB_PATH = RAIZ / "estado" / "estado.db"


def _conectar(ruta):
    """Abre estado.db; crea la carpeta y la tabla si todavía no existen."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.execute(
        "CREATE TABLE IF NOT EXISTS bajas " "(cliente_id TEXT, fecha TEXT, motivo TEXT)"
    )
    return con


def guardar_baja(cliente_id, fecha, motivo=None, ruta=ESTADO_DB_PATH):
    """Registra que el cliente pidió no ser contactado más, con la fecha del pedido."""
    with closing(_conectar(ruta)) as con:
        con.execute(
            "INSERT INTO bajas (cliente_id, fecha, motivo) VALUES (?, ?, ?)",
            (cliente_id, fecha.isoformat(), motivo),
        )
        con.commit()


def fecha_de_baja(cliente_id, ruta=ESTADO_DB_PATH):
    """Devuelve la fecha de la baja del cliente, o None si nunca la pidió."""
    with closing(_conectar(ruta)) as con:
        fila = con.execute(
            "SELECT MIN(fecha) FROM bajas WHERE cliente_id = ?",
            (cliente_id,),
        ).fetchone()
    return date.fromisoformat(fila[0]) if fila[0] else None
