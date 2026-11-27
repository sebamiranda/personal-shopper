import asyncio
import threading
import time

import pytest

from src.en_vivo import SesionActiva


class SesionFalsa:
    def __init__(self, pausa=0.5, falla_al_abrir=False):
        self.pausa, self.falla_al_abrir = pausa, falla_al_abrir
        self.cerrada, self.hilos = False, []

    async def __aenter__(self):
        if self.falla_al_abrir:
            raise RuntimeError("no abrió")
        return self

    async def __aexit__(self, *exc):
        self.cerrada = True
        return False

    async def responder(self, mensaje):
        self.hilos.append(threading.get_ident())
        time.sleep(self.pausa)  # bloqueante, como messages.parse
        return f"ok {mensaje}"

    async def fallar(self):
        raise ValueError("regla")


def correr(coro):
    return asyncio.run(coro)


def test_dos_sesiones_no_se_bloquean():
    async def caso():
        a, b = SesionActiva(SesionFalsa()), SesionActiva(SesionFalsa())
        await a.iniciar()
        await b.iniciar()
        t = time.perf_counter()
        r = await asyncio.gather(a.pedir("responder", "x"), b.pedir("responder", "y"))
        dt = time.perf_counter() - t
        await a.cerrar()
        await b.cerrar()
        return r, dt

    r, dt = correr(caso())
    assert r == ["ok x", "ok y"]
    assert dt < 0.9  # en serie serían 1,0 s


def test_el_bucle_del_servidor_sigue_libre():
    async def caso():
        a = SesionActiva(SesionFalsa(pausa=0.5))
        await a.iniciar()
        ticks = 0

        async def reloj():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.05)
                ticks += 1

        tarea = asyncio.create_task(reloj())
        await a.pedir("responder", "x")
        tarea.cancel()
        await a.cerrar()
        return ticks

    assert correr(caso()) >= 5


def test_la_sesion_corre_en_otro_hilo():
    sf = SesionFalsa(pausa=0)

    async def caso():
        a = SesionActiva(sf)
        await a.iniciar()
        await a.pedir("responder", "x")
        await a.cerrar()
        return threading.get_ident()

    principal = correr(caso())
    assert sf.hilos and sf.hilos[0] != principal


def test_un_error_llega_al_que_pidio_y_la_sesion_sigue():
    async def caso():
        a = SesionActiva(SesionFalsa(pausa=0))
        await a.iniciar()
        with pytest.raises(ValueError):
            await a.pedir("fallar")
        r = await a.pedir("responder", "x")
        await a.cerrar()
        return r

    assert correr(caso()) == "ok x"


def test_cerrar_cierra_la_sesion_y_despues_no_se_puede_pedir():
    sf = SesionFalsa(pausa=0)

    async def caso():
        a = SesionActiva(sf)
        await a.iniciar()
        await a.cerrar()
        with pytest.raises(RuntimeError):
            await a.pedir("responder", "x")

    correr(caso())
    assert sf.cerrada


def test_si_falla_al_abrir_el_error_sale_en_iniciar():
    async def caso():
        a = SesionActiva(SesionFalsa(falla_al_abrir=True))
        with pytest.raises(RuntimeError, match="no abrió"):
            await a.iniciar()

    correr(caso())


def test_un_cliente_que_cancela_no_mata_la_sesion():
    async def caso():
        a = SesionActiva(SesionFalsa(pausa=0.3))
        await a.iniciar()
        t = asyncio.create_task(a.pedir("responder", "x"))
        await asyncio.sleep(0.1)
        t.cancel()
        await asyncio.sleep(0.4)
        r = await a.pedir("responder", "y")
        await a.cerrar()
        return r

    assert correr(caso()) == "ok y"
