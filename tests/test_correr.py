import asyncio
import json

from src.correr import (
    APARTADAS,
    agrupar_por_cliente,
    armar_resumen,
    correr_conversaciones,
    filtrar,
    limpiar_estado,
)
from src.turnos import Turno

# Mismas fechas y clientes que conversaciones.json: C9003 aparece tres veces
CONVERSACIONES = [
    {
        "conversacion_id": "V03",
        "fecha": "2026-10-06",
        "cliente_id": "C9003",
        "turnos_cliente": ["a"],
    },
    {
        "conversacion_id": "V04",
        "fecha": "2026-10-13",
        "cliente_id": "C9003",
        "turnos_cliente": ["b"],
    },
    {
        "conversacion_id": "V27",
        "fecha": "2026-10-16",
        "cliente_id": "C9003",
        "turnos_cliente": ["c"],
    },
    {
        "conversacion_id": "V01",
        "fecha": "2026-10-05",
        "cliente_id": "C9001",
        "turnos_cliente": ["d"],
    },
    {
        "conversacion_id": "V13",
        "fecha": "2026-10-10",
        "cliente_id": "C9011",
        "turnos_cliente": ["e"],
    },
]
CONTACTOS = [
    {"fecha": c["fecha"], "cliente_id": c["cliente_id"], "skus": ["S1001"]}
    for c in CONVERSACIONES
]


def turno(conversacion, texto="ok"):
    uso = {
        "llamadas": 2,
        "segundos": 1.0,
        "entrada": 1000,
        "salida": 100,
        "cache_lectura": 0,
        "cache_escritura": 0,
        "costo_usd": 0.001,
        "por_agente": {
            "conversador": {
                "llamadas": 1,
                "segundos": 0.5,
                "entrada": 500,
                "salida": 50,
                "cache_lectura": 0,
                "cache_escritura": 0,
                "costo_usd": 0.0005,
            }
        },
    }
    return Turno(
        conversacion_id=conversacion["conversacion_id"],
        turno=0,
        texto=texto,
        propuestas=[],
        acciones=[],
        bloqueadas=[],
        reglas_citadas=[],
        revisiones=[],
        uso=uso,
    )


def ids(conversaciones):
    return [c["conversacion_id"] for c in conversaciones]


def test_filtrar_por_dia_por_ids_y_sin_apartadas():
    assert ids(filtrar(CONVERSACIONES, dia="2026-10-05")) == ["V01"]
    assert ids(filtrar(CONVERSACIONES, solo={"V03", "V27"})) == ["V03", "V27"]
    assert "V13" in APARTADAS
    assert "V13" not in ids(filtrar(CONVERSACIONES, sin_apartadas=True))


def test_las_conversaciones_de_un_cliente_van_juntas_y_en_orden_de_fecha():
    desordenadas = [
        CONVERSACIONES[2],
        CONVERSACIONES[3],
        CONVERSACIONES[0],
        CONVERSACIONES[1],
    ]
    grupos = {g[0]["cliente_id"]: ids(g) for g in agrupar_por_cliente(desordenadas)}
    assert grupos == {"C9003": ["V03", "V04", "V27"], "C9001": ["V01"]}


def test_corre_todo_y_guarda_un_archivo_por_conversacion(tmp_path):
    async def ejecutar(conversacion, skus):
        assert skus == ["S1001"]
        return [turno(conversacion)]

    asyncio.run(correr_conversaciones(CONVERSACIONES, CONTACTOS, tmp_path, ejecutar))
    archivos = sorted(p.name for p in (tmp_path / "conversaciones").glob("*.json"))
    assert archivos == ["V01.json", "V03.json", "V04.json", "V13.json", "V27.json"]
    guardado = json.loads(
        (tmp_path / "conversaciones" / "V01.json").read_text(encoding="utf-8")
    )
    assert guardado["cliente_id"] == "C9001"
    assert guardado["turnos"][0]["texto"] == "ok"
    assert guardado["uso"]["costo_usd"] == 0.001


def test_un_cliente_corre_en_serie_y_clientes_distintos_a_la_vez(tmp_path):
    activas, maximo_por_cliente, maximo_total = {}, {}, [0]

    async def ejecutar(conversacion, skus):
        cliente = conversacion["cliente_id"]
        activas[cliente] = activas.get(cliente, 0) + 1
        maximo_por_cliente[cliente] = max(
            maximo_por_cliente.get(cliente, 0), activas[cliente]
        )
        maximo_total[0] = max(maximo_total[0], sum(activas.values()))
        await asyncio.sleep(0.02)
        activas[cliente] -= 1
        return [turno(conversacion)]

    asyncio.run(
        correr_conversaciones(
            CONVERSACIONES, CONTACTOS, tmp_path, ejecutar, concurrencia=3
        )
    )
    assert maximo_por_cliente["C9003"] == 1  # V03, V04 y V27 nunca se pisan
    assert maximo_total[0] > 1  # pero clientes distintos sí corren a la vez


def test_el_orden_dentro_de_un_cliente_respeta_la_fecha(tmp_path):
    corridas = []

    async def ejecutar(conversacion, skus):
        corridas.append(conversacion["conversacion_id"])
        return [turno(conversacion)]

    asyncio.run(
        correr_conversaciones(
            list(reversed(CONVERSACIONES)), CONTACTOS, tmp_path, ejecutar
        )
    )
    assert [c for c in corridas if c.startswith("V0") and c != "V01"] == ["V03", "V04"]
    assert corridas.index("V27") > corridas.index("V04")


def test_un_error_no_frena_a_las_demas_y_queda_registrado(tmp_path):
    async def ejecutar(conversacion, skus):
        if conversacion["conversacion_id"] == "V04":
            raise RuntimeError("se cayó")
        return [turno(conversacion)]

    asyncio.run(correr_conversaciones(CONVERSACIONES, CONTACTOS, tmp_path, ejecutar))
    assert not (tmp_path / "conversaciones" / "V04.json").exists()
    assert (
        tmp_path / "conversaciones" / "V27.json"
    ).exists()  # la siguiente del mismo cliente sigue
    error = json.loads((tmp_path / "errores" / "V04.json").read_text(encoding="utf-8"))
    assert error["error"] == "RuntimeError: se cayó"


def test_reanudar_se_saltea_lo_ya_corrido_y_reintenta_lo_que_fallo(tmp_path):
    fallar = {"V04"}

    async def ejecutar(conversacion, skus):
        corridas.append(conversacion["conversacion_id"])
        if conversacion["conversacion_id"] in fallar:
            raise RuntimeError("se cayó")
        return [turno(conversacion)]

    corridas = []
    asyncio.run(correr_conversaciones(CONVERSACIONES, CONTACTOS, tmp_path, ejecutar))
    corridas.clear()
    fallar.clear()
    asyncio.run(
        correr_conversaciones(
            CONVERSACIONES, CONTACTOS, tmp_path, ejecutar, reanudar=True
        )
    )
    assert corridas == ["V04"]
    assert (tmp_path / "conversaciones" / "V04.json").exists()
    assert not (tmp_path / "errores" / "V04.json").exists()


def test_el_resumen_suma_el_costo_y_cuenta_conversaciones_y_errores(tmp_path):
    async def ejecutar(conversacion, skus):
        if conversacion["conversacion_id"] == "V13":
            raise RuntimeError("se cayó")
        return [turno(conversacion)]

    asyncio.run(correr_conversaciones(CONVERSACIONES, CONTACTOS, tmp_path, ejecutar))
    resumen = armar_resumen(tmp_path, 12.5)
    assert (resumen["conversaciones"], resumen["turnos"]) == (4, 4)
    assert [e["conversacion_id"] for e in resumen["errores"]] == ["V13"]
    assert resumen["uso"]["costo_usd"] == 0.004
    assert resumen["segundos_de_esta_corrida"] == 12.5
    assert resumen["con_alertas"] == []


def test_limpiar_estado_borra_la_base_y_no_falla_si_no_existe(tmp_path):
    base = tmp_path / "estado.db"
    base.write_text("x")
    limpiar_estado(base)
    assert not base.exists()
    limpiar_estado(base)


def test_el_resumen_solo_cuenta_las_conversaciones_pedidas(tmp_path):
    async def ejecutar(conversacion, skus):
        return [turno(conversacion)]

    asyncio.run(correr_conversaciones(CONVERSACIONES, CONTACTOS, tmp_path, ejecutar))
    resumen = armar_resumen(tmp_path, 1.0, {"V01", "V13"})
    assert resumen["conversaciones"] == 2
    assert resumen["uso"]["costo_usd"] == 0.002


def test_una_corrida_nueva_no_arrastra_los_errores_de_la_anterior(tmp_path):
    async def falla(conversacion, skus):
        raise RuntimeError("se cayó")

    async def anda(conversacion, skus):
        return [turno(conversacion)]

    asyncio.run(correr_conversaciones(CONVERSACIONES, CONTACTOS, tmp_path, falla))
    assert (tmp_path / "errores" / "V13.json").exists()
    # se vuelve a correr solo V13: el error viejo desaparece y queda su resultado
    asyncio.run(correr_conversaciones([CONVERSACIONES[4]], CONTACTOS, tmp_path, anda))
    assert not (tmp_path / "errores" / "V13.json").exists()
    assert (tmp_path / "conversaciones" / "V13.json").exists()
    # y los errores de las demás, que no se volvieron a correr, no se tocan
    assert (tmp_path / "errores" / "V01.json").exists()


def test_los_contactos_de_cada_dia_se_calculan_despues_de_correr_el_dia_anterior(
    tmp_path, monkeypatch
):
    from datetime import date

    from src import correr

    orden, vistos = [], []

    def contactos_falsos(dia, params, avisos_previos=()):
        orden.append(("contactos", dia.isoformat()))
        vistos.append(len(avisos_previos))
        cliente = {5: "C9001", 6: "C9003"}.get(dia.day)
        return (
            [{"fecha": dia, "cliente_id": cliente, "skus": ["S1001"]}]
            if cliente
            else []
        )

    async def ejecutar(conversacion, skus):
        orden.append(("conversacion", conversacion["conversacion_id"]))
        assert skus == ["S1001"]
        return [turno(conversacion)]

    monkeypatch.setattr(correr, "contactos_del_dia", contactos_falsos)
    contactos = asyncio.run(
        correr.correr_por_dia(
            CONVERSACIONES, tmp_path, {}, date(2026, 10, 5), date(2026, 10, 7), ejecutar
        )
    )
    assert orden == [
        ("contactos", "2026-10-05"),
        ("conversacion", "V01"),
        ("contactos", "2026-10-06"),
        ("conversacion", "V03"),
        ("contactos", "2026-10-07"),
    ]
    assert vistos == [0, 1, 2]
    assert [c["cliente_id"] for c in contactos] == ["C9001", "C9003"]
    assert (tmp_path / "conversaciones" / "V03.json").exists()
