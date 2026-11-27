from anthropic import Anthropic

from src.turnos import SalidaAgente

client = Anthropic()

respuesta = client.messages.parse(
    model="claude-haiku-5-5",
    max_tokens=4000,
    system="Sos un asistente de una farmacia. Respondé en español.",
    messages=[{"role": "user", "content": "Hola, ¿me ayudás a reponer un producto?"}],
    output_format=SalidaAgente,
)
print("stop_reason:", respuesta.stop_reason)
print("salida:", respuesta.parsed_output)
print("uso:", respuesta.usage)
