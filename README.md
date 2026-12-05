# Examen 3 - Análisis de consumo eléctrico

Algoritmia y Programación (IE313) / Programación II (EE463), semestre 2026-2.
Autora: Angelica Marin Gonzalez (trabajo individual).

Aplicación que analiza el consumo de energía de varios equipos a partir de una
tabla de potencias. El núcleo de cálculo está en C++ y la interfaz en Python.
Se pueden seleccionar y comparar subconjuntos de los datos (por listas, por
corte y por máscara booleana) y verificar los resultados con pruebas
automáticas.

## Estructura

- `cpp/energy_core.cpp`: núcleo de cálculo y validación en C++17.
- `energia/datos.py`: clase `TablaPotencias` (carga y validación del CSV).
- `energia/indexadores.py`: selección por listas, corte y máscara booleana.
- `energia/nucleo.py`: clase `NucleoCpp` (puente con el ejecutable C++).
- `energia/gui.py` y `energia/__main__.py`: interfaz gráfica (Tkinter y Matplotlib).
- `tests/test_verificacion.py`: pruebas automáticas.
- `data/ejemplo.csv`: caso obligatorio de verificación.
- `docs/CONTRATO.md`: contrato de datos entre Python y C++ (formato, unidades,
  dimensiones y errores).

## Requisitos (Ubuntu / WSL)

```bash
sudo apt install build-essential python3 python3-numpy python3-matplotlib python3-tk
```

Se necesita un compilador con soporte de C++17, Python 3, NumPy, Matplotlib y Tkinter.

## Compilar el núcleo C++

Desde la raíz del repositorio:

```bash
mkdir -p build
g++ -std=c++17 -O2 cpp/energy_core.cpp -o build/energy_core
```

La carpeta `build/` no se sube al repositorio, así que hay que compilar antes
de ejecutar la aplicación.

## Ejecutar la interfaz

```bash
python3 -m energia
```

1. Pulsar **Cargar CSV...** y elegir `data/ejemplo.csv`.
2. Configurar `dt` (horas) y la tarifa (COP/kWh).
3. Definir las selecciones A y B (listas, corte o máscara).
4. Pulsar **Ejecutar núcleo C++** para ver la comparación, las submatrices y la gráfica.
5. Pulsar **Exportar resultados...** para guardar un JSON o un CSV.

## Reproducir las verificaciones

```bash
python3 -m unittest discover -s tests -v
```

Las pruebas cubren el caso obligatorio, filas y columnas, corte, máscara,
comparación de dos selecciones, un solo dato, selección vacía y entradas
inválidas. Los cálculos pasan por el núcleo C++. Si falta `build/energy_core`,
las pruebas intentan compilarlo.

### Caso obligatorio (`dt = 1 h`, tarifa = 800 COP/kWh)

| Selección | Resultado esperado |
|---|---|
| Matriz completa | A = 0,4; B = 0,6; C = 0,2 kWh; total 1,2 kWh; 960 COP |
| Filas [0, 2] y columnas [0, 2] | submatriz [[100, 0], [0, 100]]; 0,2 kWh; 160 COP |
| Corte [0:4:2] | filas 0 y 2 |
| Máscara de 350 W sobre la matriz original | filas 1 y 2; con todos los equipos 0,75 kWh; 600 COP |

## Notas

- Los índices empiezan en cero.
- El núcleo C++ valida el dominio numérico (`dt > 0`, tarifa >= 0, potencias >= 0,
  valores finitos, tabla rectangular). Python valida el CSV y las selecciones.
- En Windows nativo el ejecutable se llamaría `energy_core.exe`; el proyecto se
  desarrolló y se probó en Ubuntu sobre WSL.
- Uso de IA: se usó Antigravity como apoyo para escribir el código y Claude para
  revisarlo. Cada pieza fue revisada, probada y confirmada por la autora.