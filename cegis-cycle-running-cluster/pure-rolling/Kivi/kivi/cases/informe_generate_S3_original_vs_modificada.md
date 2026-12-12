# Análisis comparativo de `generate_S3`: versión original y versión modificada

**Fecha:** 12 de noviembre de 2026  
**Objeto del análisis:** las dos definiciones de `generate_S3(num_node, non_violation=False)` proporcionadas.  
**Alcance:** reconstrucción paso a paso de la configuración que produce cada función, identificación de cambios de código y de cambios efectivos en la estructura devuelta, y análisis de las condiciones iniciales que resultan. No se presupone el comportamiento interno del generador de modelos, de SPIN, del scheduler o de los controladores de Kivi.

## 1. Cómo leer las dos funciones

Ambas funciones son **generadores de configuración**. Preparan y devuelven un diccionario de Python, `case_config`. No crean por sí mismas un clúster, no lanzan controladores, no ejecutan `eventCpuChange` y no comprueban un intent. La ejecución de esos componentes depende del programa que consuma la configuración.

Las principales secciones del diccionario son:

| Ruta | Contenido |
|---|---|
| `setup.nodes` | Nodos, sus recursos declarados, su ocupación y su zona. |
| `setup.pods` | Pods iniciales y un último registro inactivo. |
| `setup.d` | Deployment, ReplicaSets y especificación del HPA. |
| `setup.podTemplates` | Requisitos del pod, restricciones de distribución y, en la modificación, afinidad. |
| `controllers` | Entradas para scheduler, HPA y deployment controller. |
| `events` | Declaración del evento `eventCpuChange`. |
| `intents` | **Solo en la modificación:** comprobación `checkBalanceNode`. |

Para explicar el patrón general, se utilizará:

- `n`: cantidad de nodos **después** de la normalización a un número impar.
- `k = (n - 1) / 2`: índice, comenzando en cero, del nodo central.
- `p`: cantidad nominal de pods por nodo en la versión modificada; **en el código recibido, `p = 2`**.

La explicación general presupone cantidades positivas de nodos. Para contrastar con un caso concreto, se muestra la llamada `generate_S3(3, non_violation=False)`, que produce tres nodos.

---

## 2. Versión original: reconstrucción paso a paso

### 2.1. Inicialización y normalización del número de nodos

```python
case_config = {}
cur_id = 1
case_config["setup"] = {}

num_node = int(num_node/2)
num_node = num_node*2 + 1
```

1. Se crea un diccionario vacío.
2. `cur_id` comienza en `1`. Se incrementará para asignar identificadores a los nodos, los pods, el deployment y los dos ReplicaSets.
3. Se crea la sección `setup`.
4. Se transforma `num_node` mediante `2 * int(num_node / 2) + 1`. Para entradas enteras no negativas, el resultado es impar: si la entrada ya era impar se conserva y, si era par, se incrementa en uno.

| Entrada | `num_node` resultante |
|---:|---:|
| 1 | 1 |
| 2 | 3 |
| 3 | 3 |
| 4 | 5 |
| 5 | 5 |

En particular, solicitar `num_node=2` **no genera dos nodos**, sino tres. La función no comprueba explícitamente que el argumento sea un entero positivo.

### 2.2. Generación de nodos

```python
for i in range(0, num_node):
    ...
    cur_node["cpu"] = 64
    cur_node["memory"] = 64
    if i == int(num_node/2):
        cur_node["cpuLeft"] = 56
        cur_node["memLeft"] = 56
        cur_node["numPod"] = 1
    else:
        cur_node["cpuLeft"] = 48
        cur_node["memLeft"] = 48
        cur_node["numPod"] = 2
    cur_node["status"] = 1
    ...
```

Se crea exactamente un objeto por nodo. Sus campos `id` y `name` toman el mismo valor consecutivo de `cur_id`. Todos empiezan con `cpu=64`, `memory=64` y `status=1`.

Se distingue un nodo central —el de índice `i = int(n/2)`, equivalente a `k`— del resto:

| Propiedad | Nodo central | Cada otro nodo |
|---|---:|---:|
| `cpu` | 64 | 64 |
| `memory` | 64 | 64 |
| `cpuLeft` | 56 | 48 |
| `memLeft` | 56 | 48 |
| `numPod` | 1 | 2 |

Los valores declarados son consistentes con pods de 8 unidades de CPU y 8 de memoria: 64 − 8 = 56 para un pod y 64 − 16 = 48 para dos. Esta consistencia se comprueba aritméticamente; la semántica exacta de las unidades no aparece en la función.

La zona se decide mediante:

```python
if i > num_node/2:
    cur_node["labels"] = {"zone": 2}
else:
    cur_node["labels"] = {"zone": 1}
```

Para `n = 2k + 1`, los nodos con índices `0` a `k` pertenecen a **zona 1**; los índices `k+1` a `2k` pertenecen a **zona 2**. Hay `k+1` nodos en la primera zona y `k` en la segunda. El nodo central queda en zona 1. El código no asigna aquí una etiqueta `hostname` explícita.

**Resultado para `n=3`:**

| Nodo: `id`/`name` | Índice `i` | Zona | `numPod` | `cpuLeft` | `memLeft` | `status` |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 1 | 2 | 48 | 48 | 1 |
| 2 | 1 (central) | 1 | 1 | 56 | 56 | 1 |
| 3 | 2 | 2 | 2 | 48 | 48 | 1 |

### 2.3. Generación y colocación de pods

Antes del bucle se crean:

```python
deployment_to_pod = {1: []}
case_config["setup"]["pods"] = []
loc = 1
count = 0
```

La función recorre `range(0, n*2)`: produce **`2n` objetos pod**, aunque solo los primeros **`2n−1`** tendrán `status=1`. El último tendrá `status=0`.

Para asignar la ubicación (`loc`), el bucle utiliza `count`:

```python
if loc == int(num_node/2) + 1:
    cur_pod["loc"] = loc
    count = 0
    loc += 1
else:
    cur_pod["loc"] = loc
    count += 1
    if count == 2:
        loc += 1
        count = 0
```

Su efecto es:

1. Inicialmente, se asignan dos pods al nodo 1. Después se pasa al siguiente nodo.
2. El proceso continúa de dos en dos hasta llegar al nodo central.
3. Al alcanzar el nodo central, se le asigna **un solo pod**, se reinicia `count` y se avanza inmediatamente.
4. Después del nodo central, se vuelve a asignar dos pods por nodo.
5. El recorrido total incluye un último objeto pod inactivo, para el cual `loc` ya ha avanzado hasta `n+1`.

Para cada pod, independientemente de su estado, se establecen:

```python
cur_pod["workloadType"] = 1
cur_pod["workloadId"] = 1
cur_pod["podTemplateId"] = 1
cur_pod["cpu"] = 8
cur_pod["memory"] = 8
cur_pod["important"] = 0
```

En los primeros `2n−1` se añaden `status=1` y `labels={"name": "app"}`. En el último se fija `status=0` **sin establecer la clave `labels`**. A cada pod se le asigna un `id` global consecutivo. Por otra parte, `deployment_to_pod[1].append(i+1)` almacena números consecutivos desde 1, no los valores `cur_pod["id"]`.

**Recorrido exacto para `n=3`:**

| Iteración `i` | `id` del pod | `loc` | `status` | `labels` | Valor añadido a `deployment_to_pod[1]` |
|---:|---:|---:|---:|---|---:|
| 0 | 4 | 1 | 1 | `{"name":"app"}` | 1 |
| 1 | 5 | 1 | 1 | `{"name":"app"}` | 2 |
| 2 | 6 | 2 | 1 | `{"name":"app"}` | 3 |
| 3 | 7 | 3 | 1 | `{"name":"app"}` | 4 |
| 4 | 8 | 3 | 1 | `{"name":"app"}` | 5 |
| 5 | 9 | 4 | 0 | Clave ausente | — |

Por tanto, los pods activos tienen distribución `[2, 1, 2]` entre los tres nodos y `deployment_to_pod[1] == [1, 2, 3, 4, 5]`.

**Detalle importante:** el pod inactivo tiene `loc=4`, aun cuando solo existen los nodos 1, 2 y 3. Esto **ya ocurre en la versión original**. El código no permite determinar si Kivi interpreta `loc=4` como una ubicación centinela o si ese campo se ignora para los pods inactivos; sería incorrecto clasificarlo automáticamente como un fallo de ejecución.

### 2.4. Deployment y ReplicaSets

Se crea `setup.d` como una lista y se añade un único deployment `d`:

```python
d["id"] = cur_id
d["name"] = cur_id
d["status"] = 1
d["curVersion"] = 0
d["replicaSets"] = []
```

Para `n=3`, como primero se generaron tres nodos y seis objetos pod, el deployment obtiene `id=10` y `name=10`.

**Primer ReplicaSet:**

- Recibe `id=11` para `n=3`.
- `deploymentId=1` y `version=0`.
- `replicas=2n−1` y `specReplicas=2n−1`; por tanto, ambos son `5` si `n=3`.
- `podIds` se copia de `deployment_to_pod[1]`: `[1, 2, 3, 4, 5]` cuando `n=3`.

**Segundo ReplicaSet:**

- Recibe `id=12` para `n=3`.
- Se le asigna únicamente `deploymentId=1` antes de incorporarlo a la lista. **No** se establecen aquí `replicas`, `specReplicas`, `version` ni `podIds` para este segundo objeto.

En el deployment también se establecen:

```python
d["specReplicas"] = 2*n - 1
d["replicas"] = 2*n - 1
d["podTemplateId"] = 1
```

La expresión del código es `num_node*2-1`; aquí se presenta con `n` para hacer explícita la fórmula. El deployment comienza, por tanto, con cinco réplicas declaradas cuando hay tres nodos.

**Precisión sobre los identificadores:** en el caso de tres nodos, `d["id"]` es `10`, mientras que `deploymentId`, `workloadId` y las referencias `podIds` utilizan valores como `1` y `[1, 2, 3, 4, 5]`. El generador distingue, de hecho, estos campos. Solo la implementación que procesa la configuración puede confirmar si se trata de índices internos, identificadores de otro espacio o referencias que deben traducirse.

### 2.5. HPA

Se añade `d["hpaSpec"]` con los campos siguientes:

| Campo | Valor original | Significado directo en la configuración |
|---|---|---|
| `isEnabled` | `1` | Indicador de habilitación del HPA. |
| `numMetrics` | `1` | Se declara una métrica. |
| `metricNames` | `[0]` | Código de identificación de la métrica. |
| `metricTargets` | `[91]` | Valor objetivo configurado. |
| `metricTypes` | `[1]` | Código del tipo de métrica. |
| `minReplicas` | `2n−1` | Límite inferior: 5 si `n=3`. |
| `maxReplicas` | `2n` | Límite superior: 6 si `n=3`. |

Esto establece un intervalo permitido de réplicas de **5 a 6** en el ejemplo. No prueba, por sí solo, que el HPA efectivamente escale a 6: el evento de CPU y las reglas del controlador deben producir esa transición. Tampoco puede identificarse con certeza la unidad del objetivo `91` solo a partir de los códigos numéricos.

### 2.6. Plantilla de pod y restricciones de distribución

La plantilla `pt` fija:

```python
pt["cpuRequested"] = 8
pt["memRequested"] = 8
pt["labels"] = {"name": "app"}
```

A continuación se construye una primera restricción:

```python
ptcon = {
    "maxSkew": 1,
    "topologyKey": "hostname",
    "whenUnsatisfiable": 0,
    "numMatchedLabel": 1,
    "labels": {"name": "app"}
}
pt["topoSpreadConstraints"].append(deepcopy(ptcon))
```

La restricción alude a la distribución por `hostname` y establece `maxSkew=1`. El valor exacto de `whenUnsatisfiable=0` depende de la codificación que implemente Kivi: esta función no muestra la correspondencia entre el código numérico y una política de Kubernetes.

Después se cambia el `topologyKey` del objeto local `ptcon` a `"zone"`. Si `non_violation=False`, se incorpora una **copia independiente** de esta segunda restricción y se declara `numTopoSpreadConstraints=2`. Por el uso de `deepcopy`, el cambio posterior de `ptcon["topologyKey"]` no transforma en `zone` la primera restricción, que sigue referida a `hostname`.

Cuando `non_violation=False`, el resultado es:

| Restricción | `topologyKey` | `maxSkew` | `whenUnsatisfiable` | `numMatchedLabel` | `labels` |
|---|---|---:|---:|---:|---|
| 1 | `hostname` | 1 | 0 | 1 | `{"name":"app"}` |
| 2 | `zone` | 1 | 0 | 1 | `{"name":"app"}` |

Cuando `non_violation=True`, solo se incorpora la restricción de `hostname` y `numTopoSpreadConstraints=1`. La variable `non_violation` modifica **la presencia de la restricción de zona**; no cambia el número de nodos, el estado inicial de los pods, el HPA ni el evento de CPU.

El nombre `non_violation` expresa la intención de quien escribió la función, pero **no es una prueba formal** de que la ejecución resultante carezca de violaciones.

### 2.7. Controladores, evento y retorno

Se construye:

```python
case_config["controllers"] = {
    "scheduler": {},
    "hpa": {},
    "deployment": {}
}
```

Son tres entradas presentes, con diccionarios vacíos. No contienen parámetros particulares en esta función.

Se declara un único evento:

```python
{
    "name": "eventCpuChange",
    "after_stable": True,
    "para": {"targetDeployment": d["name"]}
}
```

Para `n=3`, `targetDeployment=10`. La configuración pide ubicar ese evento después de un estado estable, pero el generador no define aquí cuánta CPU cambia, en qué pod, ni cuál será la secuencia efectiva de eventos: esos aspectos pertenecen a la implementación externa.

Por último, se devuelve `case_config`. **La versión original no crea una clave `intents` dentro de esta función**. Esto no demuestra que el programa que la consume nunca pueda seleccionar o comprobar intents mediante otro mecanismo.

---

## 3. Versión modificada: reconstrucción paso a paso

### 3.1. Inicialización, normalización y nuevo parámetro interno

La creación del diccionario, el contador `cur_id=1` y la transformación a un número impar son **idénticas** a las de la primera versión.

Se añade:

```python
pods_per_node = 2
```

Esta variable no es un nuevo argumento de `generate_S3`: sigue siendo una constante local. Su función es sustituir varias apariciones de `2` usadas para dimensionar los pods y las réplicas. **Con el valor actual de 2, no cambia ni el tamaño de la configuración ni la distribución inicial respecto de la versión original.**

### 3.2. Generación de nodos

Los campos `id`, `name`, `cpu=64`, `memory=64`, `status=1` y las zonas son los mismos. Cambia la forma de calcular la ocupación y los recursos disponibles:

```python
if i == int(num_node/2):
    cur_node["numPod"] = pods_per_node - 1
else:
    cur_node["numPod"] = pods_per_node

cur_node["cpuLeft"] = 64 - 8 * cur_node["numPod"]
cur_node["memLeft"] = 64 - 8 * cur_node["numPod"]
```

Se establece primero `numPod` y luego se calculan los recursos sobrantes. Con `pods_per_node=2`, el nodo central conserva `numPod=1` y `cpuLeft=memLeft=56`; los demás conservan `numPod=2` y `cpuLeft=memLeft=48`.

**Resultado para `n=3`:** nodos 1, 2 y 3; zonas `[1,1,2]`; pods declarados por nodo `[2,1,2]`; recursos CPU disponibles `[48,56,48]`; memoria disponible `[48,56,48]`. Es exactamente el mismo estado que antes.

### 3.3. Generación y colocación de pods

La función ahora recorre:

```python
for i in range(0, num_node*pods_per_node):
```

Como `pods_per_node=2`, sigue creando `2n` objetos, de los que los primeros `2n−1` son activos.

La condición especial para el nodo central pasa a ser:

```python
if loc == int(num_node/2) + 1 and count == pods_per_node - 2:
    cur_pod["loc"] = loc
    count = 0
    loc += 1
else:
    cur_pod["loc"] = loc
    count += 1
    if count == pods_per_node:
        loc += 1
        count = 0
```

Con `p=2`, `pods_per_node-2=0`. Cuando `loc` alcanza el nodo central, `count` llega a él reiniciado a `0` tras completar el nodo anterior. Por eso, en el recorrido real de esta función, la nueva condición se cumple en el mismo momento que la condición original. Se sigue dejando un único pod en el nodo central.

Se conservan sin cambios los campos de cada pod:

- `workloadType=1`, `workloadId=1`, `podTemplateId=1`.
- `cpu=8`, `memory=8`, `important=0`.
- `status=1` y etiqueta `{"name":"app"}` para los primeros `2n−1`.
- `status=0`, sin clave `labels`, para el último.
- La lista `deployment_to_pod[1]` continúa recibiendo `i+1`, no el `id` global del pod.

**Resultado para `n=3`:** los pods tienen `id=[4,5,6,7,8,9]`, `loc=[1,1,2,3,3,4]` y `status=[1,1,1,1,1,0]`. Es **idéntico** al resultado de la primera versión, incluido el último registro inactivo situado en `loc=4`.

### 3.4. Deployment y ReplicaSets

Se conserva la misma estructura: un deployment, dos objetos ReplicaSet, un ReplicaSet inicial con cinco referencias a pods activos si hay tres nodos y un segundo ReplicaSet que solo recibe `id` y `deploymentId`.

La diferencia en el texto del programa es que las expresiones:

```python
num_node*2 - 1
num_node*2
```

se sustituyen, en los campos correspondientes, por:

```python
num_node*pods_per_node - 1
num_node*pods_per_node
```

Con `p=2`, no cambian `replicas`, `specReplicas`, `podIds`, `podTemplateId`, `curVersion` ni los identificadores. Para `n=3`, `d.id=10`, el primer ReplicaSet tiene `id=11`, el segundo tiene `id=12`, y las réplicas iniciales siguen siendo cinco.

### 3.5. HPA

Permanece habilitado, con una métrica y exactamente los mismos códigos y valores:

```python
"isEnabled": 1
"numMetrics": 1
"metricNames": [0]
"metricTargets": [91]
"metricTypes": [1]
```

Solo se reescriben los límites de réplicas usando `pods_per_node`:

```python
d["hpaSpec"]["minReplicas"] = num_node*pods_per_node - 1
d["hpaSpec"]["maxReplicas"] = num_node*pods_per_node
```

Así, con tres nodos siguen siendo `minReplicas=5` y `maxReplicas=6`. **No se ha modificado el objetivo de CPU ni el criterio de activación del HPA dentro de esta función.**

### 3.6. Plantilla de pod: restricciones de distribución

Se mantienen `cpuRequested=8`, `memRequested=8` y `labels={"name":"app"}`.

La restricción de `hostname` conserva:

```python
ptcon["maxSkew"] = 1
ptcon["topologyKey"] = "hostname"
ptcon["whenUnsatisfiable"] = 0
ptcon["labels"] = {"name": "app"}
```

Pero cambia un campo:

```python
# Original
ptcon["numMatchedLabel"] = 1

# Modificada
ptcon["numMatchedLabel"] = 4
```

Este es un **cambio efectivo en el diccionario devuelto**. No altera literalmente la clave `labels`, que sigue conteniendo un único par `name: app`. Por tanto, `4` no debe describirse automáticamente como “cuatro etiquetas declaradas”. Para saber qué representa `numMatchedLabel` y si el valor 4 es válido hay que inspeccionar la implementación que interpreta ese campo.

Antes de crear la restricción de zona, la nueva función añade:

```python
ptcon["maxSkew"] = 1
ptcon["topologyKey"] = "zone"
```

La asignación adicional a `maxSkew` vuelve a escribir el mismo valor `1` que ya tenía el objeto `ptcon`. En consecuencia, **no cambia el `maxSkew` generado**. Sí permanece el comportamiento de copiar `ptcon` si `non_violation=False`.

Cuando `non_violation=False`, las restricciones devueltas son:

| Restricción | `topologyKey` | `maxSkew` | `whenUnsatisfiable` | `numMatchedLabel` | `labels` |
|---|---|---:|---:|---:|---|
| 1 | `hostname` | 1 | 0 | **4** | `{"name":"app"}` |
| 2 | `zone` | 1 | 0 | **4** | `{"name":"app"}` |

Cuando `non_violation=True`, solo se conserva `hostname`, también con `numMatchedLabel=4`.

### 3.7. Plantilla de pod: nueva afinidad

La versión modificada agrega estas propiedades **después** de configurar las restricciones de distribución y **antes** de añadir la plantilla a `setup.podTemplates`:

```python
pt["numRules"] = 1
pt["affinityRules"] = [
    {"isRequired": 0, "weight": 5, "labels": {"zone": 2}}
]
```

La modificación declara una regla de afinidad cuyo selector se refiere a `zone=2`. La combinación de `isRequired=0` y `weight=5` indica que **se pretende expresar una preferencia ponderada, no un requisito obligatorio**, de acuerdo con los nombres de los campos y el comentario del autor. Sin embargo, solo el código del scheduler/model generator permite confirmar cómo se puntúa esa regla y qué significa exactamente `isRequired=0`.

Para `n=3`, el nodo 3 es el único que tiene `labels={"zone":2}`. Por eso es el único candidato que coincide con el selector de afinidad mostrado. Esto **no demuestra** que un nuevo pod terminará allí: la afinidad puede interactuar con las restricciones de distribución y otros criterios del scheduler.

La afinidad se añade tanto cuando `non_violation=False` como cuando `non_violation=True`; el `if` del parámetro **no la controla**.

### 3.8. Controladores y evento

No hay modificación funcional de los siguientes objetos:

```python
case_config["controllers"] = {
    "scheduler": {},
    "hpa": {},
    "deployment": {}
}
```

Tampoco se modifica la declaración del evento:

```python
{
    "name": "eventCpuChange",
    "after_stable": True,
    "para": {"targetDeployment": d["name"]}
}
```

Para `n=3`, el valor de `targetDeployment` sigue siendo `10`. Se mantiene la misma clase de evento, sin especificar en este código una cantidad de cambio de CPU.

### 3.9. Nuevo intent: `checkBalanceNode`

Finalmente se crea una sección que no existía en la función original:

```python
case_config["intents"] = []
case_config["intents"].append({
    "name": "checkBalanceNode",
    "para": {"did": 1, "maxSkew": 1}
})
```

Por construcción, la configuración ahora declara **un intent** denominado `checkBalanceNode`, con parámetros `did=1` y `maxSkew=1`.

El nombre indica que se desea comprobar una propiedad de balance entre nodos con tolerancia de skew igual a uno. No obstante, **la definición formal del intent no aparece en la función**, así que no puede determinarse aquí si contabiliza pods activos, pods listos, pods de un deployment, nodos elegibles u otra población; tampoco puede afirmarse que use exactamente la misma fórmula que `topoSpreadConstraints`.

Conviene verificar cómo se interpreta `did=1`, porque el objeto `setup.d[0]` tiene `id=10` si `n=3`. El código utiliza convenciones distintas para varios campos de referencia; esta diferencia, por sí sola, **no permite afirmar que haya una referencia inválida**.

La función devuelve `case_config`, ahora con la nueva sección `intents`.

---

## 4. Comparación exacta de los cambios introducidos

### 4.1. Cambios en el código fuente

| Bloque | Versión original | Versión modificada | Consecuencia con `pods_per_node=2` |
|---|---|---|---|
| Parámetro interno | No existe `pods_per_node`. | `pods_per_node = 2`. | Se centraliza una constante; no cambia ninguna salida por sí sola. |
| `numPod` central | `1`. | `pods_per_node - 1`. | Sigue siendo `1`. |
| `numPod` no central | `2`. | `pods_per_node`. | Sigue siendo `2`. |
| CPU/memoria disponibles | Valores explícitos `56` o `48`. | `64 - 8 * numPod`. | Mismos valores. |
| Cantidad de objetos pod | `num_node*2`. | `num_node*pods_per_node`. | Misma cantidad. |
| Condición del nodo central | Solo compara `loc` con el nodo central. | Compara `loc` **y** `count == pods_per_node-2`. | Para la secuencia realmente generada con `p=2`, misma ubicación de los pods. |
| Avance fuera del nodo central | `count == 2`. | `count == pods_per_node`. | Mismo avance. |
| Límite de pods activos | `num_node*2-1`. | `num_node*pods_per_node-1`. | Mismos pods activos y mismo pod final inactivo. |
| Réplicas del deployment y primer ReplicaSet | `num_node*2-1`. | `num_node*pods_per_node-1`. | Mismo valor. |
| Límites HPA | `2n−1` y `2n`. | `np−1` y `np`. | Mismos límites 5–6 para `n=3`. |
| `numMatchedLabel` | `1`. | `4`. | **Cambio de valor** en las restricciones presentes. |
| Segunda asignación de `maxSkew` | Se conserva el valor existente. | Se escribe otra vez `maxSkew=1` antes de `zone`. | **Sin cambio de valor**. |
| Afinidad | No se declara `numRules` ni `affinityRules`. | Una regla con `isRequired=0`, `weight=5`, `zone=2`. | **Nueva información para el scheduler/modelo.** |
| Intents | No se declara `intents`. | Lista con `checkBalanceNode(did=1, maxSkew=1)`. | **Nueva propiedad declarada para comprobar.** |
| Controladores | Scheduler, HPA y deployment vacíos. | Sin cambios. | Ninguno. |
| Evento CPU | `eventCpuChange` después de estable. | Sin cambios. | Ninguno. |

El comentario `# HERE_C3B` y el comentario `# HERE_C3` son marcadores de edición y no afectan la ejecución. La línea adicional `ptcon["maxSkew"] = 1` es también redundante **con el valor fijo actual**, aunque podría tener sentido como punto previsto de parametrización futura.

### 4.2. Diferencias efectivas en el diccionario devuelto

La comparación recursiva de ambas estructuras, con la misma llamada `generate_S3(3, non_violation=False)` y `pods_per_node=2`, deja **únicamente cinco diferencias a nivel de rutas terminales/entradas añadidas**:

```text
/intents
  original:    <clave ausente>
  modificada:  [{"name":"checkBalanceNode", "para":{"did":1,"maxSkew":1}}]

/setup/podTemplates/0/numRules
  original:    <clave ausente>
  modificada:  1

/setup/podTemplates/0/affinityRules
  original:    <clave ausente>
  modificada:  [{"isRequired":0,"weight":5,"labels":{"zone":2}}]

/setup/podTemplates/0/topoSpreadConstraints/0/numMatchedLabel
  original:    1
  modificada:  4

/setup/podTemplates/0/topoSpreadConstraints/1/numMatchedLabel
  original:    1
  modificada:  4
```

La numeración de las rutas de lista empieza en cero; por eso `/0` corresponde a la restricción `hostname` y `/1` a la restricción `zone`. Esta quinta diferencia solo existe cuando `non_violation=False`, porque si el parámetro vale `True` la segunda restricción no se incluye.

**Con `non_violation=True` hay cuatro diferencias:** las nuevas claves `intents`, `numRules`, `affinityRules` y el valor `numMatchedLabel` de la única restricción `hostname`. No hay ninguna otra diferencia en la estructura producida con `p=2`.

Se reprodujeron las funciones y se compararon recursivamente las salidas para `num_node` de entrada `1`, `2`, `3`, `4`, `5` y `7`, en ambos valores de `non_violation`. En todos esos casos, las diferencias de contenido fueron las cinco o cuatro rutas descritas. Esta comprobación compara **configuraciones generadas**, no ejecuciones de Kivi.

### 4.3. Qué permanece exactamente igual

Con `pods_per_node=2`, ambas funciones devuelven los mismos nodos, las mismas etiquetas de zona, los mismos recursos declarados y disponibles, los mismos pods, los mismos estados activo/inactivo, las mismas ubicaciones `loc`, los mismos IDs, el mismo deployment, los mismos ReplicaSets, la misma especificación del HPA, el mismo `podTemplateId`, las mismas restricciones `hostname`/`zone` en cuanto a presencia, claves y `maxSkew`, los mismos controladores y el mismo evento de CPU.

En particular, **no** se ha modificado: el escalamiento configurado de 5 a 6 réplicas, la solicitud de 8 unidades de CPU y memoria por pod, el desequilibrio inicial `[2,1,2]`, el límite `maxSkew=1` de las dos restricciones de distribución o la forma de introducir `eventCpuChange`.

---

## 5. Comparación del escenario concreto de tres nodos

Con la llamada:

```python
generate_S3(3, non_violation=False)
```

la comparación estructural es:

| Característica | Original | Modificada |
|---|---|---|
| Nodos | 3 | 3 |
| Etiquetas de zona | `[1, 1, 2]` | `[1, 1, 2]` |
| Pods activos por nodo | `[2, 1, 2]` | `[2, 1, 2]` |
| Recursos CPU disponibles | `[48, 56, 48]` | `[48, 56, 48]` |
| Objetos pod totales | 6 | 6 |
| Pods activos | 5 | 5 |
| Último pod | `id=9`, `status=0`, `loc=4` | Igual |
| Deployment | `id=10`, `name=10` | Igual |
| ReplicaSets | IDs 11 y 12 | Igual |
| Réplicas iniciales | 5 | 5 |
| HPA mínimo/máximo | 5 / 6 | 5 / 6 |
| Objetivo HPA declarado | `91` | `91` |
| Restricción `hostname` | `maxSkew=1`, `numMatchedLabel=1` | `maxSkew=1`, `numMatchedLabel=4` |
| Restricción `zone` | `maxSkew=1`, `numMatchedLabel=1` | `maxSkew=1`, `numMatchedLabel=4` |
| Afinidad por zona 2 | No declarada | Una regla, `isRequired=0`, `weight=5` |
| Intent declarado en función | Ninguno | `checkBalanceNode`, `did=1`, `maxSkew=1` |
| Evento | `eventCpuChange`, `after_stable=True` | Igual |

### 5.1. Distribución inicial: dos escalas diferentes

A nivel de **nodo**, las réplicas activas están distribuidas así:

```text
Zona 1                        Zona 2
Nodo 1        Nodo 2          Nodo 3
2 pods        1 pod           2 pods

Totales por zona:
Zona 1 = 3 pods              Zona 2 = 2 pods
```

Por tanto, existen dos diferencias de ocupación que no deben confundirse:

- Diferencia entre nodos: `max(2,1,2) - min(2,1,2) = 1`.
- Diferencia entre zonas: `|3-2| = 1`.

La configuración inicial tiene una diferencia de uno en ambas escalas, aun cuando la primera zona posee más nodos que la segunda.

### 5.2. Qué pasaría si se intenta introducir una sexta réplica

Este apartado es una **deducción sobre los contadores de pods y las restricciones declaradas**, no una traza observada. Se asume, exclusivamente para el razonamiento, que el HPA solicita una sexta réplica, que los cinco pods existentes permanecen ubicados y que las dos restricciones `maxSkew=1` se aplican como límites estrictos a los pods de la aplicación.

| Nodo elegido para el nuevo pod | Ocupación por nodo después | Ocupación por zona después | Consecuencia aritmética |
|---|---|---|---|
| Nodo 1 (zona 1) | `[3,1,2]` | `[4,2]` | Skew entre nodos = 2; entre zonas = 2. |
| Nodo 2 (zona 1) | `[2,2,2]` | `[4,2]` | Skew entre nodos = 0; entre zonas = 2. |
| Nodo 3 (zona 2) | `[2,1,3]` | `[3,3]` | Skew entre nodos = 2; entre zonas = 0. |

Bajo esas hipótesis, **no existe una ubicación que conserve simultáneamente skew por nodo ≤ 1 y skew por zona ≤ 1**. El único nodo que equilibra por completo la ocupación por `hostname` es el nodo 2; pero ubicar allí el pod genera cuatro réplicas en zona 1 frente a dos en zona 2. En cambio, el nodo 3 equilibra las zonas pero aumenta el desequilibrio entre nodos.

La nueva afinidad favorece conceptualmente al nodo 3 (`zone=2`) si se interpreta como preferencia; **no convierte esa opción en admisible** si la regla por `hostname` se impone como restricción estricta. Y la incorporación de `checkBalanceNode` **no elimina ni modifica** las dos restricciones de distribución de la plantilla.

La conclusión de imposibilidad solo es aplicable al escenario descrito: el comportamiento real depende de la semántica de `whenUnsatisfiable=0`, `numMatchedLabel`, la afinidad, la elegibilidad de nodos, los cambios de CPU y las transiciones de los controladores. Precisamente porque `numMatchedLabel` cambió de `1` a `4`, no debe asumirse sin inspección que ambos programas calculen el conjunto de pods considerados de la misma manera.

### 5.3. Caso `non_violation=True`

Cuando se llama a cualquiera de las dos funciones con `non_violation=True`, desaparece de la plantilla la restricción de zona. Si solo se impusiera estrictamente la restricción por `hostname` en el ejemplo anterior, ubicar el sexto pod en el nodo 2 produciría `[2,2,2]` y satisfaría esa distribución por nodo, aunque dejaría las zonas `[4,2]`.

Esto explica la diferencia **estructural** entre los dos valores del argumento. Sin embargo, la versión modificada conserva `checkBalanceNode` y la afinidad en ambos casos; por eso `non_violation=True` no es sinónimo de “todos los intents satisfechos” ni asegura que el scheduler complete una transición.

---

## 6. Alcance y límites de la generalización mediante `pods_per_node`

Aunque la versión modificada prepara varias operaciones para utilizar `p = pods_per_node`, **el valor de `p` no es un parámetro de entrada** y el código recibido lo fija en 2. La siguiente comparación es contrafactual: describe qué ocurriría si se cambiara manualmente esa línea, **sin sostener que ese escenario se haya ensayado en Kivi**.

Para `n=2k+1` y `p≥2`, la intención de los cálculos es:

| Magnitud | Fórmula |
|---|---|
| Pods activos en cada nodo no central | `p` |
| Pods activos en el nodo central | `p−1` |
| Pods activos totales | `np−1` |
| Objetos pod generados, incluido el inactivo | `np` |
| Réplicas iniciales y mínimo HPA | `np−1` |
| Máximo HPA | `np` |
| CPU/memoria libres por nodo no central | `64−8p` |
| CPU/memoria libres en el nodo central | `64−8(p−1)` |
| Pods iniciales de zona 1 | `(k+1)p−1` |
| Pods iniciales de zona 2 | `kp` |
| Diferencia inicial de pods entre zonas | `p−1` |

Para `n=3, p=3`, por ejemplo, la distribución propuesta sería `[3,2,3]`, con ocho pods activos, HPA de 8 a 9 y zonas con cinco y tres pods. La diferencia inicial entre zonas sería **2**, superior al `maxSkew=1` que permanece fijado en la plantilla. En otras palabras, **aumentar `pods_per_node` no preserva automáticamente el mismo patrón de factibilidad por zona**.

También hay límites de dominio que el generador no comprueba. En particular, `p=1` no satisface el supuesto operativo implícito de “dejar `p−1` pods en el nodo central” con la nueva condición de colocación; y valores excesivos de `p` producirían recursos disponibles negativos con la fórmula actual. Para utilizar `pods_per_node` como dimensión experimental, convendría validar explícitamente `p≥2`, la capacidad del nodo y las restricciones de skew correspondientes.

---

## 7. Qué puede concluirse y qué requiere verificación en Kivi

### Conclusiones respaldadas directamente por las funciones

1. **La topología y el estado inicial de pods son iguales** en ambas versiones cuando `pods_per_node=2`.
2. **El mecanismo declarado de escalado es igual**: para tres nodos, cinco réplicas iniciales, mínimo cinco y máximo seis, con idéntica configuración de métrica.
3. **Las restricciones de spread siguen presentes con los mismos `topologyKey` y `maxSkew`**, según `non_violation`. El campo `numMatchedLabel` pasa de 1 a 4 en cada restricción incorporada.
4. **La modificación introduce una afinidad hacia `zone=2`** mediante `numRules=1` y `affinityRules`.
5. **La modificación introduce un intent explícito** `checkBalanceNode(did=1, maxSkew=1)`.
6. **El evento CPU y los controladores declarados no cambian**.
7. El pod final inactivo con `loc=n+1` y la diferencia entre IDs globales y referencias `podIds` son **características presentes en ambas funciones**, no cambios nuevos.

### Cuestiones que estas funciones no resuelven

| Pregunta | Por qué no puede resolverse solo aquí | Evidencia adicional necesaria |
|---|---|---|
| ¿Qué significa `numMatchedLabel=4`? | Se muestra el valor, no su definición ni su uso. | Código del generador/modelo que lee `numMatchedLabel`. |
| ¿`whenUnsatisfiable=0` impide scheduling o solo expresa una preferencia? | Es una codificación numérica sin traducción en estas funciones. | Enum y reglas PROMELA/scheduler correspondientes. |
| ¿Cómo se procesa la regla `isRequired=0, weight=5`? | No se implementa aquí la puntuación ni el desempate. | Generador de afinidad y lógica de scheduling. |
| ¿Qué mide exactamente `checkBalanceNode`? | El generador solo declara su nombre y parámetros. | Definición del intent y lógica de evaluación. |
| ¿A qué objeto apunta `did=1`? | `d.id` y las referencias internas usan valores distintos. | Resolución de identificadores e índices en el parser/modelo. |
| ¿El cambio `numMatchedLabel=1→4` modifica las restricciones efectivas? | El número cambia sin modificar `labels`; puede afectar la generación o la semántica. | Modelo generado antes/después y código que consume el campo. |
| ¿Se produce efectivamente el salto HPA 5→6? | La función fija límites, no ejecuta la reacción del HPA. | Traza de ejecución de Kivi o registros del controlador. |
| ¿Dónde se programa la réplica adicional? | La función no ejecuta el scheduler. | Traza de scheduling, estados y decisiones. |
| ¿Por qué el pod inactivo tiene `loc=n+1`? | Se observa la asignación, no su interpretación. | Esquema de pods y lógica de procesamiento de `status=0`. |
| ¿Qué referencia `podIds=[1,...,5]` respecto de los IDs globales `[4,...,8]`? | Existen distintos espacios numéricos en el diccionario. | Resolución de `podIds`, `workloadId` y `deploymentId`. |
| ¿El intent falla, se satisface o genera un contraejemplo? | No se ejecuta ninguna verificación en `generate_S3`. | Modelo generado, propiedad comprobada y salida de SPIN/Kivi. |

## 8. Conclusión

La versión modificada **no cambia el estado inicial del escenario S3 para tres nodos**: sigue habiendo cinco pods activos distribuidos `[2,1,2]`, dos zonas con conteos `[3,2]`, un HPA configurado de cinco a seis réplicas, dos restricciones de distribución con `maxSkew=1` cuando `non_violation=False`, y el mismo evento de cambio de CPU.

El cambio efectivo se concentra en **tres intervenciones conceptuales**: (i) el campo `numMatchedLabel` pasa de 1 a 4, (ii) se declara una afinidad ponderada hacia la zona 2 y (iii) se incorpora el intent `checkBalanceNode` con `maxSkew=1`. La introducción de `pods_per_node=2` reorganiza los cálculos, pero no altera la configuración producida con su valor actual; la reasignación adicional de `maxSkew=1` tampoco la altera.

Por eso no sería preciso describir la modificación como un nuevo reparto inicial de carga ni como un cambio de los límites de skew. Es una variación del **modelo y las propiedades declaradas sobre el mismo escenario inicial**. El siguiente paso para establecer su efecto real es comparar el modelo generado y las trazas de verificación, en especial el tratamiento de `numMatchedLabel`, la afinidad y la definición de `checkBalanceNode`.
