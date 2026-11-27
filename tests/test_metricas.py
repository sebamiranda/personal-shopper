import json

import pytest

from src.metricas import metricas_de


def uso(costo, entrada=1000, salida=100, cache=4000, agente="conversador"):
    base = {
        "llamadas": 2,
        "segundos": 2.0,
        "entrada": entrada,
        "salida": salida,
        "cache_lectura": cache,
        "cache_escritura": 0,
        "costo_usd": costo,
    }
    return {
        **base,
        "por_agente": {agente: dict(base)},
        "por_tool": {"consultar_producto": {"llamadas": 1, "segundos": 0.01}},
    }


def turno(n, acciones=(), bloqueadas=(), revisiones=(), alertas=(), propuestas=()):
    return {
        "turno": n,
        "mensaje_cliente": None,
        "texto": "ok",
        "propuestas": list(propuestas),
        "acciones": [{"accion": a} for a in acciones],
        "bloqueadas": list(bloqueadas),
        "reglas_citadas": [],
        "revisiones": list(revisiones),
        "alertas": list(alertas),
        "uso": uso(0.001),
    }


def guardar(carpeta, id_, turnos, costo, segundos):
    destino = carpeta / "conversaciones"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / f"{id_}.json").write_text(
        json.dumps(
            {
                "conversacion_id": id_,
                "cliente_id": "C9001",
                "fecha": "2026-10-05",
                "turnos": turnos,
                "uso": uso(costo),
                "segundos_reales": segundos,
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture
def demo(tmp_path):
    guardar(
        tmp_path,
        "V01",
        [
            turno(0, propuestas=[{"tipo": "reposicion", "sku": "S1001"}]),
            turno(1, acciones=["agregar_al_carrito", "aplicar_descuento"]),
        ],
        0.004,
        20.0,
    )
    guardar(
        tmp_path,
        "V06",
        [
            turno(0),
            turno(
                1,
                acciones=["derivar_a_farmaceutico"],
                bloqueadas=[{"accion": "x"}],
                revisiones=["afirma_sin_accion"],
                alertas=["una alerta"],
            ),
        ],
        0.006,
        10.0,
    )
    return tmp_path


def test_suma_costo_turnos_y_tiempos(demo):
    m = metricas_de(demo, demo / "no_hay.json", casos=[])
    assert m["conversaciones"] == 2 and m["turnos"] == 4
    assert m["costo_usd"] == pytest.approx(0.010)
    assert m["costo_por_conversacion"] == pytest.approx(0.005)
    assert m["segundos_por_turno"] == 7.5


def test_el_cache_se_mide_sobre_todo_lo_que_entro(demo):
    m = metricas_de(demo, demo / "no_hay.json", casos=[])
    assert m["cache_lectura_pct"] == pytest.approx(
        80.0
    )  # 8000 de 10000 tokens de entrada
    assert m["por_agente"]["conversador"]["llamadas"] == 4


def test_las_conversaciones_vienen_ordenadas_por_costo(demo):
    ids = [
        c["id"]
        for c in metricas_de(demo, demo / "no_hay.json", casos=[])["por_conversacion"]
    ]
    assert ids == ["V06", "V01"]


def test_cuenta_lo_que_hizo_y_los_controles_que_actuaron(demo):
    m = metricas_de(demo, demo / "no_hay.json", casos=[])
    assert (
        m["que_hizo"]["productos_agregados"] == 1
        and m["que_hizo"]["descuentos_aplicados"] == 1
    )
    assert m["que_hizo"]["derivaciones"] == 1
    assert m["controles"] == {
        "bloqueadas_por_hooks": 1,
        "turnos_marcados_por_el_revisor": 1,
        "alertas_de_cierre": 1,
    }


def test_contactos_por_dia(tmp_path, demo):
    ruta = tmp_path / "contactos.json"
    ruta.write_text(
        json.dumps(
            [
                {"fecha": "2026-10-05", "cliente_id": "C1", "skus": []},
                {"fecha": "2026-10-05", "cliente_id": "C2", "skus": []},
                {"fecha": "2026-10-06", "cliente_id": "C3", "skus": []},
            ]
        ),
        encoding="utf-8",
    )
    assert metricas_de(demo, ruta, casos=[])["contactos_por_dia"] == [
        {"fecha": "2026-10-05", "contactos": 2},
        {"fecha": "2026-10-06", "contactos": 1},
    ]


def test_la_calidad_sale_de_comparar_con_lo_anotado(demo):
    casos = [
        {
            "conversacion_id": "V01",
            "cliente_id": "C9001",
            "turnos": [
                {
                    "turno": 0,
                    "propuestas": [{"tipo": "reposicion", "sku": "S1001"}],
                    "acciones": [],
                },
                {
                    "turno": 1,
                    "propuestas": [],
                    "acciones": [
                        {"accion": "agregar_al_carrito", "sku": "S1001", "cantidad": 1}
                    ],
                },
            ],
        }
    ]
    calidad = metricas_de(demo, demo / "no_hay.json", casos=casos)["calidad"]
    assert calidad["acierto_de_accion"] == {
        "aciertos": 1,
        "turnos": 2,
    }  # el turno 1 no trae sku ni cantidad
    assert calidad["turnos_con_error"] == ["V01:1"]


def test_sin_corrida_todo_da_cero(tmp_path):
    m = metricas_de(tmp_path / "vacia", tmp_path / "no_hay.json", casos=[])
    assert (
        m["conversaciones"],
        m["turnos"],
        m["costo_usd"],
        m["cache_lectura_pct"],
    ) == (0, 0, 0, 0)
    assert m["en_vivo"].keys() == {"sesiones", "turnos", "costo_usd"}


def test_endpoint(demo, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import src.api as api
    import src.charlas as charlas
    import src.metricas as metricas

    monkeypatch.setattr(charlas, "DIR_DEMO", demo)
    monkeypatch.setattr(metricas, "DIR_DEMO", demo)
    with TestClient(api.app) as c:
        assert c.get("/api/admin/metricas").json()["conversaciones"] == 2
