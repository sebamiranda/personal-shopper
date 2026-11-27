"""Clientes que se dan de alta en el chat en vivo. Viven en estado/estado.db, no en ceibo.db:
ceibo.db es el dataset de la guía y de ahí salen los contactos de los 12 días."""

import re
import sqlite3
from contextlib import closing

from src.bajas import ESTADO_DB_PATH
from src.db import DB_PATH

PREFIJO = "DEMO-"
TABLAS_DE_MEMORIA = ("preferencias", "bajas", "avisos_de_stock")
NOMBRE_VALIDO = re.compile(r"[\w .'\-]{1,40}")


def _conectar(ruta):
    """Abre estado.db; crea la carpeta y la tabla si todavía no existen."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.execute(
        "CREATE TABLE IF NOT EXISTS clientes_nuevos "
        "(cliente_id TEXT PRIMARY KEY, nombre TEXT NOT NULL, acepta_contacto TEXT NOT NULL, "
        "fecha_alta TEXT NOT NULL, cupon_usado INTEGER NOT NULL DEFAULT 0)"
    )
    return con


def normalizar_id(texto):
    """«  c9001 » pasa a «C9001»."""
    return (texto or "").strip().upper()


def validar_nombre(nombre):
    """Devuelve el nombre limpio o falla si falta o tiene caracteres raros.

    El nombre llega al prompt del modelo, así que se acepta solo texto simple y corto.
    """
    limpio = " ".join((nombre or "").split())
    if not limpio:
        raise ValueError("El nombre es obligatorio.")
    if not NOMBRE_VALIDO.fullmatch(limpio):
        raise ValueError("El nombre puede tener solo letras, hasta 40 caracteres.")
    return limpio


def dar_de_alta(nombre, acepta_contacto, fecha, ruta=ESTADO_DB_PATH):
    """Registra un cliente nuevo y devuelve su cliente_id (DEMO-0001, DEMO-0002, ...)."""
    nombre = validar_nombre(nombre)
    with closing(_conectar(ruta)) as con:
        ultimo = con.execute(
            "SELECT MAX(CAST(SUBSTR(cliente_id, ?) AS INTEGER)) FROM clientes_nuevos",
            (len(PREFIJO) + 1,),
        ).fetchone()[0]
        cliente_id = f"{PREFIJO}{(ultimo or 0) + 1:04d}"
        con.execute(
            "INSERT INTO clientes_nuevos (cliente_id, nombre, acepta_contacto, fecha_alta) "
            "VALUES (?, ?, ?, ?)",
            (cliente_id, nombre, "si" if acepta_contacto else "no", fecha),
        )
        con.commit()
    return cliente_id


def es_cliente_nuevo(cliente_id, ruta=ESTADO_DB_PATH):
    with closing(_conectar(ruta)) as con:
        fila = con.execute(
            "SELECT 1 FROM clientes_nuevos WHERE cliente_id = ?", (cliente_id,)
        ).fetchone()
    return fila is not None


def cupon_disponible(cliente_id, ruta=ESTADO_DB_PATH):
    """True si es un cliente nuevo que todavía no usó el descuento de primera compra."""
    with closing(_conectar(ruta)) as con:
        fila = con.execute(
            "SELECT cupon_usado FROM clientes_nuevos WHERE cliente_id = ?",
            (cliente_id,),
        ).fetchone()
    return fila is not None and fila[0] == 0


def usar_cupon(cliente_id, ruta=ESTADO_DB_PATH):
    """Marca gastado el descuento de primera compra (cuando el cliente finaliza la compra)."""
    with closing(_conectar(ruta)) as con:
        con.execute(
            "UPDATE clientes_nuevos SET cupon_usado = 1 WHERE cliente_id = ?",
            (cliente_id,),
        )
        con.commit()


def buscar_existente(cliente_id, ruta=DB_PATH):
    """Devuelve {cliente_id, nombre, segmento} si el cliente está en ceibo.db; None si no."""
    with closing(sqlite3.connect(ruta)) as con:
        fila = con.execute(
            "SELECT cliente_id, nombre, segmento FROM clientes WHERE cliente_id = ?",
            (normalizar_id(cliente_id),),
        ).fetchone()
    if fila is None:
        return None
    return {"cliente_id": fila[0], "nombre": fila[1], "segmento": fila[2]}


def reiniciar_demo(ruta=ESTADO_DB_PATH):
    """Borra los clientes de la demo y su memoria (preferencias, bajas, avisos). No toca a los demás."""
    with closing(_conectar(ruta)) as con:
        borrados = con.execute("DELETE FROM clientes_nuevos").rowcount
        for tabla in TABLAS_DE_MEMORIA:
            try:
                con.execute(
                    f"DELETE FROM {tabla} WHERE cliente_id LIKE ?", (PREFIJO + "%",)
                )
            except (
                sqlite3.OperationalError
            ):  # la tabla se crea la primera vez que se usa
                pass
        con.commit()
    return {"clientes_borrados": borrados}
