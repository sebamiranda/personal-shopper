# Personal shopper · Farmacias Ceibo

Asistente que le escribe a cada cliente cuando se le está por terminar un producto que compra seguido, le propone reponerlo y lo acompaña hasta el carrito, respetando las reglas de una farmacia. Corre con la API de Anthropic y Claude Haiku 5.5.

> Proyecto final de un bootcamp de agentes con el SDK de Anthropic. Farmacias Ceibo es una cadena ficticia y los datos son de práctica.

## La idea central

**El código decide, el modelo conversa y los controles hacen cumplir lo que no puede depender del modelo.**

- El **código** calcula a quién contactar cada día (ciclo de recompra, ventana, límites) y qué candidatos hay para sustituir o complementar un producto.
- Un agente **conversador** es el único que habla con el cliente y toca el carrito y la memoria.
- Un **buscador** (solo lectura) elige entre los candidatos del código, y un **revisor** (sin tools) audita cada turno.
- **Hooks** de código frenan lo prohibido antes de cada tool y verifican el carrito al cerrar.

## Cómo funciona una conversación

```mermaid
flowchart TD
    A["1. Código: calcula a quién escribirle"] --> B["2. Conversador: abre y propone reponer"]
    B --> C["3. Cliente responde"]
    C --> D["4. Conversador: consulta datos y pide acciones"]
    D <--> S["Buscador: solo lee y elige candidatos"]
    D --> E["5. Hooks: validan cada acción"]
    E --> F["6. Carrito y memoria: cambian solo si pasa el hook"]
    F --> G["7. Revisor: audita el turno y corrige si falla"]
    G --> C
```

El carrito solo se toca después de un «sí» explícito, nunca con medicamentos bajo receta, y lo que no corresponde se deriva al farmacéutico. La memoria (preferencias, bajas) vive fuera del modelo y vale para las conversaciones siguientes.

## Resultados

- Contactos: 989 en los 12 días (5 al 16 de octubre de 2026), verificados a mano en clientes puntuales.
- Conversaciones de la demo (13): 13 acierto de acción y de recomendación].
- Costo por conversación: del orden de $0,005 a $0,007. Tiempo: 2 a 5 s.

Las 13 conversaciones de la demo se eligieron por ser ilustrativas: no son una medición de generalización.

## Cómo correrlo

Requisitos: Python [ 3.15.0] y una API key de Anthropic.

```bash
python -m venv .venv
source .venv/bin/activate        # en Windows (Git Bash): source .venv/Scripts/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY="tu_clave"
```

**Datos.** Este repo no incluye el material del curso. Hay que colocar los CSV (`catalogo`, `clientes`, `contactos`, `lineas`, `stock`, `tickets`) en `datos/` y `conversaciones.json` en `conversaciones/`.

```bash
python src/db.py cargar                   # crea datos/ceibo.db desde los CSV
python -m src.salida                      # calcula los contactos de los 12 días
python -m src.correr                      # corre las 30 conversaciones
python -m src.correr --solo V01,V02       # solo algunas
python -m src.correr --sin-apartadas      # deja afuera las apartadas
python -m uvicorn src.api:app --port 8000 # chat en vivo y paneles en http://localhost:8000
python -m pytest                          # tests (usan la base real: antes, `cargar`)
```

Evaluador: python -m evaluador.evaluar .

## Decisiones principales

| Decisión                                | Por qué                                                              |
| --------------------------------------- | -------------------------------------------------------------------- |
| Ciclo, contactos y candidatos en código | Es determinista y testeable; un modelo barato se equivoca con fechas |
| Un solo agente escribe                  | Una sola fuente de verdad para carrito y memoria                     |
| Loop propio en vez de un tool runner    | Permite hooks antes y después de cada tool                           |
| Hooks de código                         | Bajo receta, stock y preferencias no pueden depender del prompt      |
| Revisor sin tools                       | Detecta cuando el texto afirma algo que no se hizo                   |
| Memoria en `estado.db`                  | Persiste entre conversaciones y es auditable                         |
| Sin Batch API                           | Cada turno depende del cliente y de las tools                        |

Las 25 decisiones, con su porqué y las alternativas descartadas, están en [docs/decisiones.md](docs/decisiones.md).

## Estructura

```
src/          lógica del sistema: contactos, agente, servidor MCP, hooks, revisor, buscador, API
reglas/       parametros.yaml y reglas de la casa (se sirven al agente como prompt)
evaluador/    casos anotados a mano y comparación contra lo que hizo el agente
front/        chat del cliente, vista del farmacéutico y paneles de administración
tests/        tests de cada pieza
docs/         decisiones de diseño
```

`salida_agente.json` y `salida_conversacion.json` son ejemplos de salida de los primeros módulos.

## Limitaciones

- El «sí» explícito del cliente no lo puede verificar el código: lo cubre el revisor, que es otro modelo. No es una garantía formal.
- El chat en vivo guarda las sesiones en memoria y no tiene autenticación: es una demo.

Próximos pasos: autenticación real, concurrencia robusta en el chat, evaluación continua, monitoreo de costo y revisión de las reglas de derivación con un farmacéutico.
