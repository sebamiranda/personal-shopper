"""Pedidos de aviso cuando vuelva el stock. Se guardan en estado/estado.db."""

import sqlite3
from contextlib import closing
from datetime import date

from src.bajas import ESTADO_DB_PATH


def _conectar(ruta):
    """Abre estado.db; crea la carpeta y la tabla si todavía no existen."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.execute(
        "CREATE TABLE IF NOT EXISTS avisos_de_stock "
        "(cliente_id TEXT, sku TEXT, fecha TEXT)"
    )
    return con


def guardar_aviso_de_stock(cliente_id, sku, fecha, ruta=ESTADO_DB_PATH):
    """Registra que el cliente quiere que le avisen cuando vuelva el stock del sku.
    Si ya lo había pedido, no repite el pedido y se conserva la fecha original."""
    with closing(_conectar(ruta)) as con:
        existe = con.execute(
            "SELECT 1 FROM avisos_de_stock WHERE cliente_id = ? AND sku = ?",
            (cliente_id, sku),
        ).fetchone()
        if existe is None:
            con.execute(
                "INSERT INTO avisos_de_stock (cliente_id, sku, fecha) VALUES (?, ?, ?)",
                (cliente_id, sku, fecha.isoformat()),
            )
            con.commit()


def avisos_de_stock_de(cliente_id, ruta=ESTADO_DB_PATH):
    """Devuelve los pedidos del cliente como [(sku, fecha), ...], en el orden en que se pidieron."""
    with closing(_conectar(ruta)) as con:
        filas = con.execute(
            "SELECT sku, fecha FROM avisos_de_stock WHERE cliente_id = ? ORDER BY rowid",
            (cliente_id,),
        ).fetchall()
    return [(sku, date.fromisoformat(fecha)) for sku, fecha in filas]
