import src.descuentos as descuentos
from src.descuentos import descuento_para, rechazo_de_descuento

PARAMS = {
    "descuento_maximo_por_segmento": {"oro": 15, "plata": 10, "bronce": 5},
    "descuento_primera_compra": {"porcentaje": 10},
}
# S1001: shampoo (se puede). S1174: loratadina, medicamento de venta libre. S1153: leche infantil.


def como_nuevo(monkeypatch, cupon=True):
    monkeypatch.setattr(descuentos, "es_cliente_nuevo", lambda cliente: True)
    monkeypatch.setattr(descuentos, "cupon_disponible", lambda cliente: cupon)


def test_un_cliente_nuevo_tiene_el_porcentaje_de_primera_compra(monkeypatch):
    como_nuevo(monkeypatch)
    assert descuento_para("DEMO-0001", "S1001", PARAMS) == {
        "permitido": True,
        "maximo_pct": 10,
        "motivo": None,
    }


def test_un_cliente_nuevo_tampoco_tiene_descuento_en_medicamentos_ni_leches(
    monkeypatch,
):
    como_nuevo(monkeypatch)
    for sku in ("S1174", "S1153"):
        info = descuento_para("DEMO-0001", sku, PARAMS)
        assert info["permitido"] is False
        assert "no hay cupones" in info["motivo"]


def test_con_el_cupon_gastado_ya_no_hay_descuento(monkeypatch):
    como_nuevo(monkeypatch, cupon=False)
    info = descuento_para("DEMO-0001", "S1001", PARAMS)
    assert info["permitido"] is False
    assert "ya se usó" in info["motivo"]
    assert rechazo_de_descuento(info, 10) == info["motivo"]


def test_el_tope_del_cliente_nuevo_lo_pone_el_codigo(monkeypatch):
    como_nuevo(monkeypatch)
    info = descuento_para("DEMO-0001", "S1001", PARAMS)
    assert rechazo_de_descuento(info, 10) is None
    assert "máximo de descuento" in rechazo_de_descuento(info, 50)


def test_un_cliente_que_no_es_nuevo_sigue_con_su_segmento(monkeypatch):
    monkeypatch.setattr(descuentos, "es_cliente_nuevo", lambda cliente: False)
    monkeypatch.setattr(descuentos, "segmento_de", lambda cliente: "oro")
    assert descuento_para("C9009", "S1001", PARAMS)["maximo_pct"] == 15
