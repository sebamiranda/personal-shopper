"""Chat en vivo: una persona escribe libremente y el agente responde.

SesionEnVivo hereda de Sesion (agente.py) y agrega lo propio del chat en vivo: la apertura
cuando no hay un producto por terminar, el descuento de primera compra, el detalle del carrito
con su subtotal y la compra simulada. SesionActiva la corre en su propia tarea.
"""

import asyncio
import concurrent.futures
import json
import sys
import threading
import time
import uuid
from pathlib import Path

from src.agente import Sesion
from src.clientes_nuevos import usar_cupon
from src.contactos import cargar_parametros
from src.db import producto
from src.descuentos import descuento_para
from src.medidor import sumar_resumenes
from src.turnos import accion_de

# Lo que va gastando el chat en vivo desde que arrancó el servidor (lo muestra el panel de administración)
ESTADISTICAS = {"sesiones": 0, "turnos": 0, "costo_usd": 0.0}

# Cada conversación en vivo se guarda acá, con el mismo formato que las corridas
DIR_EN_VIVO = Path(__file__).resolve().parent.parent / "salida" / "en_vivo"
RUTA_CONTACTOS = Path(__file__).resolve().parent.parent / "salida" / "contactos.json"

RUTA_REGLAS_EN_VIVO = (
    Path(__file__).resolve().parent.parent / "reglas" / "reglas_en_vivo.md"
)

# Cómo hablar en el chat en vivo. Las reglas propias del chat (cliente nuevo, conversación iniciada
# por el cliente) están en reglas/reglas_en_vivo.md y se suman solo acá: en las reglas de la casa
# confunden al agente en las conversaciones de reposición.
INSTRUCCIONES_EN_VIVO = (
    "Si el sistema te dice que es un cliente nuevo, avisale del descuento una sola vez, al "
    "saludarlo; no lo apliques vos ni lo repitas. "
    "Cuando el cliente quiera terminar, decile que puede finalizar con el botón Comprar de su "
    "carrito. "
    "No muestres nunca códigos de producto, reglas ni datos técnicos: hablá como una persona de "
    "la farmacia."
)


def skus_de_contacto(cliente_id, fecha, ruta=RUTA_CONTACTOS):
    """Los productos del contacto de ese cliente en esa fecha; [] si no tuvo contacto ese día."""
    try:
        contactos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    for contacto in contactos:
        if contacto["cliente_id"] == cliente_id and contacto["fecha"] == fecha:
            return contacto["skus"]
    return []


def detallar_carrito(carrito, descuentos, buscar=producto):
    """El carrito con precios: una línea por producto, el subtotal, el descuento y el total.

    carrito: {sku: cantidad}. descuentos: {sku: porcentaje}. El subtotal es antes de descuentos.
    """
    lineas, subtotal, ahorro_total = [], 0.0, 0.0
    for sku, cantidad in carrito.items():
        datos = buscar(sku)
        bruto = datos["precio"] * cantidad
        porcentaje = descuentos.get(sku, 0)
        ahorro = round(bruto * porcentaje / 100, 2)
        lineas.append(
            {
                "sku": sku,
                "descripcion": datos["descripcion"],
                "marca": datos["marca"],
                "cantidad": cantidad,
                "precio_unitario": datos["precio"],
                "descuento_pct": porcentaje,
                "total": round(bruto - ahorro, 2),
            }
        )
        subtotal += bruto
        ahorro_total += ahorro
    return {
        "lineas": lineas,
        "subtotal": round(subtotal, 2),
        "descuento": round(ahorro_total, 2),
        "total": round(subtotal - ahorro_total, 2),
    }


class SesionEnVivo(Sesion):
    """Una conversación en vivo con un cliente existente o nuevo (nuevo=True)."""

    def __init__(
        self,
        cliente_id,
        fecha,
        nombre,
        nuevo,
        skus=None,
        conversacion_id=None,
        modelo=None,
    ):
        super().__init__(
            cliente_id,
            fecha,
            skus or [],
            conversacion_id or f"EN_VIVO-{cliente_id}",
            modelo,
        )
        self.nombre = nombre
        self.nuevo = nuevo
        self.descuentos = {}  # sku -> porcentaje aplicado
        self.comprada = False
        self.compra = None  # el resumen de la compra, cuando se finaliza

    async def __aenter__(self):
        await super().__aenter__()
        reglas = RUTA_REGLAS_EN_VIVO.read_text(encoding="utf-8")
        self.sistema += f"\n\n# Conversación en vivo\n{reglas}\n{INSTRUCCIONES_EN_VIVO}"
        return self

    def _apertura_entrante(self):
        quien = f"El cliente se llama {self.nombre}."
        if self.nuevo:
            porcentaje = cargar_parametros()["descuento_primera_compra"]["porcentaje"]
            quien += (
                f" Es un cliente nuevo: tiene un {porcentaje} % de descuento en su primera "
                "compra."
            )
        else:
            quien += " Ya es cliente."
        return (
            f"{quien} Escribió por su cuenta y no hay productos por terminar. Abrí la "
            "conversación saludándolo por su nombre y preguntándole qué necesita."
        )

    async def abrir(self):
        """Con un contacto de reposición ese día abre como siempre; si no, abre el chat entrante."""
        if self.skus:
            turno = await super().abrir()
        else:
            turno = await self._turno(
                self._apertura_entrante(),
                "(el asistente abre la conversación)",
                mensaje_cliente=None,
            )
        self.guardar()
        return turno

    def guardar(self):
        """Deja la conversación en salida/en_vivo/ con el formato de las corridas, así el farmacéutico,
        las charlas guardadas y el panel de negocio la ven en el momento."""
        resultado = {
            "conversacion_id": self.conversacion_id,
            "cliente_id": self.cliente_id,
            "nombre": self.nombre,
            "origen": "en_vivo",
            "nuevo": self.nuevo,
            "fecha": self.fecha,
            "skus": self.skus,
            "turnos": [t.model_dump() for t in self.turnos],
            "uso": sumar_resumenes([t.uso for t in self.turnos]),
            "segundos_reales": round(
                sum((t.uso or {}).get("segundos", 0) for t in self.turnos), 2
            ),
            "compra": self.compra,
        }
        try:
            carpeta = Path(DIR_EN_VIVO) / "conversaciones"
            carpeta.mkdir(parents=True, exist_ok=True)
            destino = carpeta / f"{self.conversacion_id}.json"
            temporal = destino.with_suffix(".tmp")
            temporal.write_text(
                json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporal.replace(destino)
        except OSError:  # no poder guardar no tiene que cortar la conversación
            pass

    async def responder(self, mensaje):
        turno = await super().responder(mensaje)
        self._llevar_descuentos(turno)
        await self._cupon_automatico(turno)
        self.guardar()
        return turno

    def _llevar_descuentos(self, turno):
        for accion in turno.acciones:
            if accion.accion == "aplicar_descuento":
                self.descuentos[accion.sku] = int(float(accion.valor))
            elif accion.accion == "quitar_del_carrito":
                self.descuentos.pop(accion.sku, None)

    async def _cupon_automatico(self, turno):
        """El descuento de primera compra lo aplica el código a cada producto del carrito, no el modelo."""
        if not self.nuevo:
            return
        params = cargar_parametros()
        for sku in list(self.carrito):
            if sku in self.descuentos:
                continue
            info = descuento_para(self.cliente_id, sku, params)
            if not info["permitido"]:
                continue
            porcentaje = info["maximo_pct"]
            resultado = await self.mcp_client.call_tool(
                "aplicar_descuento", {"sku": sku, "porcentaje": porcentaje}
            )
            if getattr(resultado, "is_error", False):
                continue
            self.descuentos[sku] = porcentaje
            turno.acciones.append(
                accion_de("aplicar_descuento", {"sku": sku, "porcentaje": porcentaje})
            )

    def carrito_detallado(self):
        return detallar_carrito(self.carrito, self.descuentos)

    async def comprar(self):
        """Finaliza la compra (simulada): corre el hook de cierre y, si todo está en regla, la da por hecha."""
        if self.comprada:
            raise ValueError("La compra ya se finalizó.")
        if not self.carrito:
            raise ValueError("Tu carrito está vacío.")
        if self.verificar_cierre():  # las alertas quedan en el último turno
            raise ValueError(
                "No pudimos finalizar la compra. Consultá con el farmacéutico."
            )
        resumen = self.carrito_detallado()
        if self.nuevo and self.descuentos:
            usar_cupon(self.cliente_id)
        self.comprada = True
        self.compra = {
            "pedido": f"PED-{uuid.uuid4().hex[:6].upper()}",
            "simulada": True,
            **resumen,
        }
        self.guardar()
        return self.compra


class SesionActiva:
    """Corre una sesión en su propio hilo, con su propio bucle de eventos.

    La llamada al modelo (messages.parse) es síncrona y bloquea el bucle donde corre. Si todas
    las sesiones compartieran el bucle del servidor, una persona frenaría a las demás: por eso
    cada sesión tiene el suyo. El cliente MCP (stdio) se abre y se cierra en ese mismo bucle y
    cada pedido HTTP, que llega desde el bucle del servidor, se pasa al hilo de la sesión: la
    sesión atiende los pedidos de a uno, por una cola.
    """

    def __init__(self, sesion):
        self.sesion = sesion
        self.ultimo_uso = time.monotonic()
        self._hilo = None
        self._bucle = None
        self._cola = None  # se crea dentro del bucle de la sesión

    async def iniciar(self):
        listo = concurrent.futures.Future()
        self._hilo = threading.Thread(
            target=self._correr_hilo, args=(listo,), daemon=True, name="sesion-en-vivo"
        )
        self._hilo.start()
        await asyncio.wrap_future(
            listo
        )  # si abrir el servidor MCP falla, el error sale acá

    def _correr_hilo(self, listo):
        # En Windows los subprocesos (el servidor MCP) necesitan el bucle Proactor
        bucle = (
            asyncio.ProactorEventLoop()
            if sys.platform == "win32"
            else asyncio.new_event_loop()
        )
        self._bucle = bucle
        asyncio.set_event_loop(bucle)
        try:
            bucle.run_until_complete(self._correr(listo))
        finally:
            try:
                bucle.run_until_complete(bucle.shutdown_asyncgens())
            finally:
                bucle.close()

    async def _correr(self, listo):
        self._cola = asyncio.Queue()
        try:
            async with self.sesion:
                listo.set_result(None)
                while True:
                    nombre, args, futuro = await self._cola.get()
                    if futuro.cancelled():  # el cliente se fue mientras esperaba
                        continue
                    if nombre == "cerrar":
                        futuro.set_result(None)
                        break
                    try:
                        resultado = await getattr(self.sesion, nombre)(*args)
                    except Exception as error:  # el pedido falla; la sesión sigue
                        if not futuro.cancelled():
                            futuro.set_exception(error)
                    else:
                        if not futuro.cancelled():
                            futuro.set_result(resultado)
        except Exception as error:
            if not listo.done():
                listo.set_exception(error)
        finally:
            while (
                not self._cola.empty()
            ):  # nadie queda esperando una respuesta que no va a llegar
                _, _, futuro = self._cola.get_nowait()
                if not futuro.done():
                    futuro.set_exception(RuntimeError("La sesión se cerró."))

    async def _atender(self, nombre, args):
        """Corre en el bucle de la sesión: deja el pedido en la cola y espera su resultado."""
        futuro = asyncio.get_running_loop().create_future()
        await self._cola.put((nombre, args, futuro))
        return await futuro

    async def pedir(self, nombre, *args):
        if self._hilo is None or not self._hilo.is_alive():
            raise RuntimeError("La sesión se cerró.")
        self.ultimo_uso = time.monotonic()
        pedido = asyncio.run_coroutine_threadsafe(
            self._atender(nombre, args), self._bucle
        )
        return await asyncio.wrap_future(pedido)

    async def cerrar(self):
        if self._hilo is not None and self._hilo.is_alive():
            try:
                await self.pedir("cerrar")
            except RuntimeError:  # ya se estaba cerrando
                pass
            await asyncio.get_running_loop().run_in_executor(None, self._hilo.join, 15)
