import json
from datetime import date
from pathlib import Path

from src.contactos import cargar_parametros, correr_dias

RAIZ = Path(__file__).resolve().parent.parent
RUTA_CONTACTOS = RAIZ / "salida" / "contactos.json"


def guardar_contactos(contactos, ruta=RUTA_CONTACTOS):
    """Guarda los contactos en un archivo JSON, con las fechas como texto AAAA-MM-DD."""
    contactos_serializables = [
        {
            "fecha": contacto["fecha"].isoformat(),
            "cliente_id": contacto["cliente_id"],
            "skus": contacto["skus"],
        }
        for contacto in contactos
    ]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(contactos_serializables, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    contactos = correr_dias(date(2026, 10, 5), date(2026, 10, 16), cargar_parametros())
    guardar_contactos(contactos)
    print(f"{len(contactos)} contactos guardados en {RUTA_CONTACTOS}")
