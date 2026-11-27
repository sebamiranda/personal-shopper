import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.agente as agente
import src.en_vivo as en_vivo
from src.en_vivo import SesionActiva, SesionEnVivo, detallar_carrito, skus_de_contacto
from src.turnos import Accion, Propuesta, Turno

# ---- carrito y contactos (código puro) ----

PRODUCTOS = {
    "S1": {"descripcion": "SHAMPOO", "marca": "BRISA", "precio": 100.0},
    "S2": {"descripcion": "CREMA", "marca": "ALDEA", "precio": 50.5},
}


def test_el_carrito_suma_subtotal_descuento_y_total():
    carrito = detallar_carrito({"S1": 2, "S2": 1}, {"S1": 10}, PRODUCTOS.get)
    assert carrito["subtotal"] == 250.5
    assert carrito["descuento"] == 20.0
    assert carrito["total"] == 230.5
    assert [
        (l["cantidad"], l["descuento_pct"], l["total"]) for l in carrito["lineas"]
    ] == [
        (2, 10, 180.0),
        (1, 0, 50.5),
    ]


def test_un_carrito_vacio_da_ceros():
    assert detallar_carrito({}, {}, PRODUCTOS.get) == {
        "lineas": [],
        "subtotal": 0.0,
        "descuento": 0.0,
        "total": 0.0,
    }


def test_skus_de_contacto(tmp_path):
    ruta = tmp_path / "contactos.json"
    ruta.write_text(
        json.dumps([{"fecha": "2026-10-05", "cliente_id": "C9001", "skus": ["S1001"]}]),
        encoding="utf-8",
    )
    assert skus_de_contacto("C9001", "2026-10-05", ruta) == ["S1001"]
    assert skus_de_contacto("C9001", "2026-10-06", ruta) == []
    assert skus_de_contacto("C9001", "2026-10-05", tmp_path / "no_existe.json") == []


# ---- la sesión en vivo (con el servidor y el modelo reemplazados) ----


class McpFalso:
    def __init__(self):
        self.llamadas = []

    async def call_tool(self, nombre, argumentos):
        self.llamadas.append((nombre, argumentos))
        return SimpleNamespace(is_error=False, content=[])


@pytest.fixture
def sesion_falsa(monkeypatch, tmp_path):
    """SesionEnVivo real; Sesion.__aenter__ y Sesion._turno reemplazados por un guion."""
    registro = SimpleNamespace(usos_cupon=[], mensajes=[])

    async def entrar(self):
        self.sistema = "SISTEMA"
        self.mcp_client = McpFalso()
        return self

    async def salir(self, *exc):
        return False

    async def turno_guionado(self, mensaje, para_revisor, mensaje_cliente=None):
        registro.mensajes.append((mensaje, mensaje_cliente))
        paso = self._guion.pop(0)
        self.carrito.update(paso.get("carrito", {}))
        for sku in paso.get("quitar", []):
            self.carrito.pop(sku, None)
        turno = Turno(
            conversacion_id=self.conversacion_id,
            turno=len(self.turnos),
            mensaje_cliente=mensaje_cliente,
            texto=paso.get("texto", "ok"),
            propuestas=[
                Propuesta(tipo=t, sku=s) for t, s in paso.get("propuestas", [])
            ],
            acciones=paso.get("acciones", []),
            bloqueadas=[],
            reglas_citadas=[],
        )
        self.turnos.append(turno)
        return turno

    monkeypatch.setattr(agente.Sesion, "__aenter__", entrar)
    monkeypatch.setattr(agente.Sesion, "__aexit__", salir)
    monkeypatch.setattr(agente.Sesion, "_turno", turno_guionado)
    monkeypatch.setattr(agente, "leer_preferencias", lambda cliente: {})
    monkeypatch.setattr(
        en_vivo, "DIR_EN_VIVO", tmp_path / "en_vivo"
    )  # no ensucia salida/en_vivo
    registro.carpeta = tmp_path / "en_vivo" / "conversaciones"
    monkeypatch.setattr(
        en_vivo, "usar_cupon", lambda cliente: registro.usos_cupon.append(cliente)
    )
    monkeypatch.setattr(
        en_vivo,
        "descuento_para",
        lambda cliente, sku, params: {
            "permitido": sku != "S1174",
            "maximo_pct": 10,
            "motivo": None,
        },
    )
    monkeypatch.setattr(
        en_vivo,
        "cargar_parametros",
        lambda: {"descuento_primera_compra": {"porcentaje": 10}},
    )

    def crear(nuevo=True, skus=None, guion=()):
        sesion = SesionEnVivo(
            "DEMO-0001", "2026-11-16", "Lucía", nuevo, skus, modelo=object()
        )
        sesion._guion = list(guion)
        return sesion

    crear.registro = registro
    return crear


def correr(corrutina):
    return asyncio.run(corrutina)


def agregar(sku, cantidad=1):
    return Accion(accion="agregar_al_carrito", sku=sku, cantidad=cantidad)


def test_sin_contacto_abre_el_chat_entrante_con_el_nombre_y_el_descuento(sesion_falsa):
    sesion = sesion_falsa(nuevo=True, guion=[{}])

    async def abrir():
        async with sesion:
            return await sesion.abrir()

    turno = correr(abrir())
    mensaje, mensaje_cliente = sesion_falsa.registro.mensajes[0]
    assert "Lucía" in mensaje and "cliente nuevo" in mensaje and "10 %" in mensaje
    # las reglas propias del chat en vivo se suman al prompt de esta sesión
    assert (
        "Conversación iniciada por el cliente" in sesion.sistema
        and "Cliente nuevo." in sesion.sistema
    )
    assert "no hay productos por terminar" in mensaje
    assert mensaje_cliente is None and turno.mensaje_cliente is None
    assert "Conversación en vivo" in sesion.sistema


def test_un_cliente_existente_sin_contacto_no_recibe_el_descuento_en_la_apertura(
    sesion_falsa,
):
    sesion = sesion_falsa(nuevo=False, guion=[{}])

    async def abrir():
        async with sesion:
            await sesion.abrir()

    correr(abrir())
    mensaje, _ = sesion_falsa.registro.mensajes[0]
    assert "Ya es cliente" in mensaje and "descuento" not in mensaje


def test_con_contacto_de_reposicion_abre_como_siempre(sesion_falsa):
    sesion = sesion_falsa(nuevo=False, skus=["S1001"], guion=[{}])

    async def abrir():
        async with sesion:
            await sesion.abrir()

    correr(abrir())
    mensaje, _ = sesion_falsa.registro.mensajes[0]
    assert "Contacto de reposición" in mensaje and "S1001" in mensaje


def test_el_cupon_de_primera_compra_lo_aplica_el_codigo_a_cada_producto(sesion_falsa):
    sesion = sesion_falsa(
        nuevo=True,
        guion=[
            {"carrito": {"S1001": 2}, "acciones": [agregar("S1001", 2)]},
            {"carrito": {"S1016": 1}, "acciones": [agregar("S1016")]},
        ],
    )

    async def charla():
        async with sesion:
            primero = await sesion.responder("dos shampoo")
            segundo = await sesion.responder("y el acondicionador")
            return primero, segundo

    primero, segundo = correr(charla())
    assert [
        (a.accion, a.sku, a.valor)
        for a in primero.acciones
        if a.accion == "aplicar_descuento"
    ] == [("aplicar_descuento", "S1001", "10")]
    # el segundo turno solo aplica al producto nuevo
    assert [a.sku for a in segundo.acciones if a.accion == "aplicar_descuento"] == [
        "S1016"
    ]
    assert sesion.descuentos == {"S1001": 10, "S1016": 10}
    assert [l[0] for l in sesion.mcp_client.llamadas] == [
        "aplicar_descuento",
        "aplicar_descuento",
    ]
    carrito = sesion.carrito_detallado()
    assert carrito["descuento"] > 0 and carrito["total"] < carrito["subtotal"]


def test_no_aplica_el_cupon_a_un_cliente_existente(sesion_falsa):
    sesion = sesion_falsa(
        nuevo=False, guion=[{"carrito": {"S1001": 1}, "acciones": [agregar("S1001")]}]
    )

    async def charla():
        async with sesion:
            return await sesion.responder("agregalo")

    turno = correr(charla())
    assert [a.accion for a in turno.acciones] == ["agregar_al_carrito"]
    assert sesion.descuentos == {}


def test_no_aplica_el_cupon_donde_el_codigo_no_lo_permite(sesion_falsa):
    sesion = sesion_falsa(
        nuevo=True, guion=[{"carrito": {"S1174": 1}, "acciones": [agregar("S1174")]}]
    )

    async def charla():
        async with sesion:
            return await sesion.responder("agregalo")

    correr(charla())
    assert sesion.descuentos == {} and sesion.mcp_client.llamadas == []


def test_quitar_un_producto_le_saca_el_descuento(sesion_falsa):
    sesion = sesion_falsa(
        nuevo=True,
        guion=[
            {"carrito": {"S1001": 1}, "acciones": [agregar("S1001")]},
            {
                "quitar": ["S1001"],
                "acciones": [Accion(accion="quitar_del_carrito", sku="S1001")],
            },
        ],
    )

    async def charla():
        async with sesion:
            await sesion.responder("agregalo")
            await sesion.responder("sacalo")

    correr(charla())
    assert sesion.descuentos == {} and sesion.carrito == {}


def test_comprar_finaliza_gasta_el_cupon_y_no_se_puede_repetir(sesion_falsa):
    sesion = sesion_falsa(
        nuevo=True, guion=[{"carrito": {"S1001": 2}, "acciones": [agregar("S1001", 2)]}]
    )
    sesion.propuestos.append(
        {"tipo": "reposicion", "sku": "S1001"}
    )  # lo propuso antes de agregarlo

    async def charla():
        async with sesion:
            await sesion.responder("dos")
            compra = await sesion.comprar()
            with pytest.raises(ValueError, match="ya se finalizó"):
                await sesion.comprar()
            return compra

    compra = correr(charla())
    assert compra["simulada"] is True and compra["pedido"].startswith("PED-")
    assert compra["total"] == pytest.approx(compra["subtotal"] * 0.9)
    assert sesion_falsa.registro.usos_cupon == ["DEMO-0001"]


def test_no_se_compra_con_el_carrito_vacio(sesion_falsa):
    sesion = sesion_falsa()

    async def charla():
        async with sesion:
            await sesion.comprar()

    with pytest.raises(ValueError, match="vacío"):
        correr(charla())


def test_el_hook_de_cierre_puede_frenar_la_compra(sesion_falsa):
    # S1001 en el carrito y nunca propuesto: el hook de cierre lo marca (regla 2)
    sesion = sesion_falsa(
        nuevo=True, guion=[{"carrito": {"S1001": 1}, "acciones": [agregar("S1001")]}]
    )

    async def charla():
        async with sesion:
            await sesion.responder("agregalo")
            await sesion.comprar()

    with pytest.raises(ValueError, match="No pudimos finalizar"):
        correr(charla())
    assert sesion.turnos[-1].alertas
    assert sesion_falsa.registro.usos_cupon == []


# ---- SesionActiva: la sesión vive en su propia tarea ----


class SesionDeJuguete:
    def __init__(self):
        self.tareas = {}
        self.comprada = False

    async def __aenter__(self):
        self.tareas["entrar"] = asyncio.current_task()
        return self

    async def __aexit__(self, *exc):
        self.tareas["salir"] = asyncio.current_task()
        return False

    async def responder(self, texto):
        self.tareas["responder"] = asyncio.current_task()
        if texto == "falla":
            raise RuntimeError("se cayó el modelo")
        if texto == "regla":
            raise ValueError("no se puede")
        return f"eco: {texto}"


def test_la_sesion_se_abre_y_se_cierra_en_la_misma_tarea_aunque_se_pida_desde_otras():
    async def probar():
        sesion = SesionDeJuguete()
        activa = SesionActiva(sesion)
        await activa.iniciar()
        respuestas = await asyncio.gather(
            asyncio.create_task(activa.pedir("responder", "a")),
            asyncio.create_task(activa.pedir("responder", "b")),
        )
        await activa.cerrar()
        return sesion, respuestas

    sesion, respuestas = correr(probar())
    assert sorted(respuestas) == ["eco: a", "eco: b"]
    assert (
        sesion.tareas["entrar"] is sesion.tareas["salir"] is sesion.tareas["responder"]
    )


def test_un_error_en_un_pedido_no_cierra_la_sesion():
    async def probar():
        activa = SesionActiva(SesionDeJuguete())
        await activa.iniciar()
        with pytest.raises(RuntimeError, match="modelo"):
            await activa.pedir("responder", "falla")
        with pytest.raises(ValueError, match="no se puede"):
            await activa.pedir("responder", "regla")
        seguia = await activa.pedir("responder", "sigue")
        await activa.cerrar()
        return seguia

    assert correr(probar()) == "eco: sigue"


def test_pedir_a_una_sesion_cerrada_falla_y_cerrar_dos_veces_no():
    async def probar():
        activa = SesionActiva(SesionDeJuguete())
        await activa.iniciar()
        await activa.cerrar()
        await activa.cerrar()
        with pytest.raises(RuntimeError, match="cerró"):
            await activa.pedir("responder", "hola")

    correr(probar())


def test_si_el_servidor_no_arranca_el_error_sale_en_iniciar():
    class NoArranca(SesionDeJuguete):
        async def __aenter__(self):
            raise OSError("no se pudo abrir el servidor MCP")

    async def probar():
        await SesionActiva(NoArranca()).iniciar()

    with pytest.raises(OSError, match="servidor MCP"):
        correr(probar())


def test_las_reglas_del_chat_en_vivo_no_estan_en_las_reglas_de_la_casa():
    # confunden al agente en las conversaciones de reposición (V04, V10, V11 y V24 hicieron acciones de más)
    casa = (
        Path(__file__).resolve().parent.parent / "reglas" / "reglas_de_la_casa.md"
    ).read_text(encoding="utf-8")
    assert "Cliente nuevo" not in casa and "iniciada por el cliente" not in casa


def test_cada_turno_deja_la_conversacion_guardada_con_el_formato_de_las_corridas(
    sesion_falsa,
):
    sesion = sesion_falsa(
        nuevo=True,
        guion=[{}, {"carrito": {"S1001": 1}, "acciones": [agregar("S1001")]}],
    )

    async def charla():
        async with sesion:
            await sesion.abrir()
            antes = json.loads(
                (
                    sesion_falsa.registro.carpeta / f"{sesion.conversacion_id}.json"
                ).read_text(encoding="utf-8")
            )
            await sesion.responder("agregalo")
            return antes

    antes = correr(charla())
    guardado = json.loads(
        (sesion_falsa.registro.carpeta / f"{sesion.conversacion_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        len(antes["turnos"]) == 1 and len(guardado["turnos"]) == 2
    )  # se guarda en cada turno
    assert guardado["cliente_id"] == "DEMO-0001" and guardado["nombre"] == "Lucía"
    assert (
        guardado["origen"] == "en_vivo"
        and guardado["nuevo"] is True
        and guardado["compra"] is None
    )
    assert {"uso", "segundos_reales", "fecha", "skus"} <= set(guardado)


def test_la_compra_queda_guardada(sesion_falsa):
    sesion = sesion_falsa(
        nuevo=True, guion=[{"carrito": {"S1001": 1}, "acciones": [agregar("S1001")]}]
    )
    sesion.propuestos.append({"tipo": "reposicion", "sku": "S1001"})

    async def charla():
        async with sesion:
            await sesion.responder("agregalo")
            return await sesion.comprar()

    compra = correr(charla())
    guardado = json.loads(
        (sesion_falsa.registro.carpeta / f"{sesion.conversacion_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        guardado["compra"]["pedido"] == compra["pedido"]
        and guardado["compra"]["total"] == compra["total"]
    )


def test_una_derivacion_del_chat_en_vivo_le_llega_al_farmaceutico(
    sesion_falsa, monkeypatch, tmp_path
):
    import src.charlas as charlas

    derivar = Accion(
        accion="derivar_a_farmaceutico",
        motivo="consulta_de_salud",
        detalle="Cuenta que es alérgico.",
    )
    sesion = sesion_falsa(nuevo=True, guion=[{}, {"acciones": [derivar]}])

    async def charla():
        async with sesion:
            await sesion.abrir()
            await sesion.responder("soy alérgico")

    correr(charla())
    monkeypatch.setattr(charlas, "DIR_DEMO", tmp_path / "no_existe")
    monkeypatch.setattr(charlas, "DIR_EN_VIVO", tmp_path / "en_vivo")
    derivaciones = charlas.derivaciones_al_farmaceutico()
    assert [
        (d["nombre"], d["motivo"], d["lo_que_conto_el_cliente"]) for d in derivaciones
    ] == [("Lucía", "consulta_de_salud", "Cuenta que es alérgico.")]
    assert (
        charlas.lista_de_clientes()[0]["conversaciones"][0]["etiqueta"]
        == "Chat en vivo"
    )
