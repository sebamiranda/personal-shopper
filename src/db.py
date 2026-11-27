"""Carga los CSV a SQLite y permite ver el historial de un cliente.

Uso (desde la raíz del proyecto):
    python src/db.py cargar
    python src/db.py cliente C0001
    python src/db.py cliente C0001 --excel
"""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from datetime import date

import pandas as pd
import unicodedata

RAIZ = Path(__file__).resolve().parent.parent
DIR_DATOS = RAIZ / "datos"
DB_PATH = DIR_DATOS / "ceibo.db"
TABLAS = ["clientes", "tickets", "lineas", "catalogo", "stock", "contactos"]

VISTA_HISTORIAL = """
CREATE VIEW historial AS
SELECT t.cliente_id, t.fecha, t.ticket_id, t.canal,
       l.sku, c.descripcion, c.subcategoria,
       l.unidades, l.precio_unitario
FROM tickets t
JOIN lineas l   ON l.ticket_id = t.ticket_id
JOIN catalogo c ON c.sku = l.sku
"""


def cargar():
    """Recrea la base desde los CSV. Se puede correr las veces que haga falta."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        for tabla in TABLAS:
            # utf-8-sig: los CSV traen BOM y sin esto la primera columna sale mal nombrada
            df = pd.read_csv(DIR_DATOS / f"{tabla}.csv", encoding="utf-8-sig")
            df.to_sql(tabla, con, if_exists="replace", index=False)
            print(f"{tabla}: {len(df)} filas")
        con.execute("DROP VIEW IF EXISTS historial")
        con.execute(VISTA_HISTORIAL)
        crear_indices(con)
        con.commit()
    print(f"Base lista en {DB_PATH}")


def ver_cliente(cliente_id, excel=False):
    """Imprime el historial de un cliente ordenado por producto y fecha."""
    if not DB_PATH.exists():
        print("Falta la base. Corré primero: python src/db.py cargar")
        return
    with closing(sqlite3.connect(DB_PATH)) as con:
        df = pd.read_sql_query(
            "SELECT sku, fecha, unidades, descripcion, canal "
            "FROM historial WHERE cliente_id = ? ORDER BY sku, fecha",
            con,
            params=(cliente_id,),
        )
    if df.empty:
        print(f"No hay compras para {cliente_id}")
        return
    print(df.to_string(index=False))
    if excel:
        ruta = RAIZ / f"cliente_{cliente_id}.xlsx"
        df.to_excel(ruta, index=False)
        print(f"Exportado a {ruta}")


def compras_de(cliente_id, sku):
    """Devuelve las compras de un cliente y un sku como [(fecha, unidades), ...]."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        filas = con.execute(
            "SELECT fecha, unidades FROM historial "
            "WHERE cliente_id = ? AND sku = ? ORDER BY fecha",
            (cliente_id, sku),
        ).fetchall()
    return [(date.fromisoformat(fecha), unidades) for fecha, unidades in filas]


def skus_de(cliente_id):
    """Devuelve los SKUs distintos que compró un cliente, ordenados."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        filas = con.execute(
            "SELECT DISTINCT sku FROM historial " "WHERE cliente_id = ? ORDER BY sku",
            (cliente_id,),
        ).fetchall()
    return [sku for (sku,) in filas]


def acepta_contacto(cliente_id):
    """Devuelve True o False segun si el cliente puede o no ser contactado."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        fila = con.execute(
            "SELECT acepta_contacto FROM clientes WHERE cliente_id = ?",
            (cliente_id,),
        ).fetchone()

    # Si el cliente no existe, no se le puede contactar
    if fila is None:
        return False

    return fila[0].lower() == "si"


def es_bajo_receta(sku):
    """Devuelve True o False segun si el medicamento es bajo receta o no."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        fila = con.execute(
            "SELECT bajo_receta FROM catalogo WHERE sku = ?",
            (sku,),
        ).fetchone()

        # Si el sku no existe, se lo trata como bajo receta: queda fuera por precaución
    if fila is None:
        return True

    return fila[0].lower() == "si"


def todos_los_clientes():
    """Devuelve la lista de todos los clientes en la base."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        filas = con.execute(
            "SELECT cliente_id FROM clientes ORDER BY cliente_id"
        ).fetchall()
    return [cliente_id for (cliente_id,) in filas]


def contactos_en_periodo(cliente_id, desde, hasta):
    """Devuelve la cantidad de contactos de un cliente entre dos fechas (ambas incluidas)."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        fila = con.execute(
            "SELECT COUNT(*) FROM contactos "
            "WHERE cliente_id = ? AND fecha BETWEEN ? AND ?",
            (cliente_id, desde.isoformat(), hasta.isoformat()),
        ).fetchone()
    return fila[0]


def producto(sku):
    """Devuelve los datos del catálogo de un sku, con su stock, como diccionario; None si el sku no existe."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        con.row_factory = sqlite3.Row
        fila = con.execute(
            "SELECT c.*, COALESCE(s.unidades, 0) AS stock "
            "FROM catalogo c LEFT JOIN stock s ON s.sku = c.sku "
            "WHERE c.sku = ?",
            (sku,),
        ).fetchone()
    return dict(fila) if fila else None


def sustitutos_de(sku, params):
    """Devuelve los candidatos a sustituir un sku sin stock, con sus datos completos.

    Misma subcategoría, con stock, contenido dentro de la tolerancia (inclusive) y
    precio hasta un porcentaje más caro que el original. Ordenados por diferencia
    absoluta de precio y, a igual diferencia, el más barato primero. No filtra necesidad,
    talle ni FPS: eso lo decide el agente. Lista vacía si el sku no existe o si es un
    medicamento o una leche infantil (no se sustituyen).
    """
    original = producto(sku)
    if original is None:
        return []
    if (
        original["es_medicamento"].lower() == "si"
        or original["subcategoria"] == "leche_infantil"
    ):
        return []

    reglas = params["busqueda_de_sustitutos"]
    margen_contenido = original["contenido"] * reglas["tolerancia_contenido"]
    precio_tope = original["precio"] * (1 + reglas["precio_maximo_sobre"])

    with closing(sqlite3.connect(DB_PATH)) as con:
        con.row_factory = sqlite3.Row
        filas = con.execute(
            "SELECT c.*, s.unidades AS stock "
            "FROM catalogo c JOIN stock s ON s.sku = c.sku "
            "WHERE c.subcategoria = ? AND c.sku != ? AND s.unidades > 0 "
            "ORDER BY c.sku",
            (original["subcategoria"], sku),
        ).fetchall()

    candidatos = [
        dict(fila)
        for fila in filas
        if abs(fila["contenido"] - original["contenido"]) <= margen_contenido
        and fila["precio"] <= precio_tope + 1e-9
    ]
    candidatos.sort(
        key=lambda c: (round(abs(c["precio"] - original["precio"]), 2), c["precio"])
    )
    return candidatos


def candidatos_de_complemento(sku, params):
    """Devuelve hasta N productos que se suelen comprar junto con un sku, con sus datos.

    Solo productos de otra subcategoría que aparezcan en al menos `tickets_minimos`
    tickets junto con el sku. Confianza = tickets juntos / tickets del sku. Se toman
    los N de mayor confianza (a igual confianza, el más barato) y recién después se
    descartan los que no tienen stock, los medicamentos y las leches infantiles: puede
    devolver menos de N. No mira al cliente: eso lo hace complementos.py.
    """
    reglas = params["complementos"]

    with closing(sqlite3.connect(DB_PATH)) as con:
        con.row_factory = sqlite3.Row
        total = con.execute(
            "SELECT COUNT(DISTINCT ticket_id) FROM lineas WHERE sku = ?", (sku,)
        ).fetchone()[0]
        if total == 0:
            return []
        filas = con.execute(
            "SELECT c2.*, COALESCE(s.unidades, 0) AS stock, "
            "       COUNT(DISTINCT l1.ticket_id) AS tickets_juntos "
            "FROM lineas l1 "
            "JOIN catalogo c1 ON c1.sku = l1.sku "
            "JOIN lineas l2 ON l2.ticket_id = l1.ticket_id "
            "JOIN catalogo c2 ON c2.sku = l2.sku "
            "LEFT JOIN stock s ON s.sku = c2.sku "
            "WHERE l1.sku = ? AND c2.subcategoria != c1.subcategoria "
            "GROUP BY c2.sku "
            "HAVING COUNT(DISTINCT l1.ticket_id) >= ? "
            "ORDER BY c2.sku",
            (sku, reglas["tickets_minimos"]),
        ).fetchall()

    candidatos = []
    for fila in filas:
        candidato = dict(fila)
        candidato["confianza"] = candidato["tickets_juntos"] / total
        candidatos.append(candidato)

    # Mayor confianza primero; a igual confianza, el más barato. El orden de entrada
    # (por sku) hace que un empate total salga siempre igual.
    candidatos.sort(key=lambda c: (-c["confianza"], c["precio"]))
    candidatos = candidatos[: reglas["candidatos"]]

    return [
        c
        for c in candidatos
        if c["stock"] > 0
        and c["es_medicamento"].lower() != "si"
        and c["subcategoria"] != "leche_infantil"
    ]


def _normalizar(texto):
    """Pasa a minúsculas y saca los acentos, para comparar nombres sin que importen."""
    sin_acentos = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in sin_acentos if unicodedata.category(c) != "Mn")


def buscar_productos(texto, limite=5):
    """Busca productos del catálogo por nombre, con sus datos y su stock.

    Cada palabra del texto tiene que aparecer en la descripción (sin importar
    mayúsculas ni acentos). No filtra por stock ni por tipo de producto: el que
    busca necesita encontrar también los medicamentos. Ordenados por sku.
    """
    palabras = _normalizar(texto).split()
    if not palabras:
        return []
    with closing(sqlite3.connect(DB_PATH)) as con:
        con.row_factory = sqlite3.Row
        filas = con.execute(
            "SELECT c.*, COALESCE(s.unidades, 0) AS stock "
            "FROM catalogo c LEFT JOIN stock s ON s.sku = c.sku "
            "ORDER BY c.sku"
        ).fetchall()
    encontrados = [
        dict(fila)
        for fila in filas
        if all(p in _normalizar(fila["descripcion"]) for p in palabras)
    ]
    return encontrados[:limite]


def marcas_del_catalogo():
    """Devuelve las marcas distintas del catálogo, en minúsculas (sin acentos no se normaliza)."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        filas = con.execute("SELECT DISTINCT marca FROM catalogo").fetchall()
    return {marca.casefold() for (marca,) in filas if marca}


def segmento_de(cliente_id):
    """Devuelve el segmento del cliente en minusculas (oro, plata, bronce); None si no existe."""
    with closing(sqlite3.connect(DB_PATH)) as con:
        fila = con.execute(
            "SELECT segmento FROM clientes WHERE cliente_id = ?", (cliente_id,)
        ).fetchone()
    return fila[0].lower() if fila else None


def crear_indices(con):
    """Crea los índices que aceleran las consultas de compras."""
    con.execute("CREATE INDEX IF NOT EXISTS ix_tickets_cliente ON tickets(cliente_id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_lineas_ticket ON lineas(ticket_id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_lineas_sku ON lineas(sku)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("cargar")
    p = sub.add_parser("cliente")
    p.add_argument("cliente_id")
    p.add_argument("--excel", action="store_true")
    args = parser.parse_args()
    if args.comando == "cargar":
        cargar()
    else:
        ver_cliente(args.cliente_id, args.excel)
