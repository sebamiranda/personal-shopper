import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import src.api as api
from src.seguridad import (
    decidir,
    es_local,
    limites_desde_entorno,
    motivo_de_tope_al_iniciar,
    motivo_de_tope_al_responder,
)
from src.turnos import Turno

LIMITES = {
    "sesiones_abiertas": 2,
    "sesiones_totales": 10,
    "mensajes_por_sesion": 3,
    "gasto_usd": 1.0,
}
OK = {"sesiones": 0, "turnos": 0, "costo_usd": 0.0}


# ---- quién es local ----
def test_es_local_desde_la_propia_maquina():
    assert es_local("localhost:8000", "127.0.0.1", {})
    assert es_local("127.0.0.1:8000", "::1", {})
    assert es_local("[::1]:8000", "::1", {})


@pytest.mark.parametrize(
    "host, cliente, headers",
    [
        ("algo.trycloudflare.com", "127.0.0.1", {}),  # el túnel llega desde loopback
        ("localhost:8000", "127.0.0.1", {"CF-Connecting-IP": "1.2.3.4"}),
        ("localhost:8000", "127.0.0.1", {"x-forwarded-for": "1.2.3.4"}),
        ("localhost:8000", "127.0.0.1", {"X-Forwarded-Host": "x.ngrok.app"}),
        ("localhost:8000", "192.168.0.10", {}),  # otra máquina de la red
        ("192.168.0.5:8000", "127.0.0.1", {}),  # la propia IP de la red, no loopback
        (None, "127.0.0.1", {}),
        ("localhost:8000", None, {}),
    ],
)
def test_todo_lo_demas_es_externo(host, cliente, headers):
    assert not es_local(host, cliente, headers)


# ---- qué se puede pedir desde afuera ----
@pytest.mark.parametrize(
    "path, metodo, esperado",
    [
        ("/cliente.html", "GET", "permitir"),
        ("/api/en-vivo/iniciar", "POST", "permitir"),
        ("/api/en-vivo/abc123/mensaje", "POST", "permitir"),
        ("/api/en-vivo/abc123", "DELETE", "permitir"),
        ("/", "GET", "redirigir"),
        ("/admin.html", "GET", "negar"),
        ("/farmaceutico.html", "GET", "negar"),
        ("/charlas.html", "GET", "negar"),
        ("/index.html", "GET", "negar"),
        ("/api/charlas", "GET", "negar"),
        ("/api/farmaceutico", "GET", "negar"),
        ("/api/admin/negocio", "GET", "negar"),
        ("/api/demo/reiniciar", "POST", "negar"),
        ("/docs", "GET", "negar"),
        ("/openapi.json", "GET", "negar"),
        ("/api/en-vivo/../admin.html", "GET", "negar"),
        ("//api/admin/negocio", "GET", "negar"),
        ("/api/en-vivo/x", "PUT", "negar"),
    ],
)
def test_decidir_desde_afuera(path, metodo, esperado):
    assert decidir(path, metodo, privilegiado=False) == esperado


def test_desde_la_maquina_local_se_permite_todo():
    assert decidir("/admin.html", "GET", privilegiado=True) == "permitir"
    assert decidir("/api/demo/reiniciar", "POST", privilegiado=True) == "permitir"


# ---- topes ----
def test_topes_al_iniciar():
    assert motivo_de_tope_al_iniciar(LIMITES, 0, OK) is None
    assert motivo_de_tope_al_iniciar(LIMITES, 2, OK)
    assert motivo_de_tope_al_iniciar(LIMITES, 0, {**OK, "sesiones": 10})
    assert motivo_de_tope_al_iniciar(LIMITES, 0, {**OK, "costo_usd": 1.0})


def test_topes_al_responder():
    assert motivo_de_tope_al_responder(LIMITES, 2, OK) is None
    assert motivo_de_tope_al_responder(LIMITES, 3, OK)
    assert motivo_de_tope_al_responder(LIMITES, 0, {**OK, "costo_usd": 1.5})


def test_los_limites_se_leen_del_entorno():
    assert limites_desde_entorno({})["sesiones_abiertas"] == 4
    ajustados = limites_desde_entorno(
        {"DEMO_MAX_SESIONES": "2", "DEMO_TOPE_GASTO_USD": "0.5"}
    )
    assert ajustados["sesiones_abiertas"] == 2 and ajustados["gasto_usd"] == 0.5


# ---- la API completa, con el filtro puesto ----
def desde_afuera():
    return TestClient(
        api.app,
        base_url="http://algo.trycloudflare.com",
        client=("127.0.0.1", 5000),
        headers={"cf-connecting-ip": "1.2.3.4"},
    )


def desde_aca():
    return TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 5000))


@pytest.mark.parametrize(
    "metodo, ruta",
    [
        ("get", "/admin.html"),
        ("get", "/farmaceutico.html"),
        ("get", "/api/charlas"),
        ("get", "/api/farmaceutico"),
        ("get", "/api/admin/negocio"),
        ("get", "/api/admin/metricas"),
        ("get", "/docs"),
        ("get", "/openapi.json"),
        ("post", "/api/demo/reiniciar"),
    ],
)
def test_desde_afuera_no_se_llega_a_lo_interno(metodo, ruta):
    assert getattr(desde_afuera(), metodo)(ruta).status_code == 404


def test_desde_afuera_la_raiz_lleva_al_chat_del_cliente():
    r = desde_afuera().get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/cliente.html"


def test_desde_afuera_se_ve_el_chat_del_cliente():
    assert desde_afuera().get("/cliente.html").status_code == 200


def test_desde_afuera_no_se_puede_salir_de_la_carpeta_publica():
    assert desde_afuera().get("/api/en-vivo/%2e%2e/admin.html").status_code == 404


def test_desde_aca_se_ve_todo_menos_docs():
    c = desde_aca()
    assert c.get("/admin.html").status_code == 200
    assert c.get("/api/charlas").status_code == 200
    assert c.get("/docs").status_code == 404


def test_desde_afuera_solo_se_entra_como_cliente_de_la_demo():
    r = desde_afuera().post(
        "/api/en-vivo/iniciar", json={"modo": "existente", "cliente_id": "C0001"}
    )
    assert r.status_code == 404


def test_el_tope_de_gasto_frena_el_inicio(monkeypatch):
    monkeypatch.setitem(api.LIMITES, "gasto_usd", 0.0)
    r = desde_afuera().post(
        "/api/en-vivo/iniciar", json={"modo": "nuevo", "nombre": "Ana"}
    )
    assert r.status_code == 429


def test_el_tope_de_sesiones_abiertas_frena_el_inicio(monkeypatch):
    abierta = {"activa": SimpleNamespace(ultimo_uso=time.monotonic())}
    monkeypatch.setattr(api, "sesiones", {"a": abierta, "b": abierta})
    monkeypatch.setitem(api.LIMITES, "sesiones_abiertas", 2)
    r = desde_afuera().post(
        "/api/en-vivo/iniciar", json={"modo": "nuevo", "nombre": "Ana"}
    )
    assert r.status_code == 429


def sesion_falsa(mensajes):
    turno = Turno(
        conversacion_id="X",
        turno=1,
        texto="hola",
        propuestas=[],
        acciones=[],
        bloqueadas=[],
        reglas_citadas=["Regla 3"],
        uso={"costo_usd": 0.001},
    )

    async def pedir(nombre, *args):
        return turno

    activa = SimpleNamespace(
        ultimo_uso=time.monotonic(),
        pedir=pedir,
        sesion=SimpleNamespace(
            comprada=False,
            carrito_detallado=lambda: {
                "lineas": [],
                "subtotal": 0,
                "descuento": 0,
                "total": 0,
            },
        ),
    )
    return {"activa": activa, "cliente": {}, "mensajes": mensajes}


def test_lo_tecnico_solo_sale_del_lado_de_la_maquina_local(monkeypatch):
    monkeypatch.setattr(api, "sesiones", {"s": sesion_falsa(0)})
    afuera = desde_afuera().post("/api/en-vivo/s/mensaje", json={"texto": "hola"})
    aca = desde_aca().post("/api/en-vivo/s/mensaje", json={"texto": "hola"})
    assert afuera.status_code == 200 and afuera.json()["tecnico"] is None
    assert aca.status_code == 200 and aca.json()["tecnico"]["reglas_citadas"] == [
        "Regla 3"
    ]


def test_el_tope_de_mensajes_por_sesion(monkeypatch):
    monkeypatch.setattr(api, "sesiones", {"s": sesion_falsa(30)})
    monkeypatch.setitem(api.LIMITES, "mensajes_por_sesion", 30)
    r = desde_afuera().post("/api/en-vivo/s/mensaje", json={"texto": "hola"})
    assert r.status_code == 429


# ---- acceso con PIN a todas las pantallas desde afuera ----
from src.seguridad import Acceso, pin_desde_entorno  # noqa: E402


def test_el_pin_tiene_que_tener_al_menos_seis_caracteres():
    assert pin_desde_entorno({}) is None
    assert pin_desde_entorno({"DEMO_PIN": "1234"}) is None
    assert pin_desde_entorno({"DEMO_PIN": " 123456 "}) == "123456"


def test_el_pin_correcto_da_una_cookie_valida_y_el_incorrecto_no():
    acceso = Acceso("secreto123")
    assert acceso.verificar("mal", "ip1") is None
    cookie = acceso.verificar("secreto123", "ip1")
    assert cookie and acceso.cookie_valida(cookie)
    assert not acceso.cookie_valida("otra")
    assert not acceso.cookie_valida(None)


def test_cada_arranque_invalida_las_cookies_anteriores():
    assert not Acceso("secreto123").cookie_valida(Acceso("secreto123").token())


def test_sin_pin_el_acceso_esta_apagado():
    acceso = Acceso(None)
    assert not acceso.activo
    assert acceso.verificar("", "ip1") is None
    assert not acceso.cookie_valida("x")


def test_cinco_fallos_bloquean_y_pasada_la_ventana_se_libera():
    acceso = Acceso("secreto123", intentos_maximos=5, ventana_segundos=300)
    for i in range(5):
        assert acceso.verificar("mal", "ip1", ahora=100 + i) is None
    assert acceso.bloqueado("ip1", ahora=110)
    assert (
        acceso.verificar("secreto123", "ip1", ahora=110) is None
    )  # ni con el PIN bueno
    assert not acceso.bloqueado("ip2", ahora=110)  # otra persona no se ve afectada
    assert not acceso.bloqueado("ip1", ahora=500)


def test_la_pagina_de_acceso_esta_permitida_desde_afuera():
    assert decidir("/acceso", "GET", privilegiado=False) == "permitir"
    assert decidir("/acceso", "POST", privilegiado=False) == "permitir"


def test_sin_pin_configurado_acceso_da_404(monkeypatch):
    monkeypatch.setattr(api, "ACCESO", Acceso(None))
    assert desde_afuera().get("/acceso").status_code == 404
    assert desde_afuera().post("/acceso", json={"pin": "x"}).status_code == 404


def test_con_el_pin_se_entra_a_todas_las_pantallas_desde_afuera(monkeypatch):
    monkeypatch.setattr(api, "ACCESO", Acceso("secreto123"))
    c = desde_afuera()
    assert c.get("/admin.html").status_code == 404  # todavía sin PIN
    assert c.post("/acceso", json={"pin": "mal"}).status_code == 401
    assert c.get("/acceso").status_code == 200
    assert c.post("/acceso", json={"pin": "secreto123"}).status_code == 200
    for ruta in (
        "/admin.html",
        "/farmaceutico.html",
        "/api/charlas",
        "/api/farmaceutico",
        "/api/admin/negocio",
        "/api/admin/metricas",
    ):
        assert c.get(ruta).status_code == 200, ruta
    assert c.get("/docs").status_code == 404  # /docs sigue cerrado


def test_con_la_cookie_de_otro_servidor_no_se_entra(monkeypatch):
    monkeypatch.setattr(api, "ACCESO", Acceso("secreto123"))
    c = desde_afuera()
    c.cookies.set("demo_acceso", Acceso("secreto123").token())
    assert c.get("/admin.html").status_code == 404


def test_cinco_intentos_fallidos_bloquean_aunque_despues_venga_el_pin_bueno(
    monkeypatch,
):
    monkeypatch.setattr(api, "ACCESO", Acceso("secreto123"))
    c = desde_afuera()
    for _ in range(5):
        assert c.post("/acceso", json={"pin": "mal"}).status_code == 401
    assert c.post("/acceso", json={"pin": "secreto123"}).status_code == 429


def test_con_pin_lo_tecnico_si_sale(monkeypatch):
    monkeypatch.setattr(api, "ACCESO", Acceso("secreto123"))
    monkeypatch.setattr(api, "sesiones", {"s": sesion_falsa(0)})
    c = desde_afuera()
    assert (
        c.post("/api/en-vivo/s/mensaje", json={"texto": "hola"}).json()["tecnico"]
        is None
    )
    c.post("/acceso", json={"pin": "secreto123"})
    assert c.post("/api/en-vivo/s/mensaje", json={"texto": "hola"}).json()["tecnico"][
        "reglas_citadas"
    ] == ["Regla 3"]
