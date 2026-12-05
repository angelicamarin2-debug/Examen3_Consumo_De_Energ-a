"""Operaciones de indexación y selección sobre tablas de potencias usando NumPy.

Todas las operaciones trabajan con índices base cero (0 .. N-1 para intervalos
y 0 .. M-1 para equipos), conservan el orden y los índices originales, y rechazan
selecciones vacías o inválidas.

Nota de arquitectura: la comparación de dos selecciones (filas originales,
equipos, energía total en kWh y costo en COP) se implementa en la interfaz y en
las pruebas, porque utiliza los resultados calculados por el núcleo C++.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Sequence

import numpy as np

from energia.datos import TablaPotencias


class ErrorSeleccion(ValueError):
    """Excepción lanzada cuando una selección o sus parámetros son inválidos."""


@dataclass(frozen=True)
class SeleccionPotencias:
    """Resultado inmutable de una selección sobre una TablaPotencias.

    Atributos:
        indices_filas: Índices originales base cero de las filas seleccionadas.
        indices_columnas: Índices originales base cero de las columnas seleccionadas.
        nombres_equipos: Nombres de los equipos correspondientes a `indices_columnas`.
        submatriz: Arreglo NumPy 2D (float64, solo lectura) con las potencias en W.
    """

    indices_filas: tuple[int, ...]
    indices_columnas: tuple[int, ...]
    nombres_equipos: tuple[str, ...]
    submatriz: np.ndarray

    def __post_init__(self) -> None:
        if not self.indices_filas or not self.indices_columnas:
            raise ErrorSeleccion(
                "Una selección de potencias no puede estar vacía en filas ni en columnas."
            )
        if len(self.nombres_equipos) != len(self.indices_columnas):
            raise ErrorSeleccion(
                "La cantidad de nombres de equipos no coincide con las columnas seleccionadas."
            )
        if not isinstance(self.submatriz, np.ndarray) or self.submatriz.ndim != 2:
            raise ErrorSeleccion("La submatriz debe ser un arreglo NumPy bidimensional.")
        forma_esperada = (len(self.indices_filas), len(self.indices_columnas))
        if self.submatriz.shape != forma_esperada:
            raise ErrorSeleccion(
                f"Dimensiones inconsistentes en la submatriz: esperada {forma_esperada}, "
                f"recibida {self.submatriz.shape}."
            )

    @property
    def num_intervalos(self) -> int:
        """Cantidad de intervalos (filas) seleccionados."""
        return len(self.indices_filas)

    @property
    def num_equipos(self) -> int:
        """Cantidad de equipos (columnas) seleccionados."""
        return len(self.indices_columnas)

    @property
    def shape(self) -> tuple[int, int]:
        """Dimensiones de la submatriz seleccionada (num_intervalos, num_equipos)."""
        return (self.num_intervalos, self.num_equipos)

    def mapa_indices_equipos(self) -> dict[int, str]:
        """Devuelve la relación índice original base cero -> nombre de equipo."""
        return dict(zip(self.indices_columnas, self.nombres_equipos))


def _validar_tabla(tabla: TablaPotencias) -> None:
    """Verifica que el objeto recibido sea una TablaPotencias válida y no vacía."""
    if not isinstance(tabla, TablaPotencias):
        raise ErrorSeleccion(
            f"Se esperaba una instancia de TablaPotencias (se recibió {type(tabla).__name__})."
        )
    if tabla.num_intervalos == 0 or tabla.num_equipos == 0:
        raise ErrorSeleccion("La tabla de potencias no contiene datos seleccionables.")


def _validar_entero(valor: Any, nombre: str) -> int:
    """Valida que un parámetro o índice sea int o np.integer (rechaza bool y flotantes)."""
    if isinstance(valor, (bool, np.bool_)) or not isinstance(valor, (int, np.integer)):
        raise ErrorSeleccion(
            f"'{nombre}' debe ser un entero (int o np.integer); "
            f"se recibió {type(valor).__name__}: {valor!r}."
        )
    return int(valor)


def _validar_indices(
    indices: Sequence[int] | np.ndarray,
    limite: int,
    nombre_eje: str,
) -> tuple[int, ...]:
    """Valida una secuencia ordenada de índices base cero sin vacíos ni repetidos."""
    if isinstance(indices, (str, bytes, dict, set, frozenset)):
        raise ErrorSeleccion(
            f"La selección de {nombre_eje} debe entregarse como una secuencia ordenada de enteros."
        )

    if isinstance(indices, np.ndarray) and indices.ndim != 1:
        raise ErrorSeleccion(
            f"El arreglo de índices de {nombre_eje} debe ser unidimensional "
            f"(recibidas {indices.ndim} dimensiones)."
        )

    try:
        elementos = list(indices)
    except TypeError as exc:
        raise ErrorSeleccion(
            f"La selección de {nombre_eje} debe ser una secuencia iterable de enteros."
        ) from exc

    if not elementos:
        raise ErrorSeleccion(
            f"La selección de {nombre_eje} está vacía; debe incluir al menos un índice."
        )

    vistos: set[int] = set()
    validados: list[int] = []
    for pos, crudo in enumerate(elementos):
        idx = _validar_entero(crudo, f"{nombre_eje}[{pos}]")
        if idx < 0 or idx >= limite:
            raise ErrorSeleccion(
                f"Índice de {nombre_eje} fuera de rango en posición {pos}: {idx} "
                f"(rango válido base cero: 0..{limite - 1})."
            )
        if idx in vistos:
            raise ErrorSeleccion(
                f"Índice de {nombre_eje} repetido: {idx}. "
                "No se permiten índices duplicados en la selección."
            )
        vistos.add(idx)
        validados.append(idx)

    return tuple(validados)


def _validar_umbral(umbral_w: float) -> float:
    """Valida que el umbral en vatios sea un número real finito >= 0."""
    if (
        isinstance(umbral_w, (bool, np.bool_, complex, np.complexfloating))
        or not isinstance(umbral_w, (int, float, np.number))
    ):
        raise ErrorSeleccion(
            f"El umbral de potencia debe ser un número real finito en W "
            f"(se recibió {type(umbral_w).__name__}: {umbral_w!r})."
        )
    umbral = float(umbral_w)
    if not math.isfinite(umbral):
        raise ErrorSeleccion(
            f"El umbral de potencia debe ser finito (se recibió {umbral_w!r})."
        )
    if umbral < 0.0:
        raise ErrorSeleccion(
            f"El umbral de potencia no puede ser negativo ({umbral} W). Debe ser >= 0 W."
        )
    return umbral


def _construir_seleccion(
    tabla: TablaPotencias,
    indices_filas: tuple[int, ...],
    indices_columnas: tuple[int, ...],
    submatriz: np.ndarray,
) -> SeleccionPotencias:
    """Empaqueta una selección validada con copia inmutable float64 de la submatriz."""
    arreglo_submatriz = np.array(submatriz, dtype=np.float64, copy=True)
    arreglo_submatriz.setflags(write=False)
    nombres_equipos = tuple(tabla.nombres_equipos[col] for col in indices_columnas)
    return SeleccionPotencias(
        indices_filas=indices_filas,
        indices_columnas=indices_columnas,
        nombres_equipos=nombres_equipos,
        submatriz=arreglo_submatriz,
    )


def _filtrar_columnas_desde_filas(
    tabla: TablaPotencias,
    filas_seleccionadas: np.ndarray,
    columnas: Sequence[int] | np.ndarray | None,
) -> tuple[tuple[int, ...], np.ndarray]:
    """Aplica la selección de columnas (o todas si es None) sobre filas ya filtradas."""
    if columnas is None:
        indices_columnas = tuple(range(tabla.num_equipos))
        return indices_columnas, filas_seleccionadas

    indices_columnas = _validar_indices(columnas, tabla.num_equipos, "columnas")
    return indices_columnas, filas_seleccionadas[:, list(indices_columnas)]


def seleccionar_filas_y_columnas(
    tabla: TablaPotencias,
    filas: Sequence[int] | np.ndarray,
    columnas: Sequence[int] | np.ndarray,
) -> SeleccionPotencias:
    """Selecciona todas las combinaciones ordenadas de listas explícitas de filas y columnas."""
    _validar_tabla(tabla)
    indices_filas = _validar_indices(filas, tabla.num_intervalos, "filas")
    indices_columnas = _validar_indices(columnas, tabla.num_equipos, "columnas")

    submatriz = tabla.matriz[np.ix_(indices_filas, indices_columnas)]
    return _construir_seleccion(tabla, indices_filas, indices_columnas, submatriz)


# Operador de indexación utilizado: indexación avanzada (fancy indexing) bidimensional
# mediante malla abierta con `np.ix_(indices_filas, indices_columnas)`.


def seleccionar_por_corte(
    tabla: TablaPotencias,
    inicio: int,
    fin: int,
    paso: int = 1,
    columnas: Sequence[int] | np.ndarray | None = None,
) -> SeleccionPotencias:
    """Selecciona un corte de filas P[inicio:fin:paso] y las columnas indicadas."""
    _validar_tabla(tabla)
    inicio_int = _validar_entero(inicio, "inicio")
    fin_int = _validar_entero(fin, "fin")
    paso_int = _validar_entero(paso, "paso")

    if paso_int < 1:
        raise ErrorSeleccion(
            f"El paso del corte debe ser un entero >= 1 (se recibió paso={paso_int})."
        )
    if not (0 <= inicio_int < fin_int <= tabla.num_intervalos):
        raise ErrorSeleccion(
            f"Límites de corte inválidos ({inicio_int}:{fin_int}:{paso_int}) para una tabla "
            f"con {tabla.num_intervalos} filas; se requiere 0 <= inicio < fin <= {tabla.num_intervalos}."
        )

    indices_filas = tuple(range(inicio_int, fin_int, paso_int))
    filas_cortadas = tabla.matriz[inicio_int:fin_int:paso_int]
    indices_columnas, submatriz = _filtrar_columnas_desde_filas(
        tabla, filas_cortadas, columnas
    )
    return _construir_seleccion(tabla, indices_filas, indices_columnas, submatriz)


# Operador de indexación utilizado: corte (slicing) con paso entero positivo
# `P[inicio:fin:paso]` sobre filas (seguido de selección de columnas si se especifica subconjunto).


def seleccionar_por_umbral_potencia(
    tabla: TablaPotencias,
    umbral_w: float,
    columnas: Sequence[int] | np.ndarray | None = None,
) -> SeleccionPotencias:
    """Selecciona filas con potencia total >= umbral_w en la matriz original y luego columnas."""
    _validar_tabla(tabla)
    umbral = _validar_umbral(umbral_w)

    # Orden obligatorio en dos pasos:
    # 1. Sobre la matriz ORIGINAL completa, calcular la potencia total de cada fila
    #    sumando TODAS las columnas y construir la máscara booleana >= umbral_w.
    # 2. DESPUÉS de filtrar las filas con esa máscara, elegir las columnas solicitadas.
    potencias_totales_w = tabla.matriz.sum(axis=1)
    mascara_filas = potencias_totales_w >= umbral

    if not np.any(mascara_filas):
        potencia_maxima = float(np.max(potencias_totales_w))
        raise ErrorSeleccion(
            f"Selección vacía: ninguna fila tiene potencia total >= {umbral} W "
            f"(máximo en la tabla: {potencia_maxima} W)."
        )

    indices_filas = tuple(int(i) for i in np.flatnonzero(mascara_filas))
    filas_filtradas = tabla.matriz[mascara_filas]
    indices_columnas, submatriz = _filtrar_columnas_desde_filas(
        tabla, filas_filtradas, columnas
    )
    return _construir_seleccion(tabla, indices_filas, indices_columnas, submatriz)


# Operador de indexación utilizado: indexación por máscara booleana de filas
# (`P[mascara_filas]`) sobre la matriz original, seguida de selección de columnas (`[:, columnas]`).
