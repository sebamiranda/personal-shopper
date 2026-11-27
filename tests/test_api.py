import pytest

pytest.importorskip("httpx")  # lo necesita TestClient

from fastapi.testclient import TestClient

import src.api as api
from src.clientes_nuevos import dar_de_alta, es_cliente_nuevo
from src.turnos import Propuesta, Turno


class SesionFalsa:
    """Hace de SesionEnVivo: sin modelo ni servidor MCP, con un carrito de juguete."""

    def __init__(
        self, cliente_id, fecha, nombre, nuevo, skus, conversacion_id, modelo=None
    ):
        self.cliente_id, self.fecha, self.nombre, self.nuevo, self.skus = (
            cliente_id,
            fecha,
            nombre,
            nuevo,
            skus,
        )
        self.comprada = False
        self.carrito = {}
        self.cerrada = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.cerrada = True
        return False

    def _turno(self, texto, propuestas=()):
        return Turno(
            conversacion_id="EN_VIVO",
            turno=0,
            texto=texto,
            propuestas=[Propuesta(tipo="reposicion", sku=s) for s in propuestas],
            acciones=[],
            bloqueadas=[],
            reglas_citadas=["Regla 2 (Nada se agrega sin confirmación)"],
        )

    async def abrir(self):
        return self._turno(f"Hola {self.nombre}, ¿qué necesitás?")

    async def responder(self, texto):
        if texto == "romper":
            raise RuntimeError("falló el modelo")
        if texto == "agregar":
            self.carrito = {"S1001": 1}
            return self._turno("Listo, lo agregué.", ["S1001"])
        return self._turno(f"Dijiste: {texto}")

    async def comprar(self):
        if not self.carrito:
            raise ValueError("Tu carrito está vacío.")
        self.comprada = True
        return {"pedido": "PED-ABC123", "simulada": True, **self.carrito_detallado()}

    def carrito_detallado(self):
        return {
            "lineas": [{"sku": s, "cantidad": c} for s, c in self.carrito.items()],
            "subtotal": 149.9 * sum(self.carrito.values()),
            "descuento": 0.0,
            "total": 149.9 * sum(self.carrito.values()),
        }


@pytest.fixture
def cliente(monkeypatch, tmp_path):
    estado = tmp_path / "estado.db"
    monkeypatch.setattr(api, "SesionEnVivo", SesionFalsa)
    monkeypatch.setattr(
        api, "dar_de_alta", lambda n, a, f: dar_de_alta(n, a, f, estado)
    )
    monkeypatch.setattr(api, "reiniciar_demo", lambda: {"clientes_borrados": 0})
    monkeypatch.setattr(api, "skus_de_contacto", lambda cliente, fecha: [])
    api.sesiones.clear()
    with TestClient(api.app) as c:
        c.estado = estado
        yield c
    api.sesiones.clear()


def iniciar_nuevo(cliente, nombre="Lucía", modo="nuevo"):
    return cliente.post(
        "/api/en-vivo/iniciar",
        json={"modo": modo, "nombre": nombre, "acepta_contacto": True},
    )


def test_un_cliente_nuevo_se_registra_y_recibe_el_saludo_por_su_nombre(cliente):
    r = iniciar_nuevo(cliente)
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["cliente"] == {"id": "DEMO-0001", "nombre": "Lucía", "nuevo": True}
    assert "Lucía" in cuerpo["texto"]
    assert cuerpo["aviso_verificacion"] is False
    assert es_cliente_nuevo("DEMO-0001", cliente.estado)


def test_el_nombre_es_obligatorio(cliente):
    for nombre in (None, "", "  "):
        r = iniciar_nuevo(cliente, nombre)
        assert r.status_code == 422 and "obligatorio" in r.json()["detail"]
    assert not es_cliente_nuevo("DEMO-0001", cliente.estado)


def test_no_me_acuerdo_se_trata_como_nuevo_con_aviso(cliente):
    r = iniciar_nuevo(cliente, modo="no_recuerdo")
    assert r.status_code == 200
    assert (
        r.json()["cliente"]["nuevo"] is True and r.json()["aviso_verificacion"] is True
    )


def test_un_cliente_existente_entra_con_su_numero(cliente):
    r = cliente.post(
        "/api/en-vivo/iniciar", json={"modo": "existente", "cliente_id": " c9001 "}
    )
    assert r.status_code == 200
    assert (
        r.json()["cliente"]["id"] == "C9001" and r.json()["cliente"]["nuevo"] is False
    )


def test_un_numero_que_no_existe_se_informa_y_no_abre_nada(cliente):
    r = cliente.post(
        "/api/en-vivo/iniciar", json={"modo": "existente", "cliente_id": "C0000X"}
    )
    assert r.status_code == 404 and "No encontramos" in r.json()["detail"]
    assert api.sesiones == {}


def test_una_fecha_mal_escrita_se_rechaza(cliente):
    r = cliente.post(
        "/api/en-vivo/iniciar",
        json={"modo": "nuevo", "nombre": "Ana", "fecha": "16/11/2026"},
    )
    assert r.status_code == 422


def test_la_respuesta_separa_lo_que_ve_el_cliente_de_lo_tecnico(cliente):
    sesion_id = iniciar_nuevo(cliente).json()["sesion_id"]
    r = cliente.post(f"/api/en-vivo/{sesion_id}/mensaje", json={"texto": "agregar"})
    cuerpo = r.json()
    assert cuerpo["tarjetas"] and set(cuerpo["tarjetas"][0]) == {
        "tipo",
        "descripcion",
        "marca",
        "precio",
        "en_stock",
    }
    assert "S1001" not in str(cuerpo["tarjetas"]) and "Regla" not in cuerpo["texto"]
    assert cuerpo["tecnico"]["propuestas"] == [{"tipo": "reposicion", "sku": "S1001"}]
    assert cuerpo["tecnico"]["reglas_citadas"]
    assert cuerpo["carrito"]["subtotal"] == pytest.approx(149.9)


def test_el_mensaje_no_puede_ser_vacio_ni_larguisimo(cliente):
    sesion_id = iniciar_nuevo(cliente).json()["sesion_id"]
    for texto in ("", "x" * 501):
        assert (
            cliente.post(
                f"/api/en-vivo/{sesion_id}/mensaje", json={"texto": texto}
            ).status_code
            == 422
        )


def test_una_conversacion_que_no_existe_da_404(cliente):
    assert (
        cliente.post("/api/en-vivo/nada/mensaje", json={"texto": "hola"}).status_code
        == 404
    )
    assert cliente.get("/api/en-vivo/nada/carrito").status_code == 404
    assert cliente.post("/api/en-vivo/nada/comprar").status_code == 404


def test_si_el_modelo_falla_la_sesion_sigue_y_el_error_no_muestra_detalles(cliente):
    sesion_id = iniciar_nuevo(cliente).json()["sesion_id"]
    r = cliente.post(f"/api/en-vivo/{sesion_id}/mensaje", json={"texto": "romper"})
    assert r.status_code == 502 and "falló el modelo" not in r.text
    assert (
        cliente.post(
            f"/api/en-vivo/{sesion_id}/mensaje", json={"texto": "hola"}
        ).status_code
        == 200
    )


def test_comprar_con_el_carrito_vacio_es_un_conflicto(cliente):
    sesion_id = iniciar_nuevo(cliente).json()["sesion_id"]
    r = cliente.post(f"/api/en-vivo/{sesion_id}/comprar")
    assert r.status_code == 409 and "vacío" in r.json()["detail"]
    assert sesion_id in api.sesiones


def test_comprar_devuelve_el_resumen_y_cierra_la_conversacion(cliente):
    sesion_id = iniciar_nuevo(cliente).json()["sesion_id"]
    cliente.post(f"/api/en-vivo/{sesion_id}/mensaje", json={"texto": "agregar"})
    r = cliente.post(f"/api/en-vivo/{sesion_id}/comprar")
    assert r.status_code == 200
    assert r.json()["pedido"].startswith("PED-") and r.json()["simulada"] is True
    assert sesion_id not in api.sesiones
    assert (
        cliente.post(
            f"/api/en-vivo/{sesion_id}/mensaje", json={"texto": "hola"}
        ).status_code
        == 404
    )


def test_terminar_cierra_la_conversacion(cliente):
    sesion_id = iniciar_nuevo(cliente).json()["sesion_id"]
    assert cliente.delete(f"/api/en-vivo/{sesion_id}").json() == {"cerrada": True}
    assert api.sesiones == {}


def test_dos_personas_a_la_vez_no_se_mezclan(cliente):
    a = iniciar_nuevo(cliente, "Ana").json()
    b = iniciar_nuevo(cliente, "Beto").json()
    assert a["cliente"]["id"] != b["cliente"]["id"]
    cliente.post(f"/api/en-vivo/{a['sesion_id']}/mensaje", json={"texto": "agregar"})
    assert cliente.get(f"/api/en-vivo/{a['sesion_id']}/carrito").json()["lineas"]
    assert cliente.get(f"/api/en-vivo/{b['sesion_id']}/carrito").json()["lineas"] == []


def test_reiniciar_cierra_las_conversaciones_abiertas(cliente):
    iniciar_nuevo(cliente)
    assert cliente.post("/api/demo/reiniciar").json() == {"clientes_borrados": 0}
    assert api.sesiones == {}
