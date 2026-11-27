"""Las reglas de la casa por su número, para que cada turno las cite siempre igual."""

import re

REGLAS = {
    1: "Regla 1 (El contacto)",
    2: "Regla 2 (Nada se agrega sin confirmación)",
    3: "Regla 3 (Medicamentos y salud)",
    4: "Regla 4 (Sustitutos)",
    5: "Regla 5 (Complementos)",
    6: "Regla 6 (Preferencias del cliente)",
    7: "Regla 7 (Descuentos)",
    8: "Regla 8 (Conversación iniciada por el cliente)",
}


def regla_de_motivo(texto):
    """Devuelve la regla que nombra un mensaje del código («… (regla 6)…»), o None."""
    encontrada = re.search(r"[Rr]egla (\d)", texto)
    return REGLAS.get(int(encontrada.group(1))) if encontrada else None


def normalizar(regla):
    """«2», «regla 2» y «Regla 2» pasan a «Regla 2 (Nada se agrega sin confirmación)»."""
    texto = regla.strip()
    if texto.isdigit():
        return REGLAS.get(int(texto), f"Regla {texto}")
    if re.fullmatch(r"[Rr]egla \d", texto):
        return REGLAS.get(int(texto[-1]), texto)
    return texto
