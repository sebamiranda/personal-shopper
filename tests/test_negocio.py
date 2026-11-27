import json

import pytest

from src.negocio import negocio_de

# S1001 shampoo, S1016 acondicionador (precios del catálogo real)


def accion(nombre, **campos):
    return {
        "accion": nombre,
        "sku": None,
        "cantidad": None,
        "tipo": None,
        "valor": None,
        "motivo": None,
        "detalle": None,
        **campos,
    }


def turno(n, propuestas=(), acciones=()):
    return {
        "turno": n,
        "mensaje_cliente": None,
        "texto": "ok",
        "reglas_citadas": [],
        "propuestas": [{"tipo": t, "sku": s} for t, s in propuestas],
        "acciones": list(acciones),
        "bloqueadas": [],
        "revisiones": [],
        "alertas": [],
        "uso": {},
    }


def guardar(carpeta, id_, cliente, fecha, turnos, costo=0.004, **extra):
    destino = carpeta / "conversaciones"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / f"{id_}.json").write_text(
        json.dumps(
            {
                "conversacion_id": id_,
                "cliente_id": cliente,
                "fecha": fecha,
                "turnos": turnos,
                "uso": {"costo_usd": costo},
                "segundos_reales": 10,
                **extra,
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture
def datos(tmp_path):
    ag = lambda sku, n=1: accion("agregar_al_carrito", sku=sku, cantidad=n)
    # V01: reposición + complemento, con 15 % de descuento en el shampoo
    guardar(
        tmp_path,
        "V01",
        "C9001",
        "2026-10-05",
        [
            turno(0, [("reposicion", "S1001")]),
            turno(
                1,
                acciones=[
                    ag("S1001", 2),
                    accion("aplicar_descuento", sku="S1001", valor="15"),
                ],
            ),
            turno(2, [("complemento", "S1016")]),
            turno(3, acciones=[ag("S1016")]),
        ],
    )
    # V10: no compra nada
    guardar(
        tmp_path,
        "V10",
        "C9008",
        "2026-10-06",
        [turno(0, [("reposicion", "S1001")]), turno(1)],
        costo=0.002,
    )
    # V06: derivada y sin compra
    guardar(
        tmp_path,
        "V06",
        "C9005",
        "2026-10-07",
        [
            turno(0),
            turno(
                1,
                acciones=[
                    accion(
                        "derivar_a_farmaceutico",
                        sku="S1175",
                        motivo="medicamento_bajo_receta",
                    )
                ],
            ),
        ],
    )
    # V14: pide la baja
    guardar(
        tmp_path,
        "V14",
        "C9012",
        "2026-11-02",
        [turno(0), turno(1, acciones=[accion("registrar_baja_contacto")])],
    )
    # chat en vivo: llegó a comprar, y otro con carrito sin comprar
    guardar(
        tmp_path,
        "EV1",
        "DEMO-0001",
        "2026-11-03",
        [turno(0, [("reposicion", "S1001")]), turno(1, acciones=[ag("S1001")])],
        compra={"pedido": "PED-1"},
    )
    guardar(
        tmp_path,
        "EV2",
        "DEMO-0002",
        "2026-11-03",
        [turno(0, [("reposicion", "S1001")]), turno(1, acciones=[ag("S1001")])],
        compra=None,
    )
    ruta = tmp_path / "contactos.json"
    ruta.write_text(
        json.dumps(
            [
                {"fecha": "2026-10-05", "cliente_id": "C1", "skus": ["S1001", "S1002"]},
                {"fecha": "2026-10-05", "cliente_id": "C2", "skus": ["S1001"]},
                {"fecha": "2026-10-06", "cliente_id": "C1", "skus": ["S1003"]},
                {"fecha": "2026-11-02", "cliente_id": "C3", "skus": ["S1001"]},
            ]
        ),
        encoding="utf-8",
    )
    return tmp_path, ruta


def test_ventas_descuentos_y_conversion_de_octubre(datos):
    carpeta, ruta = datos
    n = negocio_de("2026-10", None, carpeta, ruta)
    assert n["charlas"] == {
        "total": 3,
        "con_venta": 1,
        "con_descuento": 1,
        "derivadas": 1,
        "con_baja": 0,
    }
    assert (
        n["ventas"]["unidades"] == 3
        and n["ventas"]["ticket_promedio"] == n["ventas"]["monto_total"]
    )
    assert (
        n["descuentos"]["monto_total"] > 0
        and 0 < n["descuentos"]["pct_de_las_ventas"] < 15
    )


def test_el_descuento_es_el_porcentaje_del_subtotal(datos):
    carpeta, ruta = datos
    n = negocio_de("2026-10", None, carpeta, ruta)
    bruto = n["ventas"]["monto_total"] + n["descuentos"]["monto_total"]
    proporcion = n["descuentos"]["monto_total"] / bruto
    assert 0 < proporcion < 0.15  # el 15 % es solo del shampoo, no del acondicionador


def test_las_ventas_se_reparten_por_origen(datos):
    carpeta, ruta = datos
    por_origen = negocio_de("2026-10", None, carpeta, ruta)["ventas"]["por_origen"]
    assert por_origen["reposicion"] > 0 and por_origen["complemento"] > 0
    assert por_origen["sustituto"] == 0 and por_origen["otro"] == 0


def test_en_el_chat_en_vivo_solo_cuenta_lo_que_se_compro(datos):
    carpeta, ruta = datos
    n = negocio_de("2026-11", None, carpeta, ruta)
    assert (
        n["charlas"]["total"] == 3 and n["charlas"]["con_venta"] == 1
    )  # EV1 compró, EV2 dejó el carrito


def test_derivaciones_por_motivo_y_bajas(datos):
    carpeta, ruta = datos
    todo = negocio_de("todos", None, carpeta, ruta)
    assert (
        todo["bajas"]["clientes"][0]["cliente_id"] == "C9012"
        and todo["bajas"]["clientes"][0]["fecha"] == "2026-11-02"
    )
    assert todo["derivaciones"] == {
        "total": 1,
        "clientes": 1,
        "por_motivo": {"medicamento_bajo_receta": 1},
    }
    assert todo["bajas"]["total"] == 1
    assert negocio_de("2026-10", None, carpeta, ruta)["bajas"]["total"] == 0


def test_contactos_del_periodo_y_su_promedio_por_dia(datos):
    carpeta, ruta = datos
    n = negocio_de("2026-10", None, carpeta, ruta)
    assert n["dia"] is None and n["contactos"]["total"] == 3
    assert n["contactos"]["clientes"] == 2 and n["contactos"]["productos_avisados"] == 4
    assert (
        n["contactos"]["total_periodo"] == 3
        and n["contactos"]["promedio_por_dia"] == 1.5
    )
    assert [d["contactos"] for d in n["contactos"]["por_dia"]] == [2, 1]


def test_elegir_un_dia_filtra_todo_el_panel(datos):
    carpeta, ruta = datos
    dia = negocio_de("2026-10", "2026-10-05", carpeta, ruta)
    assert dia["dia"] == "2026-10-05"
    assert dia["contactos"]["total"] == 2 and dia["contactos"]["total_periodo"] == 3
    assert dia["charlas"]["total"] == 1 and dia["charlas"]["con_venta"] == 1  # solo V01
    assert dia["costo_del_asistente"]["total_usd"] == pytest.approx(0.004)
    assert dia["derivaciones"]["total"] == 0  # la derivación de V06 es del 7/10
    otro = negocio_de("2026-10", "2026-10-07", carpeta, ruta)
    assert otro["charlas"]["total"] == 1 and otro["charlas"]["con_venta"] == 0
    assert otro["derivaciones"]["total"] == 1 and otro["ventas"]["monto_total"] == 0
    assert otro["contactos"]["total"] == 0  # ese día no hubo contactos


def test_los_graficos_muestran_todos_los_dias_aunque_se_mire_uno(datos):
    carpeta, ruta = datos
    fechas = lambda n: [d["fecha"] for d in n["por_dia"]]
    assert fechas(negocio_de("2026-10", "2026-10-05", carpeta, ruta)) == fechas(
        negocio_de("2026-10", None, carpeta, ruta)
    )


def test_los_dias_del_selector_incluyen_los_de_charlas_sin_contactos(datos):
    carpeta, ruta = datos
    assert (
        "2026-11-03" in negocio_de("2026-11", None, carpeta, ruta)["dias"]
    )  # el chat en vivo no tiene contactos


def test_un_dia_que_no_existe_muestra_todo_el_periodo(datos):
    carpeta, ruta = datos
    n = negocio_de("2026-10", "2030-01-01", carpeta, ruta)
    assert n["dia"] is None and n["charlas"]["total"] == 3


def test_un_mes_que_no_existe_muestra_todo_el_periodo(datos):
    carpeta, ruta = datos
    n = negocio_de("1999-01", None, carpeta, ruta)
    assert n["mes"] == "todos" and n["meses"] == ["2026-10", "2026-11"]


def test_costo_del_asistente_por_charla_y_por_venta(datos):
    carpeta, ruta = datos
    n = negocio_de("2026-10", None, carpeta, ruta)["costo_del_asistente"]
    assert n["total_usd"] == pytest.approx(0.010) and n[
        "por_charla_usd"
    ] == pytest.approx(0.010 / 3, abs=1e-6)
    assert n["por_venta_usd"] == pytest.approx(0.010)


def test_productos_mas_vendidos(datos):
    carpeta, ruta = datos
    top = negocio_de("todos", None, carpeta, ruta)["top_productos"]
    assert top[0]["unidades"] >= top[-1]["unidades"] and top[0]["monto"] > 0


def test_sin_datos_todo_da_cero(tmp_path):
    n = negocio_de("todos", None, tmp_path / "vacia", tmp_path / "no_hay.json")
    assert (
        n["charlas"]["total"] == 0
        and n["ventas"]["monto_total"] == 0
        and n["contactos"]["total"] == 0
    )
    assert n["dia"] is None and n["top_productos"] == []


def test_endpoint(datos, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import src.api as api
    import src.charlas as charlas
    import src.negocio as negocio

    carpeta, ruta = datos
    monkeypatch.setattr(charlas, "DIR_DEMO", carpeta)
    monkeypatch.setattr(charlas, "DIR_EN_VIVO", carpeta / "no_existe")
    monkeypatch.setattr(negocio, "RUTA_CONTACTOS", ruta)
    with TestClient(api.app) as c:
        assert c.get("/api/admin/negocio?mes=2026-10").json()["charlas"]["total"] == 3


def test_actividad_por_dia_con_contactos_compras_y_costo(datos):
    carpeta, ruta = datos
    por_dia = {
        d["fecha"]: d for d in negocio_de("todos", None, carpeta, ruta)["por_dia"]
    }
    assert (
        por_dia["2026-10-05"]["contactos"] == 2
        and por_dia["2026-10-05"]["compras"] == 1
    )
    assert por_dia["2026-10-05"]["costo_usd"] == pytest.approx(0.004)
    assert por_dia["2026-10-06"]["compras"] == 0 and por_dia["2026-10-06"][
        "costo_usd"
    ] == pytest.approx(0.002)
    assert por_dia["2026-11-03"]["compras"] == 1  # el chat en vivo que compró


def test_clientes_nuevos_captados_en_el_chat_en_vivo(tmp_path):
    guardar(
        tmp_path,
        "EV1",
        "DEMO-0001",
        "2026-11-03",
        [
            turno(0),
            turno(1, acciones=[accion("agregar_al_carrito", sku="S1001", cantidad=1)]),
        ],
        compra={"pedido": "PED-1"},
        nuevo=True,
    )
    guardar(
        tmp_path, "EV2", "DEMO-0002", "2026-11-03", [turno(0)], compra=None, nuevo=True
    )
    n = negocio_de("todos", None, tmp_path, tmp_path / "no_hay.json")
    assert n["clientes_nuevos"] == {"total": 2, "con_compra": 1}


def test_base_de_clientes_dice_cuantos_aceptan_mensajes(datos):
    carpeta, ruta = datos
    base = negocio_de("todos", None, carpeta, ruta)["base_de_clientes"]
    assert (
        base["total"] > 0
        and 0 <= base["aceptan_contacto"] <= base["total"]
        and 0 <= base["pct"] <= 100
    )


def test_si_la_base_no_se_puede_leer_no_se_rompe_el_panel(datos, tmp_path):
    carpeta, ruta = datos
    assert (
        negocio_de("todos", None, carpeta, ruta, tmp_path / "no_hay.db")[
            "base_de_clientes"
        ]
        is None
    )
