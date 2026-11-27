"""Control de acceso y topes para compartir el chat en vivo por un túnel.

El túnel (Cloudflare, ngrok) entrega las peticiones a la app como si vinieran de la propia
máquina, pero agrega encabezados de proxy y el Host trae el dominio público. Una petición es
LOCAL solo si viene de loopback, con Host de loopback y sin ningún encabezado de proxy; todo lo
demás se trata como EXTERNO (ante la duda, externo). Desde afuera solo se llega al chat del
cliente; el resto (admin, farmacéutico, charlas, reiniciar) responde 404, salvo para quien
entró con el PIN de acceso (DEMO_PIN).
"""

import hashlib
import hmac
import os
import re
import secrets
import time

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
ENCABEZADOS_DE_PROXY = (
    "cf-connecting-ip",
    "cf-ray",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
    "forwarded",
)
PAGINA_PUBLICA = "/cliente.html"
RUTA_ACCESO = "/acceso"  # el PIN para entrar a todas las pantallas desde afuera
COOKIE_ACCESO = "demo_acceso"
PIN_MINIMO = 6
PREFIJO_PUBLICO = "/api/en-vivo/"
METODOS_PUBLICOS = {"GET", "HEAD", "POST", "DELETE"}
# Desde afuera solo se puede entrar como cliente de la demo (C9001, C9002, ...)
ID_CLIENTE_PUBLICO = re.compile(r"C90\d\d")


def _nombre_de_host(host):
    host = (host or "").strip().lower()
    if host.startswith("["):  # IPv6: [::1]:8000
        return host[1 : host.find("]")] if "]" in host else host
    return host.split(":")[0]


def es_local(host_header, client_host, headers):
    """True solo si la petición viene de esta máquina y no pasó por ningún proxy o túnel."""
    if (client_host or "").lower() not in LOOPBACK:
        return False
    if _nombre_de_host(host_header) not in LOOPBACK:
        return False
    nombres = {k.lower() for k in headers.keys()}
    return not any(h in nombres for h in ENCABEZADOS_DE_PROXY)


def decidir(path, metodo, privilegiado):
    """Devuelve «permitir», «redirigir» (a la página pública) o «negar» (404).

    privilegiado: la petición viene de esta máquina o trae la cookie de acceso con PIN.
    """
    if privilegiado:
        return "permitir"
    if ".." in path or "//" in path or "\\" in path:
        return "negar"
    if metodo.upper() not in METODOS_PUBLICOS:
        return "negar"
    if path == "/":
        return "redirigir"
    if path in (PAGINA_PUBLICA, RUTA_ACCESO) or path.startswith(PREFIJO_PUBLICO):
        return "permitir"
    return "negar"


def pin_desde_entorno(env=None):
    """El PIN de DEMO_PIN; si falta o es demasiado corto (se adivina fácil), no hay acceso con PIN."""
    env = os.environ if env is None else env
    pin = (env.get("DEMO_PIN") or "").strip()
    return pin if len(pin) >= PIN_MINIMO else None


class Acceso:
    """Acceso con PIN a todas las pantallas desde afuera. Sin PIN configurado, está apagado.

    El PIN correcto da una cookie firmada con un secreto que cambia cada vez que arranca el
    servidor. Cinco PIN equivocados seguidos bloquean a esa persona unos minutos.
    """

    def __init__(self, pin, intentos_maximos=5, ventana_segundos=300):
        self.pin = pin
        self.intentos_maximos = intentos_maximos
        self.ventana = ventana_segundos
        self._secreto = secrets.token_bytes(32)
        self._fallos = {}  # quien -> [momentos de los fallos]

    @property
    def activo(self):
        return bool(self.pin)

    def token(self):
        return hmac.new(self._secreto, b"acceso-demo", hashlib.sha256).hexdigest()

    def cookie_valida(self, valor):
        return self.activo and bool(valor) and hmac.compare_digest(valor, self.token())

    def _recientes(self, quien, ahora):
        recientes = [t for t in self._fallos.get(quien, []) if ahora - t < self.ventana]
        self._fallos[quien] = recientes
        return recientes

    def bloqueado(self, quien, ahora=None):
        ahora = time.monotonic() if ahora is None else ahora
        return len(self._recientes(quien, ahora)) >= self.intentos_maximos

    def verificar(self, pin_ingresado, quien, ahora=None):
        """Devuelve la cookie si el PIN es correcto; None si no (y cuenta el fallo)."""
        ahora = time.monotonic() if ahora is None else ahora
        if not self.activo or self.bloqueado(quien, ahora):
            return None
        if hmac.compare_digest((pin_ingresado or "").encode(), self.pin.encode()):
            self._fallos.pop(quien, None)
            return self.token()
        self._recientes(quien, ahora).append(ahora)
        return None


def limites_desde_entorno(env=None):
    """Topes de la demo; se pueden cambiar con variables de entorno sin tocar el código."""
    env = os.environ if env is None else env
    return {
        "sesiones_abiertas": int(env.get("DEMO_MAX_SESIONES", 4)),
        "sesiones_totales": int(env.get("DEMO_MAX_SESIONES_TOTALES", 40)),
        "mensajes_por_sesion": int(env.get("DEMO_MAX_MENSAJES", 30)),
        "gasto_usd": float(env.get("DEMO_TOPE_GASTO_USD", 5.0)),
    }


def motivo_de_tope_al_iniciar(limites, abiertas, estadisticas):
    """Devuelve por qué no se puede abrir otra conversación, o None si se puede."""
    if estadisticas["costo_usd"] >= limites["gasto_usd"]:
        return "La demo llegó a su tope de uso. Avisale a quien te pasó el link."
    if estadisticas["sesiones"] >= limites["sesiones_totales"]:
        return "La demo llegó a su máximo de conversaciones. Avisale a quien te pasó el link."
    if abiertas >= limites["sesiones_abiertas"]:
        return "Hay muchas conversaciones abiertas en este momento. Probá de nuevo en un minuto."
    return None


def motivo_de_tope_al_responder(limites, mensajes_enviados, estadisticas):
    """Devuelve por qué no se puede procesar otro mensaje de la sesión, o None si se puede."""
    if estadisticas["costo_usd"] >= limites["gasto_usd"]:
        return "La demo llegó a su tope de uso. Avisale a quien te pasó el link."
    if mensajes_enviados >= limites["mensajes_por_sesion"]:
        return "Llegaste al máximo de mensajes de esta conversación. Podés finalizar la compra o empezar una nueva."
    return None
