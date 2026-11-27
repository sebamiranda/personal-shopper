import asyncio
import json
from pathlib import Path

from src.agente import conversar, skus_del_contacto

CONVERSACION = {
    "conversacion_id": "V07",
    "fecha": "2026-10-07",
    "cliente_id": "C9006",
    "turnos_cliente": [
        "No, todavía me queda bastante. Capaz en un par de semanas.",
        "No, nada, gracias.",
    ],
}

contactos = json.loads(Path("salida/contactos.json").read_text(encoding="utf-8"))
skus = skus_del_contacto(contactos, CONVERSACION["cliente_id"], CONVERSACION["fecha"])
turnos = asyncio.run(conversar(CONVERSACION, skus))
resultado = json.dumps([t.model_dump() for t in turnos], ensure_ascii=False, indent=2)
Path("salida_agente.json").write_text(resultado, encoding="utf-8")
print(resultado)
