import pytest

from src import servidor_mcp
from src.contactos import cargar_parametros
from src.descuentos import REGLA_7_SIN_CUPON, descuento_para, rechazo_de_descuento
from src.estado import nuevo_estado, registrar_propuestas
from src.turnos import Propuesta, accion_de

PARAMS = cargar_parametros()


# Casos verificados a mano con clientes.csv y el catálogo. Usa la base real: antes hay que
# correr `python src/db.py cargar`.
@pytest.mark.parametrize(
    "cliente, sku, esperado",
    [
        # C9009 es oro y S1109 es un protector solar: hasta 15 %
        ("C9009", "S1109", {"permitido": True, "maximo_pct": 15, "motivo": None}),
        # C9010 es bronce y S1065 es un desodorante: hasta 5 %
        ("C9010", "S1065", {"permitido": True, "maximo_pct": 5, "motivo": None}),
        # C9011 es plata pero S1153 es una leche infantil: sin cupón
        (
            "C9011",
            "S1153",
            {"permitido": False, "maximo_pct": 0, "motivo": REGLA_7_SIN_CUPON},
        ),
        # S1175 es un medicamento
        (
            "C9009",
            "S1175",
            {"permitido": False, "maximo_pct": 0, "motivo": REGLA_7_SIN_CUPON},
        ),
    ],
)
def test_descuento_para(cliente, sku, esperado):
    assert descuento_para(cliente, sku, PARAMS) == esperado


def test_producto_o_cliente_inexistente_no_tiene_descuento():
    assert descuento_para("C9009", "S9999", PARAMS)["permitido"] is False
    assert descuento_para("C9999", "S1109", PARAMS)["permitido"] is False


def test_el_tope_es_inclusivo_y_se_rechaza_lo_que_lo_pasa():
    info = descuento_para("C9010", "S1065", PARAMS)  # bronce, máximo 5
    assert rechazo_de_descuento(info, 5) is None
    assert "máximo de descuento para este cliente es 5" in rechazo_de_descuento(info, 6)
    assert rechazo_de_descuento(info, 0) is not None


@pytest.fixture
def servidor(monkeypatch):
    """El servidor de una conversación de C9009 (oro), con S1109 propuesto."""
    monkeypatch.setattr(servidor_mcp, "estado", nuevo_estado())
    monkeypatch.setattr(servidor_mcp, "descuentos", {})
    monkeypatch.setattr(servidor_mcp, "cliente_actual", "C9009")
    registrar_propuestas(
        servidor_mcp.estado, [Propuesta(tipo="reposicion", sku="S1109")]
    )
    return servidor_mcp


def test_consultar_descuento_dice_el_maximo(servidor):
    assert servidor.consultar_descuento("S1109")["maximo_pct"] == 15


def test_aplicar_descuento_exige_el_producto_en_el_carrito(servidor):
    with pytest.raises(Exception) as error:
        servidor.aplicar_descuento("S1109", 10)
    assert "no está en el carrito" in str(error.value)
    assert servidor.descuentos == {}


def test_aplicar_descuento_dentro_del_tope(servidor):
    servidor.agregar_al_carrito("S1109", 1)
    resultado = servidor.aplicar_descuento("S1109", 15)
    assert resultado["descuentos"] == {"S1109": 15}
    assert servidor.descuentos == {"S1109": 15}


def test_aplicar_descuento_sobre_el_tope_se_rechaza(servidor):
    servidor.agregar_al_carrito("S1109", 1)
    with pytest.raises(Exception) as error:
        servidor.aplicar_descuento("S1109", 16)
    assert "máximo de descuento para este cliente es 15" in str(error.value)
    assert servidor.descuentos == {}


def test_quitar_del_carrito_saca_tambien_el_descuento(servidor):
    servidor.agregar_al_carrito("S1109", 1)
    servidor.aplicar_descuento("S1109", 10)
    servidor.quitar_del_carrito("S1109")
    assert servidor.descuentos == {}


def test_el_registro_anota_el_descuento_como_accion():
    accion = accion_de("aplicar_descuento", {"sku": "S1109", "porcentaje": 15})
    assert (accion.accion, accion.sku, accion.tipo, accion.valor) == (
        "aplicar_descuento",
        "S1109",
        "descuento",
        "15",
    )


def test_el_servidor_sirve_las_reglas_de_la_casa_como_prompt():
    texto = servidor_mcp.reglas_de_la_casa()
    assert texto.startswith("# Reglas de la casa")
    assert "descuento" in texto
