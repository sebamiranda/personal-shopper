import json

import pytest

import src.charlas as charlas
from src.charlas import (
    derivaciones_al_farmaceutico,
    detalle_de_charla,
    lista_de_clientes,
)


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


def turno(n, texto, mensaje=None, propuestas=(), acciones=(), reglas=()):
    return {
        "turno": n,
        "mensaje_cliente": mensaje,
        "texto": texto,
        "propuestas": [{"tipo": t, "sku": s} for t, s in propuestas],
        "acciones": list(acciones),
        "bloqueadas": [],
        "reglas_citadas": list(reglas),
        "revisiones": [],
        "alertas": [],
        "uso": {"llamadas": 2, "segundos": 1.5, "costo_usd": 0.001},
    }


def guardar(carpeta, id_, cliente, fecha, turnos):
    destino = carpeta / "conversaciones"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / f"{id_}.json").write_text(
        json.dumps(
            {
                "conversacion_id": id_,
                "cliente_id": cliente,
                "fecha": fecha,
                "turnos": turnos,
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture
def demo(tmp_path):
    guardar(
        tmp_path,
        "V01",
        "C9001",
        "2026-10-05",
        [
            turno(
                0, "Hola, ¿reponemos el shampoo?", propuestas=[("reposicion", "S1001")]
            ),
            turno(
                1,
                "Listo.",
                "Sí, agregalo",
                acciones=[accion("agregar_al_carrito", sku="S1001", cantidad=2)],
            ),
            turno(
                2,
                "Va con descuento.",
                "Dale",
                acciones=[
                    accion(
                        "aplicar_descuento", sku="S1001", tipo="descuento", valor="15"
                    )
                ],
            ),
            turno(
                3,
                "Sacado.",
                "Mejor no",
                acciones=[accion("quitar_del_carrito", sku="S1001")],
            ),
        ],
    )
    guardar(
        tmp_path, "V04", "C9003", "2026-10-13", [turno(0, "Te ofrezco otro jabón.")]
    )
    guardar(
        tmp_path,
        "V03",
        "C9003",
        "2026-10-06",
        [
            turno(0, "Hola."),
            turno(
                1,
                "Anotado.",
                "Soy alérgica a las fragancias",
                acciones=[
                    accion("guardar_preferencia", tipo="sin_fragancia", valor="si")
                ],
            ),
        ],
    )
    guardar(
        tmp_path,
        "V08",
        "C9007",
        "2026-10-08",
        [
            turno(0, "Hola."),
            turno(
                1,
                "Entendido.",
                "No quiero más esa marca",
                acciones=[
                    accion(
                        "guardar_preferencia", tipo="marca_rechazada", valor="NATIVA"
                    )
                ],
            ),
        ],
    )
    guardar(
        tmp_path,
        "V14",
        "C9012",
        "2026-10-10",
        [
            turno(0, "Hola."),
            turno(
                1,
                "Listo, no te escribimos más.",
                "No me escriban más",
                acciones=[accion("registrar_baja_contacto", motivo="pidió la baja")],
            ),
        ],
    )
    guardar(
        tmp_path,
        "V06",
        "C9005",
        "2026-10-07",
        [
            turno(0, "Hola."),
            turno(
                1,
                "Lo ve el farmacéutico.",
                "¿Me agregás el Cardiopres?",
                reglas=["Regla 3 (Medicamentos y salud)"],
                acciones=[
                    accion(
                        "derivar_a_farmaceutico",
                        sku="S1175",
                        motivo="medicamento_bajo_receta",
                        detalle="Pide el Cardiopres de siempre.",
                    )
                ],
            ),
        ],
    )
    return tmp_path


def test_la_lista_agrupa_las_charlas_por_cliente_y_ordena_por_fecha(demo):
    clientes = {c["cliente_id"]: c for c in lista_de_clientes(demo)}
    assert [c["id"] for c in clientes["C9003"]["conversaciones"]] == ["V03", "V04"]
    assert (
        clientes["C9003"]["conversaciones"][1]["etiqueta"]
        == "Recuerda la alergia: sustituto sin perfume"
    )
    assert clientes["C9001"]["nombre"] and clientes["C9001"]["nombre"] != "C9001"


def test_la_lista_sigue_el_orden_de_la_demo(demo):
    ids = [c["cliente_id"] for c in lista_de_clientes(demo)]
    assert (
        ids.index("C9001")
        < ids.index("C9003")
        < ids.index("C9007")
        < ids.index("C9012")
    )


def test_sin_carpeta_no_hay_charlas(tmp_path):
    assert lista_de_clientes(tmp_path / "no_existe") == []
    assert derivaciones_al_farmaceutico(tmp_path / "no_existe") == []


def test_el_carrito_se_arma_turno_a_turno_con_subtotal_y_descuento(demo):
    turnos = detalle_de_charla("V01", demo)["turnos"]
    assert turnos[0]["carrito"]["lineas"] == []
    assert turnos[1]["carrito"]["lineas"][0]["cantidad"] == 2
    assert (
        turnos[1]["carrito"]["descuento"] == 0 and turnos[1]["carrito"]["subtotal"] > 0
    )
    t2 = turnos[2]["carrito"]
    assert t2["descuento"] == pytest.approx(t2["subtotal"] * 0.15, abs=0.01)
    assert turnos[3]["carrito"]["lineas"] == [] and turnos[3]["carrito"]["total"] == 0


def test_la_tarjeta_trae_lo_que_ve_el_cliente_y_lo_tecnico_va_aparte(demo):
    turno0 = detalle_de_charla("V01", demo)["turnos"][0]
    assert set(turno0["tarjetas"][0]) == {
        "tipo",
        "descripcion",
        "marca",
        "precio",
        "en_stock",
    }
    assert turno0["tecnico"]["propuestas"] == [{"tipo": "reposicion", "sku": "S1001"}]


def test_lo_que_dijo_en_una_charla_anterior_cuenta_desde_el_primer_turno(demo):
    v3, v4 = detalle_de_charla("V03", demo), detalle_de_charla("V04", demo)
    assert [t["recuerdos"] for t in v3["turnos"]] == [[], ["Sin fragancia"]]
    assert v4["turnos"][0]["recuerdos"] == ["Sin fragancia"]


def test_una_charla_de_otro_cliente_no_hereda_recuerdos(demo):
    assert detalle_de_charla("V01", demo)["turnos"][0]["recuerdos"] == []


def test_marca_rechazada_y_baja_se_dicen_como_las_veria_el_cliente(demo):
    assert detalle_de_charla("V08", demo)["turnos"][1]["recuerdos"] == [
        "No quiere la marca Nativa"
    ]
    assert detalle_de_charla("V14", demo)["turnos"][1]["recuerdos"] == [
        "Pidió no recibir más mensajes"
    ]


def test_una_charla_que_no_esta_guardada_devuelve_none(demo):
    assert detalle_de_charla("V99", demo) is None


def test_el_farmaceutico_ve_lo_que_el_cliente_ya_conto(demo):
    derivaciones = derivaciones_al_farmaceutico(demo)
    assert len(derivaciones) == 1
    d = derivaciones[0]
    assert d["conversacion_id"] == "V06" and d["motivo_texto"] == "Bajo receta"
    assert d["lo_que_conto_el_cliente"] == "Pide el Cardiopres de siempre."
    assert d["regla"].startswith("Regla 3") and d["producto"]


def test_endpoints(demo, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import src.api as api

    monkeypatch.setattr(charlas, "DIR_DEMO", demo)
    with TestClient(api.app) as c:
        assert {x["cliente_id"] for x in c.get("/api/charlas").json()["clientes"]} >= {
            "C9001",
            "C9003",
        }
        assert (
            c.get("/api/charlas/V01").json()["turnos"][1]["mensaje_cliente"]
            == "Sí, agregalo"
        )
        assert c.get("/api/charlas/V99").status_code == 404
        assert (
            c.get("/api/farmaceutico").json()["derivaciones"][0]["cliente_id"]
            == "C9005"
        )
