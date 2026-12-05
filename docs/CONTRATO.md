# Contrato de datos Python–C++ y arquitectura del sistema

Este documento define el contrato de integración entre la interfaz/lógica en **Python** (`energia/`) y el núcleo de cálculo en **C++** (`cpp/energy_core.cpp`), junto con las reglas de validación, unidades físicas, manejo de errores y arquitectura modular del proyecto.

---

## 1. Mecanismo de comunicación

Python ejecuta el binario compilado de C++ mediante el módulo estándar `subprocess` (`subprocess.run`) e intercambia información a través de **dos archivos en disco** pasados como argumentos posicionales:

1. **Archivo de entrada** (texto plano): generado por Python con los parámetros y la submatriz de potencias ya seleccionada.
2. **Archivo de salida** (JSON): escrito por C++ con los resultados del cálculo o con el detalle del error ocurrido.

### Justificación de la decisión
- **Desacoplamiento e independencia de ABI:** usar `subprocess` + archivos evita depender de enlazadores binarios (`ctypes`, `cffi`, `pybind11`) o de la versión exacta de Python/compilador.
- **Trazabilidad y depuración:** ante cualquier discrepancia en una prueba o sustentación, es posible inspeccionar directamente el archivo de entrada y el JSON de salida, y ejecutar el binario C++ de forma aislada desde la terminal.
- **Portabilidad en entorno Linux/WSL:** solo requiere un compilador C++17 estándar y la biblioteca estándar de Python.

---

## 2. Modelo físico, unidades y dimensiones

Sea $P \in \mathbb{R}_{\ge 0}^{F \times C}$ la matriz seleccionada de potencias activas, donde $F$ (`filas`) es la cantidad de intervalos seleccionados y $C$ (`columnas`) es la cantidad de equipos seleccionados.

### Tabla de magnitudes y unidades

| Símbolo / Campo | Descripción | Unidad | Restricción |
| :--- | :--- | :--- | :--- |
| $P_{ij}$ | Potencia del equipo $j$ en el intervalo $i$ | $\text{W}$ (vatios) | Finito, $P_{ij} \ge 0$ |
| $\Delta t$ (`dt`) | Duración de cada intervalo (fila) | $\text{h}$ (horas) | Finito, $\Delta t > 0$ |
| $c$ (`tarifa`) | Tarifa unitaria de energía eléctrica | $\text{COP/kWh}$ | Finito, $c \ge 0$ |
| $E_j$ | Energía consumida por el equipo $j$ | $\text{kWh}$ | Finito, $E_j \ge 0$ |
| $E$ | Energía total consumida | $\text{kWh}$ | Finito, $E \ge 0$ |
| $C_{\text{total}}$ (`costo_cop`) | Costo total de la energía | $\text{COP}$ | Finito, $C_{\text{total}} \ge 0$ |
| $P_{i,\text{total}}$ | Potencia total demandada en el intervalo $i$ | $\text{W}$ | Finito, $P_{i,\text{total}} \ge 0$ |

### Ecuaciones del modelo

El factor $\frac{1}{1000}$ convierte vatios ($\text{W}$) a kilovatios ($\text{kW}$), de modo que $\text{kW} \times \text{h} = \text{kWh}$:

$$
E_j = \frac{\Delta t}{1000} \sum_{i=0}^{F-1} P_{ij} \qquad (\text{kWh}, \text{ por equipo } j \in \{0, \dots, C-1\})
$$

$$
E = \sum_{j=0}^{C-1} E_j \qquad (\text{kWh})
$$

$$
C_{\text{total}} = c \cdot E \qquad (\text{COP})
$$

$$
P_{i,\text{total}} = \sum_{j=0}^{C-1} P_{ij} \qquad (\text{W}, \text{ por intervalo } i \in \{0, \dots, F-1\})
$$

### Conservación de $\Delta t$ en selecciones no contiguas
Cada fila de la tabla original representa un muestreo o bloque temporal de duración fija $\Delta t$. Aunque el usuario seleccione intervalos separados (por ejemplo, los índices de fila `0` y `2`), la energía de cada intervalo seleccionado sigue siendo $P_{ij} \cdot \Delta t / 1000$. Por lo tanto, **cada fila conserva intacta su duración $\Delta t$** sin reescalar ni interpolar los huecos entre filas no seleccionadas.

### Convención de indexación
Todos los índices de intervalos (filas) y de equipos (columnas) se manejan **desde cero** (`0 .. N-1` y `0 .. M-1`), coherente con la indexación nativa de Python, NumPy y C++.

---

## 3. Archivo de entrada

El archivo de entrada es un archivo de texto UTF-8/ASCII con el siguiente formato estricto:

1. Cuatro líneas de encabezado en formato `clave=valor` y en el orden exacto:
   - `dt=<número>` (duración en horas, punto `.` como separador decimal)
   - `tarifa=<número>` (tarifa en COP/kWh)
   - `filas=<entero>` (número de filas $F \ge 1$)
   - `columnas=<entero>` (número de columnas $C \ge 1$)
2. Inmediatamente después, exactamente `filas` líneas correspondientes a la matriz seleccionada. Cada línea contiene exactamente `columnas` números separados por comas (`,`), sin encabezados de texto ni espacios obligatorios.

### Justificación de la decisión
- **Separación de metadatos y matriz:** declarar `filas` y `columnas` antes de los datos permite que C++ reserve memoria de tamaño conocido y valide explícitamente que la matriz recibida es rectangular y coincide con las dimensiones esperadas (detectando archivos truncados o filas incompletas).
- **Texto plano simple:** evita incorporar un parser CSV/JSON de terceros en C++ para leer la entrada, manteniendo `cpp/energy_core.cpp` autocontenido en C++17 estándar.

### Ejemplo de archivo de entrada (`entrada.txt`)

Supongamos que de una tabla completa se seleccionaron `2` intervalos (por ejemplo los índices `0` y `2`) y `3` equipos, con $\Delta t = 0.5\ \text{h}$ y tarifa $c = 800\ \text{COP/kWh}$:

```text
dt=0.5
tarifa=800
filas=2
columnas=3
1000,500,250
2000,500,750
```

---

## 4. Archivo de salida (JSON)

En una ejecución exitosa (código de salida `0`), C++ escribe en el archivo de salida un único objeto JSON con las siguientes llaves obligatorias:

| Llave | Tipo JSON | Descripción |
| :--- | :--- | :--- |
| `ok` | `boolean` | `true` cuando el cálculo fue válido. |
| `motor` | `string` | Identificador textual del núcleo C++ (por ejemplo, `"energy_core 1.0 (C++17)"`). Permite verificar y demostrar que el resultado fue producido por el binario C++ y no calculado en Python. |
| `filas` | `integer` | Cantidad $F$ de intervalos procesados. |
| `columnas` | `integer` | Cantidad $C$ de equipos procesados. |
| `dt_h` | `number` | Duración $\Delta t$ aplicada a cada fila, en horas. |
| `tarifa_cop_kwh` | `number` | Tarifa $c$ aplicada, en COP/kWh. |
| `energia_por_equipo_kwh` | `array<number>` | Lista de longitud $C$ con $E_j$ en kWh, en el orden de las columnas seleccionadas. |
| `energia_total_kwh` | `number` | Energía total $E$ en kWh. |
| `costo_cop` | `number` | Costo total $C_{\text{total}}$ en COP. |
| `potencia_total_por_intervalo_w` | `array<number>` | Lista de longitud $F$ con $P_{i,\text{total}}$ en W, en el orden de las filas seleccionadas. |

### Justificación de la decisión
- **JSON estructurado en salida:** Python incluye `json` en su biblioteca estándar, lo que permite deserializar los resultados por nombre de campo sin ambigüedad posicional y distinguir inmediatamente éxito (`ok: true`) de error (`ok: false`).
- **Campo `motor` explícito:** sirve como evidencia verificable en pruebas automatizadas y en la interfaz gráfica de que el procesamiento provino del ejecutable nativo C++.

### Verificación paso a paso del ejemplo

A partir de `entrada.txt` ($F = 2$, $C = 3$, $\Delta t = 0.5\ \text{h}$, $c = 800\ \text{COP/kWh}$):

$$
P = \begin{bmatrix}
1000 & 500 & 250 \\
2000 & 500 & 750
\end{bmatrix}\ \text{W}
$$

1. **Potencia total por intervalo ($P_{i,\text{total}} = \sum_{j=0}^{2} P_{ij}$):**
   - Fila $i=0$: $1000 + 500 + 250 = 1750\ \text{W}$
   - Fila $i=1$: $2000 + 500 + 750 = 3250\ \text{W}$

2. **Factor de tiempo en kW ($\frac{\Delta t}{1000}$):**
   - $\frac{0.5}{1000} = 0.0005\ \text{kWh/W}$

3. **Energía por equipo ($E_j = \frac{\Delta t}{1000} \sum_{i=0}^{1} P_{ij}$):**
   - Equipo $j=0$: $(1000 + 2000) \times 0.0005 = 3000 \times 0.0005 = 1.5\ \text{kWh}$
   - Equipo $j=1$: $(500 + 500) \times 0.0005 = 1000 \times 0.0005 = 0.5\ \text{kWh}$
   - Equipo $j=2$: $(250 + 750) \times 0.0005 = 1000 \times 0.0005 = 0.5\ \text{kWh}$

4. **Energía total ($E = \sum_{j=0}^{2} E_j$):**
   - $E = 1.5 + 0.5 + 0.5 = 2.5\ \text{kWh}$
   - *(Comprobación cruzada por intervalos: $(1750 + 3250) \times 0.0005 = 5000 \times 0.0005 = 2.5\ \text{kWh}$.)*

5. **Costo total ($C_{\text{total}} = c \cdot E$):**
   - $C_{\text{total}} = 800\ \text{COP/kWh} \times 2.5\ \text{kWh} = 2000\ \text{COP}$

### Ejemplo de archivo de salida (`salida.json`)

```json
{
  "ok": true,
  "motor": "energy_core 1.0 (C++17)",
  "filas": 2,
  "columnas": 3,
  "dt_h": 0.5,
  "tarifa_cop_kwh": 800.0,
  "energia_por_equipo_kwh": [1.5, 0.5, 0.5],
  "energia_total_kwh": 2.5,
  "costo_cop": 2000.0,
  "potencia_total_por_intervalo_w": [1750.0, 3250.0]
}
```

---

## 5. Validaciones y manejo de errores

### Reparto de validaciones entre Python y C++
Para evitar duplicar lógica y garantizar que el núcleo nativo sea autocontenido, las responsabilidades de validación se reparten estrictamente así:

- **Python (`TablaPotencias` e indexadores):** valida el archivo **CSV** al cargarlo (archivo no vacío, rectangular, valores numéricos finitos y no negativos) y valida las **selecciones** antes de invocar el puente (índices enteros dentro de rango, parámetros de corte `0 <= inicio < fin <= N` con `paso >= 1`, listas de filas/columnas no vacías y resultados de máscara no vacíos).
- **C++ (`energy_core`):** valida todo el **dominio numérico y estructural** del archivo de entrada recibido (`dt` finito `> 0`, `tarifa` finita `>= 0`, potencias finitas `>= 0`, rechazo de valores no numéricos o no finitos, dimensiones `filas > 0` y `columnas > 0`, rechazo de tablas vacías o no rectangulares y verificación de encabezado) (también se valida aquí, de forma defensiva, aunque Python ya lo haya validado).
- **`NucleoCpp`:** **no repite** las validaciones de dominio numérico ni estructural; su única responsabilidad es escribir el archivo de entrada, ejecutar el binario C++ y leer el JSON resultante. Esto permite además probar directamente el manejo de errores de C++ enviándole entradas inválidas a través de `NucleoCpp`.

### Lista de entradas inválidas
1. **Argumentos o archivos inaccesibles (C++):** menos o más de 2 argumentos en CLI, archivo de entrada inexistente o ilegible, ruta de salida que no se puede abrir para escritura.
2. **Encabezado mal formado (C++):** ausencia o desorden de las líneas `dt=...`, `tarifa=...`, `filas=...`, `columnas=...`, o valores que no puedan parsearse por completo (p. ej. texto adicional como `12abc`).
3. **Valores no numéricos o no finitos (Python en CSV / C++ en entrada):** cadenas vacías, letras, símbolos, `NaN`, `inf` o `-inf` en `dt`, `tarifa` o cualquier celda de la matriz.
4. **Parámetros físicos fuera de dominio (C++):**
   - `dt <= 0` (la duración del intervalo debe ser estrictamente positiva).
   - `tarifa < 0` (no se aceptan tarifas negativas).
   - `P_ij < 0` (potencias negativas).
5. **Dimensiones inválidas, tablas vacías o selecciones sin datos:**
   - **En Python:** CSV vacío o sin filas de datos, matriz CSV no rectangular, índices fuera de `[0, N-1]` o `[0, M-1]`, corte fuera de `0 <= inicio < fin <= N` o `paso < 1`, listas vacías de filas o columnas, o máscara booleana sin filas que superen el umbral.
   - **En C++:** `filas <= 0` o `columnas <= 0`, matriz vacía, matriz no rectangular (filas con distinto número de columnas) o desajuste entre `filas`/`columnas` del encabezado y los datos recibidos.

### Respuesta de C++ ante errores
- Si ocurre cualquier error de validación o lectura de entrada (y la ruta de salida puede escribirse), el programa C++ **escribe en el archivo de salida**:

```json
{"ok": false, "error": "mensaje descriptivo del error"}
```

- En todo caso de error, el proceso C++ **termina con código de salida `1`** (en éxito termina con `0`).
- **Justificación:** devolver un JSON estructurado incluso en fallo permite que Python informe a la interfaz gráfica o a los tests la causa exacta del rechazo sin tener que parsear texto libre de `stderr`, mientras que el código de salida `1` respeta las convenciones estándar de procesos UNIX/CLI.

---

## 6. Compilación y modo de ejecución

El binario se compila con soporte para C++17 y optimización `-O2` dentro de `build/` (directorio ignorado en `.gitignore`):

```bash
g++ -std=c++17 -O2 cpp/energy_core.cpp -o build/energy_core
./build/energy_core entrada.txt salida.json
```

*(Nota: la carpeta `build/` debe existir previamente antes de invocar `g++`.)*

---

## 7. Arquitectura de los módulos Python (`energia/`)

El código Python se organiza por capas con responsabilidades separadas para que la lógica de datos, la selección, la comunicación con C++ y la interfaz gráfica puedan probarse de manera independiente:

1. **`TablaPotencias` (datos y lectura de CSV)**
   - Carga el archivo CSV, valida que no esté vacío, que sea rectangular, que todas las celdas sean numéricas finitas y `>= 0`, y almacena la matriz de potencias en un arreglo 2D de `numpy` (`float64`).
   - **Convención de encabezados:** solo los **equipos (columnas)** tienen nombre, tomados de la primera fila (encabezado) del CSV. **Los intervalos (filas) no tienen etiquetas**: se identifican únicamente por su índice de fila base cero (`0, 1, ..., N-1`).
   - Expone dimensiones (`num_intervalos`, `num_equipos`), nombres de equipos y la matriz subyacente.

2. **Funciones de indexadores (selección sobre `TablaPotencias`)**
   - Todas las operaciones trabajan con **índices desde cero**, validan índices, rangos y listas no vacías, y **cada selección conserva el orden y los índices originales** de filas (`0 .. N-1`) y columnas (`0 .. M-1`) junto con los nombres de equipos seleccionados.
   - Deben implementar las **tres operaciones obligatorias** siguientes:
     - **a) Filas y columnas (listas explícitas):** recibe una lista explícita de índices de filas y una lista explícita de índices de columnas, conservando el orden indicado en cada lista, y construye la submatriz con todas las combinaciones de esas filas y columnas (producto cartesiano ordenado).
     - **b) Corte:** selecciona un rango de filas con `inicio` incluido, `fin` excluido y `paso` entero positivo (junto con la selección de columnas); valida explícitamente `0 <= inicio < fin <= número de filas` y `paso >= 1`.
     - **c) Máscara booleana:** opera en **dos pasos en este orden estricto**: primero, sobre la **matriz ORIGINAL completa** (sumando **todas las columnas** de cada fila), selecciona las filas cuya potencia total sea `>=` al umbral indicado en $\text{W}$; **después**, sobre ese subconjunto de filas, elige las columnas solicitadas. Se rechaza si ninguna fila cumple el umbral o si la selección de columnas queda vacía.
   - Además, proveen la **comparación de dos selecciones**, presentando para cada una sus filas originales, equipos seleccionados, energía total (`kWh`) y costo (`COP`), permitiendo contrastar dos escenarios sin perder la trazabilidad de sus índices originales.

3. **`NucleoCpp` (comunicación con el ejecutable C++)**
   - Encapsula la ruta del binario `build/energy_core`.
   - **No repite** las validaciones de dominio numérico (`dt`, `tarifa`, potencias) ni de tabla/dimensiones: recibe la submatriz seleccionada, `dt` y `tarifa`, escribe el archivo de entrada conforme a la sección 3 (usando archivos temporales o rutas explícitas), ejecuta `./build/energy_core <entrada> <salida>` mediante `subprocess.run`, lee el archivo JSON de salida (sección 4) y, si `returncode != 0` u `ok` es `false`, lanza una excepción clara con el mensaje reportado por C++.

4. **Ventana de interfaz (Tkinter + Matplotlib)**
   - Proporciona la interfaz gráfica de usuario: carga del CSV mediante `TablaPotencias`, controles para `dt`, `tarifa` y selección de intervalos/equipos mediante los indexadores, botón de cálculo conectado a `NucleoCpp`, visualización numérica (incluyendo el campo `motor`, `energia_total_kwh`, `costo_cop` y desglose por equipo) y gráficas con Matplotlib (consumo de energía por equipo y perfil de potencia total por intervalo).
   - No realiza cálculos físicos propios ni invoca `subprocess` directamente: delega el procesamiento a `NucleoCpp`.

### Justificación de la arquitectura
Separar `TablaPotencias`, los indexadores y `NucleoCpp` de la ventana Tkinter permite ejecutar pruebas unitarias y de integración en `tests/` sin requerir servidor gráfico, además de garantizar que todos los cálculos de energía y costo mostrados en la GUI provienen realmente del núcleo C++.
