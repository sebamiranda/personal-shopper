"""API del chat en vivo (FastAPI). Una sesión por persona; el estado vive en memoria.

    python -m uvicorn src.api:app --port 8000

Si hay una carpeta front/ con un index.html, se sirve en la raíz.
"""

import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

# from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.clientes_nuevos import (
    buscar_existente,
    dar_de_alta,
    normalizar_id,
    reiniciar_demo,
)
from src.charlas import router as charlas_router
from src.db import producto
from src.en_vivo import ESTADISTICAS, SesionActiva, SesionEnVivo, skus_de_contacto
from src.metricas import router as metricas_router
from src.negocio import router as negocio_router
from src.seguridad import (
    COOKIE_ACCESO,
    ID_CLIENTE_PUBLICO,
    PAGINA_PUBLICA,
    Acceso,
    decidir,
    es_local,
    limites_desde_entorno,
    motivo_de_tope_al_iniciar,
    motivo_de_tope_al_responder,
    pin_desde_entorno,
)

RAIZ = Path(__file__).resolve().parent.parent
INACTIVIDAD_SEGUNDOS = 30 * 60
log = logging.getLogger("personal_shopper")

sesiones = (
    {}
)  # sesion_id -> {"activa": SesionActiva, "cliente": {...}, "mensajes": int}
LIMITES = limites_desde_entorno()
ACCESO = Acceso(
    pin_desde_entorno()
)  # con DEMO_PIN, entrar a todas las pantallas desde afuera


async def _cerrar_todas():
    for datos in list(sesiones.values()):
        await datos["activa"].cerrar()
    sesiones.clear()


@asynccontextmanager
async def ciclo_de_vida(app):
    yield
    await _cerrar_todas()


# Sin /docs, /redoc ni /openapi.json: no hace falta mostrarle la API a quien entra por el link
app = FastAPI(
    title="Personal shopper · chat en vivo",
    lifespan=ciclo_de_vida,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def control_de_acceso(request: Request, call_next):
    """Desde afuera (túnel) solo se llega al chat del cliente, salvo con el PIN de acceso."""
    local = es_local(
        request.headers.get("host"),
        request.client.host if request.client else None,
        request.headers,
    )
    con_pin = ACCESO.cookie_valida(request.cookies.get(COOKIE_ACCESO))
    privilegiado = local or con_pin
    request.state.externa = not privilegiado
    accion = decidir(request.url.path, request.method, privilegiado)
    if accion == "redirigir":
        return RedirectResponse(PAGINA_PUBLICA)
    if accion == "negar":
        return JSONResponse({"detail": "No encontrado."}, status_code=404)
    return await call_next(request)


def _externa(request):
    """True si la petición vino de afuera; si no se sabe, se la trata como externa."""
    return getattr(request.state, "externa", True)


PAGINA_ACCESO = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Farmacias Ceibo · Acceso</title>
<style>body{margin:0;font:15px/1.45 Inter,system-ui,sans-serif;background:#F6F4EF;color:#1B1B1A;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
form{background:#fff;border:1px solid #E4E0D6;border-radius:16px;padding:28px;width:100%;max-width:360px;display:flex;flex-direction:column;gap:14px}
h1{margin:0;font-size:20px}input,button{font:inherit;min-height:44px;border-radius:10px;padding:0 14px}
input{border:1px solid #C9C4B6}button{background:#0F766E;border:1px solid #0F766E;color:#fff;font-weight:600;cursor:pointer}
#e{color:#9B1C1C;display:none}</style></head><body>
<form id="f"><h1>Acceso del equipo</h1><input id="p" type="password" placeholder="PIN" autocomplete="off" autofocus>
<div id="e" role="alert"></div><button type="submit">Entrar</button></form>
<script>
document.getElementById('f').onsubmit = async e => {
  e.preventDefault();
  const err = document.getElementById('e'); err.style.display = 'none';
  const r = await fetch('/acceso', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: document.getElementById('p').value})});
  if (r.ok) { location.href = '/'; return; }
  let d = null; try { d = await r.json(); } catch (x) {}
  err.textContent = (d && d.detail) || 'No se pudo entrar.'; err.style.display = 'block';
};
</script></body></html>"""


class Acceder(BaseModel):
    pin: str = Field(max_length=100)


def _quien(request):
    """Quién intenta entrar: la IP que informa el túnel y, si no hay túnel, la de la conexión."""
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "?"
    )


@app.get("/acceso")
async def pagina_de_acceso():
    if not ACCESO.activo:
        raise HTTPException(404, "No encontrado.")
    return HTMLResponse(PAGINA_ACCESO)


@app.post("/acceso")
async def acceder(cuerpo: Acceder, request: Request):
    if not ACCESO.activo:
        raise HTTPException(404, "No encontrado.")
    quien = _quien(request)
    if ACCESO.bloqueado(quien):
        raise HTTPException(429, "Demasiados intentos. Esperá unos minutos.")
    cookie = ACCESO.verificar(cuerpo.pin, quien)
    if cookie is None:
        raise HTTPException(401, "PIN incorrecto.")
    respuesta = JSONResponse({"ok": True})
    seguro = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https"
    )
    respuesta.set_cookie(
        COOKIE_ACCESO,
        cookie,
        httponly=True,
        samesite="lax",
        secure=seguro,
        max_age=8 * 3600,
    )
    return respuesta


class Entrada(BaseModel):
    modo: Literal["existente", "nuevo", "no_recuerdo"]
    cliente_id: str | None = None
    nombre: str | None = None
    acepta_contacto: bool = False
    fecha: str | None = None  # AAAA-MM-DD; por defecto, hoy


class Mensaje(BaseModel):
    texto: str = Field(min_length=1, max_length=500)


def _tarjetas(turno):
    """Los productos que propuso el agente, con lo que ve el cliente (sin códigos)."""
    tarjetas = []
    for propuesta in turno.propuestas:
        datos = producto(propuesta.sku)
        if datos:
            tarjetas.append(
                {
                    "tipo": propuesta.tipo,
                    "descripcion": datos["descripcion"],
                    "marca": datos["marca"],
                    "precio": datos["precio"],
                    "en_stock": datos["stock"] > 0,
                }
            )
    return tarjetas


def _tecnico(turno):
    """Todo lo técnico del turno, aparte: el front lo muestra solo si se despliega."""
    return {
        "turno": turno.turno,
        "propuestas": [p.model_dump() for p in turno.propuestas],
        "acciones": [a.model_dump(exclude_none=True) for a in turno.acciones],
        "bloqueadas": [b.model_dump() for b in turno.bloqueadas],
        "reglas_citadas": turno.reglas_citadas,
        "revisiones": turno.revisiones,
        "alertas": turno.alertas,
        "uso": {
            k: turno.uso.get(k)
            for k in (
                "llamadas",
                "segundos",
                "entrada",
                "salida",
                "cache_lectura",
                "costo_usd",
            )
        },
    }


def _respuesta(datos, turno, externa=True):
    ESTADISTICAS["turnos"] += 1
    ESTADISTICAS["costo_usd"] = round(
        ESTADISTICAS["costo_usd"] + turno.uso.get("costo_usd", 0), 6
    )
    sesion = datos["activa"].sesion
    return {
        "texto": turno.texto,
        "tarjetas": _tarjetas(turno),
        "carrito": sesion.carrito_detallado(),
        # lo técnico (reglas, bloqueos, costos) no sale al navegador de quien entra por el link
        "tecnico": None if externa else _tecnico(turno),
    }


async def _sesion(sesion_id):
    datos = sesiones.get(sesion_id)
    if datos is None:
        raise HTTPException(404, "La conversación no existe o ya terminó.")
    return datos


async def _pedir(datos, nombre, *args):
    """Pide algo a la sesión: los errores de regla (ValueError) son del cliente; el resto, del servidor."""
    try:
        return await datos["activa"].pedir(nombre, *args)
    except ValueError as error:
        raise HTTPException(409, str(error))
    except Exception:
        log.exception("Falló %s en la sesión", nombre)
        raise HTTPException(
            502, "No pudimos responder ahora. Probá de nuevo en un momento."
        )


async def _cerrar_inactivas():
    ahora = time.monotonic()
    for sesion_id, datos in list(sesiones.items()):
        if ahora - datos["activa"].ultimo_uso > INACTIVIDAD_SEGUNDOS:
            sesiones.pop(sesion_id, None)
            await datos["activa"].cerrar()


@app.post("/api/en-vivo/iniciar")
async def iniciar(entrada: Entrada, request: Request):
    externa = _externa(request)
    try:
        fecha = (
            date.fromisoformat(entrada.fecha).isoformat()
            if entrada.fecha
            else date.today().isoformat()
        )
    except ValueError:
        raise HTTPException(422, "La fecha tiene que ser AAAA-MM-DD.")

    await _cerrar_inactivas()
    tope = motivo_de_tope_al_iniciar(LIMITES, len(sesiones), ESTADISTICAS)
    if tope:
        raise HTTPException(429, tope)

    aviso_verificacion = False
    skus = []
    if entrada.modo == "existente":
        id_pedido = normalizar_id(entrada.cliente_id)
        if externa and not ID_CLIENTE_PUBLICO.fullmatch(id_pedido):
            # desde afuera solo se entra como cliente de la demo
            raise HTTPException(404, "No encontramos ese número de cliente.")
        cliente = buscar_existente(id_pedido)
        if cliente is None:
            raise HTTPException(404, "No encontramos ese número de cliente.")
        cliente_id, nombre, nuevo = cliente["cliente_id"], cliente["nombre"], False
        skus = skus_de_contacto(cliente_id, fecha)
    else:
        try:
            cliente_id = dar_de_alta(entrada.nombre, entrada.acepta_contacto, fecha)
        except ValueError as error:
            raise HTTPException(422, str(error))
        nombre, nuevo = " ".join(entrada.nombre.split()), True
        aviso_verificacion = entrada.modo == "no_recuerdo"

    sesion = SesionEnVivo(
        cliente_id,
        fecha,
        nombre,
        nuevo,
        skus,
        f"EN_VIVO-{cliente_id}-{uuid.uuid4().hex[:4]}",
    )
    activa = SesionActiva(sesion)
    try:
        await activa.iniciar()
    except Exception:
        log.exception("No se pudo abrir la sesión")
        raise HTTPException(502, "No pudimos iniciar la conversación. Probá de nuevo.")
    datos = {
        "activa": activa,
        "cliente": {"id": cliente_id, "nombre": nombre, "nuevo": nuevo},
        "mensajes": 0,
    }
    sesion_id = uuid.uuid4().hex
    sesiones[sesion_id] = datos
    ESTADISTICAS["sesiones"] += 1
    turno = await _pedir(datos, "abrir")
    return {
        "sesion_id": sesion_id,
        "cliente": datos["cliente"],
        "aviso_verificacion": aviso_verificacion,
        **_respuesta(datos, turno, externa),
    }


@app.post("/api/en-vivo/{sesion_id}/mensaje")
async def mensaje(sesion_id: str, cuerpo: Mensaje, request: Request):
    datos = await _sesion(sesion_id)
    if datos["activa"].sesion.comprada:
        raise HTTPException(409, "La compra ya se finalizó.")
    tope = motivo_de_tope_al_responder(LIMITES, datos["mensajes"], ESTADISTICAS)
    if tope:
        raise HTTPException(429, tope)
    datos["mensajes"] += 1
    turno = await _pedir(datos, "responder", cuerpo.texto.strip())
    return _respuesta(datos, turno, _externa(request))


@app.get("/api/en-vivo/{sesion_id}/carrito")
async def carrito(sesion_id: str):
    datos = await _sesion(sesion_id)
    return datos["activa"].sesion.carrito_detallado()


@app.post("/api/en-vivo/{sesion_id}/comprar")
async def comprar(sesion_id: str):
    datos = await _sesion(sesion_id)
    resumen = await _pedir(datos, "comprar")
    sesiones.pop(sesion_id, None)
    await datos["activa"].cerrar()
    return resumen


@app.delete("/api/en-vivo/{sesion_id}")
async def terminar(sesion_id: str):
    datos = await _sesion(sesion_id)
    sesiones.pop(sesion_id, None)
    await datos["activa"].cerrar()
    return {"cerrada": True}


@app.post("/api/demo/reiniciar")
async def reiniciar(request: Request):
    """Cierra las conversaciones abiertas y borra los clientes de la demo (DEMO-xxxx) y su memoria."""
    if _externa(
        request
    ):  # además del filtro de acceso: esto solo se hace desde esta máquina
        raise HTTPException(404, "No encontrado.")
    await _cerrar_todas()
    return reiniciar_demo()


app.include_router(charlas_router)
app.include_router(metricas_router)
app.include_router(
    negocio_router
)  # va antes de servir el front: las rutas /api tienen prioridad

FRONT = RAIZ / "front"
if FRONT.exists():
    app.mount("/", StaticFiles(directory=FRONT, html=True), name="front")
