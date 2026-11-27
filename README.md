# Personal shopper · Farmacias Ceibo

Asistente que le escribe a cada cliente cuando se le está por terminar un producto que compra seguido, le propone reponerlo y lo acompaña hasta el carrito, respetando las reglas de una farmacia. Corre con la API de Anthropic y Claude Haiku 5.5.

## Cómo correrlo

- `python src/db.py cargar` crea `datos/ceibo.db` desde los CSV (con índices).
- `python src/db.py cliente C0001 [--excel]` muestra el historial de un cliente por producto y fecha.
- `python -m src.salida` calcula los 12 días y escribe `salida/contactos.json`
- `python -m pytest` corre los tests (usan la base real, hay que haber corrido `cargar`).

## Decisiones de diseño

### 1. El código calcula, el modelo conversa

El ciclo de recompra, a quién contactar cada día y los candidatos de sustitutos y complementos los calcula código determinista. El agente solo conversa y elige entre esos candidatos.
**Por qué:** Haiku es rápido y barato, pero lo que el modelo no resuelve solo lo tiene que resolver el diseño. Además, el código es reproducible y se puede testear; el modelo no.

### 2. SQLite como base de consulta

Los CSV se cargan a `datos/ceibo.db` y una vista (`historial`) une tickets, líneas y catálogo.
**Por qué:** SQLite viene con Python, es un solo archivo y se consulta con SQL.

### 3. Estructura del proyecto

Una carpeta por responsabilidad: `datos/`, `reglas/`, `conversaciones/`, `src/`, `evaluador/`, `tests/`.
**Por qué:** separa lo que calcula el código (contactos, candidatos) de lo que ejecuta el agente (servidor MCP, hooks, loop), para poder testear cada pieza por separado.

### 4. Redondeo de la próxima compra: la mitad va hacia abajo

La próxima compra es `última compra + ciclo × unidades de la última`, y el redondeo al día se aplica **al final, sobre la fecha**, no sobre el ciclo. Cuando el resultado cae justo en la mitad (por ejemplo 12,5 días), se redondea hacia abajo.
**Por qué:** redondear el ciclo antes acumula el error con cada unidad (con 2 unidades, la fecha se corre 1 día; con 4, 2 días). Y en reposición es mejor avisar un día antes que un día después: un aviso tardío puede llegar cuando el cliente ya compró en otro lado. `round()` de Python no sirve para esto porque redondea la mitad al par (12,5 → 12 pero 13,5 → 14), así que se implementa con una función propia y se testea en los límites.

### 5. El historial de contactos solo cuenta para el limite

`contactos.csv` se usa únicamente para el límite de 3 contactos en 30 días (contar filas por cliente). La regla «una sola vez por ciclo» se controla con los contactos que genere este sistema desde el 5/10, guardados con su SKU.
**Por qué:** las filas del historial traen cliente y fecha pero no producto.
**Costo asumido:** en los primeros días se podría avisar por un producto que ya se avisó antes del 5/10, sin que quede registro.

## Pendiente de decidir

- **Filas repetidas el mismo día.** Algunos clientes (por ejemplo C0021 el 29/9) tienen dos filas con la misma fecha en el historial. Definir si cuentan como dos contactos para el límite o como uno solo.

### 6. Un cliente que no figura en la base no se contacta

`acepta_contacto(cliente_id)` devuelve `False` si el cliente no existe en `clientes`.
**Por qué:** el error es escribirle a quien no acepto recibir mensaje. Ante la duda, no se contacta.

### 7. Un producto que no figura en el catalogo se trata como bajo receta

`es_bajo_receta(sku)` devuelve `True` si el SKU no existe en `catalogo`.
**Por qué:** contactar a un cliente por un medicamento bajo receta rompe una regla de la casa. Ante la duda, el producto queda excluido.

### 8. El período del límite incluye el día 30 hacia atrás

Para decidir si un cliente llegó al máximo de 3 contactos, se cuentan los avisos entre `hoy - 30 días` y `hoy - 1 día`, ambos incluidos. Los valores salen de `parametros.yaml`, no están escritos en el código.
**Por qué:** «en los 30 días anteriores» abarca exactamente 30 días, y un aviso del día 30 todavía cuenta. Se verificó con C9029, que tiene avisos el 12/9, 20/9 y 29/9: el 12/10 sigue bloqueado y el 13/10 ya se puede contactar.

### 9. «Una vez por ciclo» se controla con la lista de avisos de los días anteriores

Un SKU no se vuelve a avisar a un cliente si ya figura en un aviso anterior de la misma corrida.
**Por qué:** los datos de compras terminan el 4/10, así que durante los 12 días el ciclo de cada producto no cambia y una ventana (7 días) no se repite.
**Limitación:** si las compras se actualizaran durante la corrida, habría que comparar con el inicio de la ventana de cada producto.

### 10. El límite de 3 contactos cuenta el historial y los avisos propios

`dentro_del_limite` suma los avisos del historial (tabla `contactos`) y los que generó este sistema en la misma corrida (lista `avisos_previos`) dentro de los 30 días anteriores.
**Por qué:** sin contar los propios, en los 12 días se mandarían 1.041 contactos en vez de 989. Por ejemplo, C0068 llega a su tercer aviso el 5/10 y no puede recibir otro el 6/10.

### 11. Índices en las tablas de compras

`cargar()` crea índices sobre `tickets(cliente_id)`, `lineas(ticket_id)` y `lineas(sku)`.
**Por qué:** sin índices cada consulta recorre las 45.000 líneas.

«conversaciones apartadas»
V06, V15, V21, V25, V28 y V30.

### Problema conocido: las bajas todavía no cortan los contactos

`correr_dias` calcula los 12 días antes de que ocurra ninguna conversación, así que no conoce las bajas. Ejemplo: C9012 pide la baja el 10/10 (V14) y el cálculo actual le genera otro contacto el 13/10 (S1076).
**Plan:** las bajas se guardan con fecha en una base aparte (`estado/estado.db`, tabla `bajas`), porque `ceibo.db` se regenera. Un contacto del día D se bloquea si el cliente tiene una baja con fecha anterior a D. Se implementa junto con la memoria del agente. Caso de prueba pendiente: C9012 no debe tener contactos después del 10/10.

### 13. La cantidad se valida en el esquema de la tool, con un entero estricto

`agregar_al_carrito` declara `cantidad: StrictInt` en el servidor MCP. `1.5` y `True` se rechazan antes de llegar a `estado.py`, y el modelo recibe el motivo como error de la tool. `estado.py` solo valida la regla de negocio (cantidad mayor a cero).
**Por qué:** con un `int` común, `True` pasaba la validación y se agregaba como 1 unidad, porque Pydantic lo convertía antes de llamar a la función. Lo comprobé llamando a la tool con ambos valores: con `int` se agregó, con `StrictInt` dieron error.

### 14. Quitar del carrito saca el producto entero y falla si no está

`quitar_del_carrito` recibe solo el `sku` y borra todas sus unidades. Si el SKU no está en el carrito, levanta un error que nombra el SKU pedido y lista el carrito actual; la tool lo devuelve al modelo como error.
**Por qué:** ninguna de las 30 conversaciones pide quitar solo una parte (V24 dice «sacalo»), y restar una unidad dejaría de más cuando el cliente pidió varias (V13 y V23). El error con el carrito actual le deja al modelo corregirse.

### 15 — Búsqueda de sustitutos: qué filtra el código y qué decide el agente

`sustitutos_de(sku, params)` en `db.py` devuelve los candidatos con sus datos
completos. La tool `buscar_sustitutos` se los pasa al agente, que elige.

Misma subcategoría, con stock, distinto SKU, contenido dentro del ±25 %
(borde inclusivo) y precio hasta un 20 % más caro (`precio <= original × 1,2`, con un
margen de 1e-9 para no perder candidatos justo en el borde por decimales).
Orden: diferencia absoluta de precio; a igual diferencia, el más barato; a igual precio, por SKU.
Si el original es un medicamento o una leche infantil, devuelve lista vacía.

**Agente.** Elige el que sirva para lo mismo: misma necesidad, mismo talle en pañales,
FPS igual o mayor en solares, respetando las preferencias. Si ninguno sirve, lo dice y
ofrece `avisar_cuando_haya_stock`.

**Por qué.**

- Borde inclusivo: S1125 (48 un) tiene candidatos de 36 y 60, justo en el ±25 %, y sirven.
- Medicamentos y leches vacíos en el código: la regla 3 no puede depender del modelo.
- El propio SKU se excluye explícitamente.

### 16 — Complementos: qué da el código y qué decide el agente

`candidatos_de_complemento(sku, params)` en `db.py` devuelve los productos que
se suelen comprar junto con un SKU; `complementos_de(cliente_id, sku, params)` en
`complementos.py` los marca con `ya_lo_compra_habitualmente`. La tool `buscar_complementos`
se los pasa al agente.

Otra subcategoría, al menos 5 tickets juntos; confianza = tickets juntos /
tickets del SKU (tickets distintos). Se toman los 5 de mayor confianza (a igual
confianza, el más barato) y después se descartan los sin stock, medicamentos y leches
infantiles, así que puede devolver menos de 5.

**Agente.** Elige uno y descarta los que ya están en el carrito, los de
`ya_lo_compra_habitualmente` y los que no respetan sus preferencias. Si ninguno sirve,
no propone nada.

**Por qué.**

- Desempate por más barato: el denominador es el mismo para todos, así que a igual
  confianza tienen los mismos tickets juntos y solo queda el precio.
- «Habitualmente» = la subcategoría tiene algún SKU con ciclo de recompra
  , y lo calcula el código para que la regla no dependa del modelo.
- Caso de prueba: S1143 tiene una leche infantil entre sus cinco candidatos y devuelve cuatro.

### 17 — Hooks antes de cada tool

`antes_de_tool` (`hooks.py`) corre en el loop antes de ejecutar cualquier tool.
Si frena, la tool no se ejecuta, el modelo recibe el motivo como error (con qué hacer
en cambio) y la llamada queda en `bloqueadas` del turno.

Agregar: nunca bajo receta, sin stock, más que el stock, marca rechazada o
fragancia con `sin_fragancia`. Derivar: el motivo se valida contra el catálogo. Avisar
stock: solo si no hay stock. Tool fuera de la lista del agente: frenada.

**Por qué.**

- El motivo del error le dice al modelo qué hacer, así que se corrige solo en la
  misma vuelta.
- Las preferencias se leen antes de cada tool, porque pueden cambiar durante la
  conversación
- El «sí» explícito no es verificable por código: queda para el hook de cierre y el revisor.

### 18 — Búsqueda de productos por nombre

`buscar_productos(texto)` en `db.py` y la tool `buscar_producto`: todas las
palabras del texto en la descripción, sin importar mayúsculas ni acentos, hasta 5
resultados con datos y stock.

**Por qué.**

- El cliente nombra los productos («el Cardiopres de siempre»), no da el código. Sin esta
  tool, el agente no podía derivar un medicamento bajo receta.
- No filtra stock ni medicamentos: el agente necesita poder encontrarlos para derivarlos.
- Es código determinístico: el modelo no adivina el SKU a partir del nombre.

### 19 — Buscador: un agente que busca, y el código que verifica

El buscador (`buscador.py`) es un agente de solo lectura (`buscar_sustitutos`,
`buscar_complementos`, `consultar_producto`, `consultar_preferencias`). El conversador ya no
tiene las tools de búsqueda: pide un candidato con `elegir_candidato`, que el loop resuelve
corriendo al buscador. Antes de devolverle la elección, el código la valida con las reglas
4 y 5 (misma necesidad, mismo talle en pañales, FPS igual o mayor, preferencias, complemento
no habitual ni en el carrito). Si la rechaza, el buscador corrige una vez; si insiste, no se
propone nada.

Conversador: todas las tools de acción más `elegir_candidato`, sin
búsquedas. Buscador: solo lectura. Revisor: sin tools. El loop (codigo) orquesta a los tres.

**Por qué.**

- La guía pide un agente que conversa y otros que buscan y revisan, cada uno con su lista de
  tools.
- El modelo se equivoca a veces al elegir: que el
  código verifique la elección evita que el error llegue al cliente.
- El buscador mira la lista en orden y elige el primero válido: el orden ya refleja lo que
  importa (precio parecido, más comprado junto), y eso baja la variación entre corridas.
- Un solo reintento: acota el costo de cada elección a un máximo de dos intentos.

### 20 — Descuentos de retención

`descuento_para` (`descuentos.py`) calcula con código si hay cupón y hasta cuánto: el
tope sale del segmento del cliente (`parametros.yaml`) y nunca hay cupón en medicamentos ni
leches infantiles. El agente consulta con `consultar_descuento`, ofrece y, si el cliente acepta,
aplica con `aplicar_descuento`; esa tool exige el producto en el carrito y falla con la regla 7
si el porcentaje pasa el tope.

**Por qué.**

- El tope y las exclusiones son reglas duras: el modelo propone, el código decide.
- Se aplica después de agregar: así el descuento nunca existe sin una compra confirmada.
- Si el cliente quita el producto, el descuento se va con él.
- La regla 7 la cita el código cuando dice que no, porque el modelo escribió «reglas» que no
  existían cuando lo hacía solo.

### 21 — Las reglas de la casa como prompt del servidor MCP

El servidor MCP sirve `reglas_de_la_casa.md` como prompt (`reglas_de_la_casa`) y el loop
lo agrega al prompt del sistema del conversador.

**Por qué.**

- El modelo tiene que leer las reglas que después hacen cumplir los hooks y el validador.
- La fuente de las reglas es una sola: el mismo archivo que lee el servidor.
- El prompt queda estable entre turnos, lo que permite cachear el prefijo.

### 22 — Sesión de conversación y comando de corrida

`Sesion` (`agente.py`) es una conversación abierta con `abrir()` y `responder(mensaje)`;
`conversar` la usa para correr conversaciones con los turnos del cliente ya escritos, y el chat
en vivo usa la misma clase. `correr.py` corre las conversaciones con un comando: guarda un
archivo por conversación y un resumen con costo y tiempo.

**Por qué.**

- Una sola implementación para la corrida automática y para la demo en vivo: lo que se mide es
  lo que se muestra.
- Clientes distintos en paralelo y un mismo cliente en orden de fecha: la memoria de un cliente
  no se mezcla con la de otro y la corrida tarda una fracción.
- Un error en una conversación no frena a las demás, y `--reanudar` sigue donde quedó: se puede
  correr de a partes sin perder lo gastado.
- El estado se limpia al arrancar una corrida completa, para que el resultado no dependa de
  corridas anteriores.
- Las apartadas se excluyen con una opción: se corren una sola vez, al final.
- Batch API: no se usa. Cada turno depende del mensaje del cliente y de las tools, y el batch es
  asíncrono y no interactivo.

  ### 23 — Hook de cierre y reglas citadas por código

Al terminar una conversación, `verificar_cierre` (`cierre.py`) revisa con código el
carrito final: que cada producto se haya propuesto, que no sea bajo receta, que haya stock y
que respete las preferencias. Las alertas quedan en el último turno. Las reglas de cada turno
se citan normalizadas (`reglas.py`), y el código agrega la regla cuando un hook frena una acción
o el buscador no encuentra nada.

**Por qué.**

- Lo que no puede depender del modelo lo verifica el código, y al final de la conversación es
  el último control: si un hook o el revisor fallaran, igual queda registrada la alerta.
- El modelo escribía las reglas de distintas formas y a veces las inventaba: ahora siempre se
  citan con el mismo título.

### 24 — Caché del prefijo y medición de las tools

El prompt del sistema (reglas incluidas) y las tools del conversador se marcan para
caché. El medidor registra además el tiempo de cada tool del servidor.

**Por qué.**

- El prefijo (unos 5.800 tokens) se reenvía en cada llamada y es igual en todas las
  conversaciones: leerlo de la caché cuesta una décima parte.
- En las corridas, el tiempo real duplicaba el de las llamadas al modelo: medir las tools dice
  dónde está el resto.

### 25 — Resumen para el farmacéutico

La derivación guarda en el registro lo que el cliente ya contó (`detalle`), y
`derivaciones.py` junta todas con cliente, producto, motivo, regla y respuesta al cliente.

**Por qué.** El farmacéutico no debería tener que volver a preguntarle al cliente lo que ya dijo.
