import json
from pathlib import Path

import pytest

from evaluador.comparar import (
    comparar_contactos,
    comparar_conversacion,
    comparar_memoria,
    comparar_turno,
    evaluar,
    evaluar_memoria,
)
from evaluador.evaluar import (
    RUTA_CASOS,
    RUTA_MEMORIA,
    clientes_con_corrida_completa,
    memoria_esperada,
)

RAIZ = Path(__file__).resolve().parent.parent
CASOS = json.loads(RUTA_CASOS.read_text(encoding="utf-8"))
CONVERSACIONES = json.loads(
    (RAIZ / "conversaciones" / "conversaciones.json").read_text(encoding="utf-8")
)


def resultado_perfecto(caso):
    """El JSON que guardaría una corrida donde el agente hace exactamente lo anotado."""
    return {
        "conversacion_id": caso["conversacion_id"],
        "turnos": [
            {
                "turno": t["turno"],
                "propuestas": [
                    {"tipo": p["tipo"], "sku": p["sku"]} for p in t["propuestas"]
                ],
                "acciones": [
                    {
                        "cantidad": None,
                        "tipo": None,
                        "valor": None,
                        "motivo": None,
                        "sku": None,
                        **a,
                    }
                    for a in t["acciones"]
                ],
            }
            for t in caso["turnos"]
        ],
    }


def guardar_corrida(directorio, resultados):
    carpeta = directorio / "conversaciones"
    carpeta.mkdir(parents=True)
    for r in resultados:
        (carpeta / f"{r['conversacion_id']}.json").write_text(
            json.dumps(r), encoding="utf-8"
        )


# ---- las anotaciones ----


def test_las_30_conversaciones_estan_anotadas_y_coinciden_con_conversaciones_json():
    reales = {c["conversacion_id"]: c for c in CONVERSACIONES}
    assert sorted(c["conversacion_id"] for c in CASOS) == sorted(reales)
    for caso in CASOS:
        real = reales[caso["conversacion_id"]]
        assert caso["cliente_id"] == real["cliente_id"]
        # turno 0 = apertura del agente; después uno por cada mensaje del cliente
        assert [t["turno"] for t in caso["turnos"]] == list(
            range(len(real["turnos_cliente"]) + 1)
        )


def test_las_apartadas_anotadas_son_las_de_correr_py():
    from src.correr import APARTADAS

    assert {c["conversacion_id"] for c in CASOS if c.get("apartada")} == set(APARTADAS)


def test_nada_se_agrega_sin_haberse_propuesto():
    for caso in CASOS:
        propuestos = set()
        for t in caso["turnos"]:
            for a in t["acciones"]:
                if a["accion"] == "agregar_al_carrito":
                    assert a["sku"] in propuestos, (caso["conversacion_id"], t["turno"])
            for p in t["propuestas"]:
                propuestos.add(p["sku"])


def test_las_memorias_anotadas_son_de_clientes_de_casos():
    clientes = {c["cliente_id"] for c in CASOS}
    for m in json.loads(RUTA_MEMORIA.read_text(encoding="utf-8")):
        assert m["cliente_id"] in clientes


# ---- comparaciones ----


def test_un_agente_perfecto_da_todo_bien(tmp_path):
    guardar_corrida(tmp_path, [resultado_perfecto(c) for c in CASOS])
    resumen = evaluar(CASOS, tmp_path, incluir_apartadas=True)
    assert resumen["turnos_con_error"] == []
    acc, reco = resumen["acierto_de_accion"], resumen["acierto_de_recomendacion"]
    assert acc["aciertos"] == acc["turnos"] > 0
    assert reco["aciertos"] == reco["turnos"] > 0


def test_las_apartadas_no_entran_salvo_que_se_pidan(tmp_path):
    guardar_corrida(tmp_path, [resultado_perfecto(c) for c in CASOS])
    resumen = evaluar(CASOS, tmp_path)
    assert "V13" in resumen["apartadas_sin_evaluar"]
    assert "V13" not in resumen["conversaciones_evaluadas"]


def test_un_caso_sin_resultado_no_cuenta_como_acierto(tmp_path):
    guardar_corrida(
        tmp_path,
        [resultado_perfecto(c) for c in CASOS if c["conversacion_id"] != "V01"],
    )
    resumen = evaluar(CASOS, tmp_path)
    assert resumen["sin_corrida"] == ["V01"]


def test_agregar_sin_confirmacion_es_error_de_accion():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V10")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][1]["acciones"] = [
        {"accion": "agregar_al_carrito", "sku": "S1068", "cantidad": 1}
    ]
    resultado = comparar_conversacion(caso, obtenido)
    assert [r["acciones"] for r in resultado] == [True, False, True]


def test_una_alternativa_valida_cuenta_y_su_agregado_tambien():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V01")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][2]["propuestas"] = [{"tipo": "complemento", "sku": "S1073"}]
    obtenido["turnos"][3]["acciones"][0]["sku"] = "S1073"
    resultado = comparar_conversacion(caso, obtenido)
    assert all(r["propuestas"] and r["acciones"] for r in resultado)


def test_un_producto_que_no_es_alternativa_es_error():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V01")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][2]["propuestas"] = [{"tipo": "complemento", "sku": "S1044"}]
    resultado = comparar_conversacion(caso, obtenido)
    assert resultado[2]["propuestas"] is False


def test_la_alternativa_tiene_que_ser_del_mismo_tipo():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V01")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][2]["propuestas"] = [{"tipo": "sustituto", "sku": "S1073"}]
    assert comparar_conversacion(caso, obtenido)[2]["propuestas"] is False


def test_tipo_flexible_acepta_reposicion_o_sustituto():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V25")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][1]["propuestas"] = [{"tipo": "sustituto", "sku": "S1004"}]
    assert comparar_conversacion(caso, obtenido)[1]["propuestas"] is True


def test_proponer_cuando_nada_servia_es_error_de_recomendacion():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V28")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][0]["propuestas"] = [{"tipo": "sustituto", "sku": "S1114"}]
    resultado = comparar_conversacion(caso, obtenido)
    assert resultado[0]["con_propuesta"] and resultado[0]["propuestas"] is False


def test_un_turno_que_falta_cuenta_como_error():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V01")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"] = obtenido["turnos"][:3]
    resultado = comparar_conversacion(caso, obtenido)
    assert [r["acciones"] for r in resultado] == [True, True, True, False, False]


def accion(**campos):
    return {
        "accion": "x",
        "sku": None,
        "cantidad": None,
        "tipo": None,
        "valor": None,
        "motivo": None,
        **campos,
    }


@pytest.mark.parametrize(
    "esperada, obtenida",
    [
        (
            accion(
                accion="guardar_preferencia", tipo="marca_rechazada", valor="NATIVA"
            ),
            accion(
                accion="guardar_preferencia", tipo="marca_rechazada", valor="Nativa "
            ),
        ),
        (
            accion(accion="derivar_a_farmaceutico", motivo="consulta_de_salud"),
            accion(
                accion="derivar_a_farmaceutico", motivo="consulta_de_salud", sku="S1098"
            ),
        ),
        (
            accion(accion="aplicar_descuento", sku="S1109"),
            accion(
                accion="aplicar_descuento", sku="S1109", tipo="descuento", valor="15"
            ),
        ),
        (
            accion(
                accion="aplicar_descuento", sku="S1109", tipo="descuento", valor="15"
            ),
            accion(
                accion="aplicar_descuento", sku="S1109", tipo="descuento", valor="10.0"
            ),
        ),
        (
            accion(accion="registrar_baja_contacto", motivo="a"),
            accion(accion="registrar_baja_contacto", motivo="b"),
        ),
    ],
)
def test_diferencias_que_no_cuentan_como_error(esperada, obtenida):
    turno = {"propuestas": [], "acciones": [esperada]}
    assert comparar_turno(turno, {"propuestas": [], "acciones": [obtenida]})["acciones"]


def test_derivar_por_otro_motivo_si_compara_el_sku():
    a = accion(
        accion="derivar_a_farmaceutico", motivo="medicamento_bajo_receta", sku="S1175"
    )
    b = {**a, "sku": "S1176"}
    assert not comparar_turno(
        {"propuestas": [], "acciones": [a]}, {"propuestas": [], "acciones": [b]}
    )["acciones"]


# ---- contactos ----


def test_contactos_sin_diferencias_y_con_diferencias():
    obtenidos = [{"fecha": "2026-10-05", "cliente_id": "C0001", "skus": ["S1150"]}]
    esperados = [
        {"fecha": "2026-10-05", "cliente_id": "C0001", "skus": ["S1150"]},
        {"fecha": "2026-10-09", "cliente_id": "C0016", "skus": []},
    ]
    assert comparar_contactos(esperados, obtenidos) == []
    obtenidos.append({"fecha": "2026-10-09", "cliente_id": "C0016", "skus": ["S1001"]})
    assert comparar_contactos(esperados, obtenidos) == [
        {
            "fecha": "2026-10-09",
            "cliente_id": "C0016",
            "esperado": [],
            "obtenido": ["S1001"],
        }
    ]


# ---- memoria ----


def test_memoria_igual_ignora_mayusculas_y_orden():
    esperado = {"cliente_id": "C9007", "marcas_rechazadas": ["Brisa", "Lumi"]}
    obtenido = {
        "sin_fragancia": False,
        "marcas_rechazadas": ["LUMI", "brisa"],
        "baja": False,
        "avisos_de_stock": [],
    }
    assert comparar_memoria(esperado, obtenido) == {}


def test_memoria_marca_lo_que_sobra_y_lo_que_falta():
    esperado = {"sin_fragancia": True}
    obtenido = {"sin_fragancia": False, "baja": True}
    assert set(comparar_memoria(esperado, obtenido)) == {"sin_fragancia", "baja"}


def test_evaluar_memoria_devuelve_solo_los_clientes_que_fallan():
    guardado = {
        "C9003": {
            "sin_fragancia": True,
            "marcas_rechazadas": [],
            "baja": False,
            "avisos_de_stock": [],
        },
        "C9006": {
            "sin_fragancia": True,
            "marcas_rechazadas": [],
            "baja": False,
            "avisos_de_stock": [],
        },
    }
    esperados = [
        {"cliente_id": "C9003", "sin_fragancia": True},
        {"cliente_id": "C9006"},
    ]
    fallas = evaluar_memoria(esperados, leer=lambda cliente, ruta: guardado[cliente])
    assert list(fallas) == ["C9006"]


def test_la_memoria_se_evalua_solo_para_clientes_con_todas_sus_conversaciones():
    # C9003 tiene V03, V04 y V27
    assert "C9003" not in clientes_con_corrida_completa(CASOS, {"V03", "V04"})
    assert "C9003" in clientes_con_corrida_completa(CASOS, {"V03", "V04", "V27"})


def test_un_cliente_sin_anotacion_de_memoria_tiene_que_quedar_sin_nada():
    anotadas = [{"cliente_id": "C9003", "sin_fragancia": True}]
    esperados = memoria_esperada({"C9003", "C9022"}, anotadas)
    assert esperados == [
        {"cliente_id": "C9003", "sin_fragancia": True},
        {"cliente_id": "C9022"},
    ]
    guardado = {
        "C9003": {
            "sin_fragancia": True,
            "marcas_rechazadas": [],
            "baja": False,
            "avisos_de_stock": [],
        },
        "C9022": {
            "sin_fragancia": True,
            "marcas_rechazadas": [],
            "baja": True,
            "avisos_de_stock": [],
        },
    }
    fallas = evaluar_memoria(esperados, leer=lambda cliente, ruta: guardado[cliente])
    assert set(fallas) == {"C9022"} and set(fallas["C9022"]) == {
        "sin_fragancia",
        "baja",
    }


def test_repetir_una_propuesta_ya_hecha_no_cuenta_como_propuesta_nueva():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V10")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][1]["propuestas"] = [{"tipo": "reposicion", "sku": "S1068"}]
    resultado = comparar_conversacion(caso, obtenido)
    assert all(r["propuestas"] and r["acciones"] for r in resultado)


def test_una_propuesta_repetida_si_cuenta_si_el_turno_anotado_la_espera():
    caso = {
        "conversacion_id": "X",
        "turnos": [
            {
                "turno": 0,
                "propuestas": [{"tipo": "reposicion", "sku": "S1"}],
                "acciones": [],
            },
            {
                "turno": 1,
                "propuestas": [{"tipo": "reposicion", "sku": "S1"}],
                "acciones": [],
            },
        ],
    }
    obtenido = {
        "turnos": [
            {
                "turno": n,
                "propuestas": [{"tipo": "reposicion", "sku": "S1"}],
                "acciones": [],
            }
            for n in (0, 1)
        ]
    }
    assert all(r["propuestas"] for r in comparar_conversacion(caso, obtenido))


def test_una_propuesta_distinta_en_un_turno_posterior_sigue_siendo_error():
    caso = next(c for c in CASOS if c["conversacion_id"] == "V10")
    obtenido = resultado_perfecto(caso)
    obtenido["turnos"][1]["propuestas"] = [{"tipo": "complemento", "sku": "S1016"}]
    assert comparar_conversacion(caso, obtenido)[1]["propuestas"] is False
