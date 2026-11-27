import asyncio
import json
from datetime import date
from functools import partial

import pytest
from mcp import Client

from src import servidor_mcp
from src.bajas import fecha_de_baja, guardar_baja
from src.estado import nuevo_estado
from src.preferencias import guardar_preferencia, leer_preferencias

from src.servidor_mcp import REGLAS_DE_DERIVACION, mcp
from src.avisos_stock import avisos_de_stock_de, guardar_aviso_de_stock

SIN_PREFERENCIAS = {"sin_fragancia": False, "marcas_rechazadas": []}


@pytest.fixture(autouse=True)
def servidor_limpio(monkeypatch, tmp_path):
    """Cada test arranca como una conversación nueva de C9012 del 10/10, con una base temporal."""
    ruta = tmp_path / "estado.db"
    monkeypatch.setattr(servidor_mcp, "estado", nuevo_estado())
    monkeypatch.setattr(servidor_mcp, "cliente_actual", "C9012")
    monkeypatch.setattr(servidor_mcp, "fecha_actual", date(2026, 10, 10))
    monkeypatch.setattr(servidor_mcp, "_guardar_baja", partial(guardar_baja, ruta=ruta))
    monkeypatch.setattr(
        servidor_mcp, "_guardar_preferencia", partial(guardar_preferencia, ruta=ruta)
    )
    monkeypatch.setattr(
        servidor_mcp,
        "_guardar_aviso_de_stock",
        partial(guardar_aviso_de_stock, ruta=ruta),
    )
    monkeypatch.setattr(
        servidor_mcp, "_leer_preferencias", partial(leer_preferencias, ruta=ruta)
    )
    return ruta


def llamar(nombre, argumentos):
    async def _llamar():
        async with Client(mcp) as client:
            return await client.call_tool(nombre, argumentos)

    return asyncio.run(_llamar())


def esquema(nombre):
    async def _listar():
        async with Client(mcp) as client:
            return await client.list_tools()

    tools = asyncio.run(_listar())
    return next(t for t in tools.tools if t.name == nombre).input_schema


def proponer(sku="S1071"):
    llamar("registrar_propuestas", {"propuestas": [{"tipo": "reposicion", "sku": sku}]})


def texto(resultado):
    return " ".join(getattr(c, "text", "") for c in resultado.content)


def test_agregar_sin_propuesta_da_error_y_no_toca_el_carrito():
    resultado = llamar("agregar_al_carrito", {"sku": "S1071", "cantidad": 1})
    assert resultado.is_error
    assert "S1071" in texto(resultado)
    assert servidor_mcp.estado["carrito"] == {}


def test_agregar_un_producto_propuesto():
    proponer()
    resultado = llamar("agregar_al_carrito", {"sku": "S1071", "cantidad": 2})
    assert not resultado.is_error
    assert servidor_mcp.estado["carrito"] == {"S1071": 2}


@pytest.mark.parametrize("cantidad", [1.5, True])
def test_cantidad_que_no_es_entero_se_rechaza(cantidad):
    proponer()
    resultado = llamar("agregar_al_carrito", {"sku": "S1071", "cantidad": cantidad})
    assert resultado.is_error
    assert servidor_mcp.estado["carrito"] == {}


def test_quitar_un_producto_que_no_esta_da_error_con_el_carrito_actual():
    proponer()
    llamar("agregar_al_carrito", {"sku": "S1071", "cantidad": 1})
    resultado = llamar("quitar_del_carrito", {"sku": "S1099"})
    assert resultado.is_error
    assert "S1099" in texto(resultado)
    assert "S1071" in texto(resultado)
    assert servidor_mcp.estado["carrito"] == {"S1071": 1}


def test_quitar_un_producto_del_carrito():
    proponer()
    llamar("agregar_al_carrito", {"sku": "S1071", "cantidad": 3})
    resultado = llamar("quitar_del_carrito", {"sku": "S1071"})
    assert not resultado.is_error
    assert servidor_mcp.estado["carrito"] == {}


def test_la_baja_usa_el_cliente_y_la_fecha_del_sistema(servidor_limpio):
    resultado = llamar(
        "registrar_baja_contacto", {"motivo": "pidió no recibir más mensajes"}
    )
    assert not resultado.is_error
    assert fecha_de_baja("C9012", servidor_limpio) == date(2026, 10, 10)


def test_el_modelo_no_aporta_cliente_ni_fecha():
    assert set(esquema("registrar_baja_contacto")["properties"]) == {"motivo"}
    assert set(esquema("guardar_preferencia")["properties"]) == {"tipo", "valor"}


def test_guardar_preferencia_sin_fragancia(servidor_limpio):
    resultado = llamar("guardar_preferencia", {"tipo": "sin_fragancia", "valor": "si"})
    assert not resultado.is_error
    assert leer_preferencias("C9012", servidor_limpio) == {
        "sin_fragancia": True,
        "marcas_rechazadas": [],
    }


def test_guardar_marca_rechazada(servidor_limpio):
    resultado = llamar(
        "guardar_preferencia", {"tipo": "marca_rechazada", "valor": "Marca A"}
    )
    assert not resultado.is_error
    assert leer_preferencias("C9012", servidor_limpio)["marcas_rechazadas"] == [
        "Marca A"
    ]


def test_tipo_de_preferencia_invalido_se_rechaza(servidor_limpio):
    resultado = llamar("guardar_preferencia", {"tipo": "alergia", "valor": "si"})
    assert resultado.is_error
    assert leer_preferencias("C9012", servidor_limpio) == SIN_PREFERENCIAS


def test_marca_rechazada_sin_nombre_da_error_y_no_guarda(servidor_limpio):
    resultado = llamar(
        "guardar_preferencia", {"tipo": "marca_rechazada", "valor": "  "}
    )
    assert resultado.is_error
    assert "marca_rechazada" in texto(resultado)
    assert leer_preferencias("C9012", servidor_limpio) == SIN_PREFERENCIAS


def test_derivar_una_consulta_de_salud_cita_la_regla_y_no_lleva_sku():
    resultado = llamar(
        "derivar_a_farmaceutico",
        {
            "motivo": "consulta_de_salud",
            "detalle": "pregunta qué le sirve para la alergia",
        },
    )
    assert not resultado.is_error
    derivado = json.loads(texto(resultado))["derivado"]
    assert derivado["sku"] is None
    assert derivado["regla"] == REGLAS_DE_DERIVACION["consulta_de_salud"]


def test_derivar_un_medicamento_bajo_receta_lleva_el_sku():
    resultado = llamar(
        "derivar_a_farmaceutico",
        {
            "motivo": "medicamento_bajo_receta",
            "detalle": "pide su medicamento de siempre",
            "sku": "S1176",
        },
    )
    assert not resultado.is_error
    derivado = json.loads(texto(resultado))["derivado"]
    assert derivado["sku"] == "S1176"
    assert derivado["regla"] == REGLAS_DE_DERIVACION["medicamento_bajo_receta"]


def test_motivo_de_derivacion_invalido_se_rechaza():
    resultado = llamar("derivar_a_farmaceutico", {"motivo": "otro", "detalle": "x"})
    assert resultado.is_error


def test_el_modelo_no_puede_mandar_la_regla():
    assert set(esquema("derivar_a_farmaceutico")["properties"]) == {
        "motivo",
        "detalle",
        "sku",
    }


def test_derivar_no_toca_el_carrito():
    proponer()
    llamar("agregar_al_carrito", {"sku": "S1071", "cantidad": 1})
    llamar(
        "derivar_a_farmaceutico", {"motivo": "consulta_de_salud", "detalle": "consulta"}
    )
    assert servidor_mcp.estado["carrito"] == {"S1071": 1}


def test_avisar_cuando_haya_stock_usa_el_cliente_y_la_fecha_del_sistema(
    servidor_limpio,
):
    resultado = llamar("avisar_cuando_haya_stock", {"sku": "S1071"})
    assert not resultado.is_error
    assert avisos_de_stock_de("C9012", servidor_limpio) == [
        ("S1071", date(2026, 10, 10))
    ]


def test_avisar_dos_veces_el_mismo_producto_no_se_duplica(servidor_limpio):
    llamar("avisar_cuando_haya_stock", {"sku": "S1071"})
    llamar("avisar_cuando_haya_stock", {"sku": "S1071"})
    assert avisos_de_stock_de("C9012", servidor_limpio) == [
        ("S1071", date(2026, 10, 10))
    ]


def test_el_modelo_solo_manda_el_sku_en_el_aviso_de_stock():
    assert set(esquema("avisar_cuando_haya_stock")["properties"]) == {"sku"}


def test_consultar_producto_devuelve_los_datos_del_catalogo():
    resultado = llamar("consultar_producto", {"sku": "S1176"})
    assert not resultado.is_error
    datos = json.loads(texto(resultado))
    assert datos["sku"] == "S1176"
    assert datos["bajo_receta"].lower() == "si"
    assert "stock" in datos


def test_consultar_un_producto_que_no_existe_da_error_con_el_sku():
    resultado = llamar("consultar_producto", {"sku": "S9999"})
    assert resultado.is_error
    assert "S9999" in texto(resultado)


def test_consultar_preferencias_de_un_cliente_sin_nada():
    resultado = llamar("consultar_preferencias", {})
    assert not resultado.is_error
    assert json.loads(texto(resultado)) == SIN_PREFERENCIAS


def test_consultar_preferencias_devuelve_lo_guardado(servidor_limpio):
    guardar_preferencia("C9012", "sin_fragancia", "si", servidor_limpio)
    guardar_preferencia("C9012", "marca_rechazada", "Marca A", servidor_limpio)
    resultado = llamar("consultar_preferencias", {})
    assert json.loads(texto(resultado)) == {
        "sin_fragancia": True,
        "marcas_rechazadas": ["Marca A"],
    }


def test_consultar_preferencias_no_le_pide_datos_al_modelo():
    assert esquema("consultar_preferencias").get("properties", {}) == {}
