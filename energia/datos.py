"""Carga y validación de tablas de potencias desde archivos CSV."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Sequence

import numpy as np


class ErrorDatosPotencia(ValueError):
    """Excepción lanzada cuando una tabla de potencias o su CSV son inválidos."""


def _parsear_potencia(
    valor_crudo: str,
    fila_csv: int,
    indice_intervalo: int,
    indice_equipo: int,
    nombre_equipo: str,
) -> float:
    """Convierte una celda CSV a float validando dominio numérico y físico."""
    texto = valor_crudo.strip()
    ubicacion = (
        f"fila CSV {fila_csv} (intervalo {indice_intervalo}), "
        f"columna {indice_equipo} ('{nombre_equipo}')"
    )

    if not texto:
        raise ErrorDatosPotencia(f"Celda vacía en {ubicacion}.")

    # Python float() acepta guiones bajos (ej. "1_000"); se rechazan en CSV.
    if "_" in texto:
        raise ErrorDatosPotencia(
            f"Valor no numérico '{texto}' en {ubicacion}."
        )

    try:
        numero = float(texto)
    except ValueError as exc:
        raise ErrorDatosPotencia(
            f"Valor no numérico '{texto}' en {ubicacion}."
        ) from exc

    if not math.isfinite(numero):
        raise ErrorDatosPotencia(
            f"Valor no finito '{texto}' en {ubicacion}. "
            "Todas las potencias deben ser finitas."
        )

    if numero < 0.0:
        raise ErrorDatosPotencia(
            f"Potencia negativa ({numero}) en {ubicacion}. "
            "Todas las potencias deben ser mayores o iguales a 0 W."
        )

    return numero


def _validar_nombres_equipos(nombres_equipos: Sequence[str]) -> tuple[str, ...]:
    """Normaliza y valida la secuencia de nombres de equipos."""
    if isinstance(nombres_equipos, (str, bytes)):
        raise ErrorDatosPotencia(
            "Los nombres de equipos deben entregarse como una secuencia de textos."
        )

    nombres_limpios: list[str] = []
    for indice, nombre in enumerate(nombres_equipos):
        if not isinstance(nombre, str):
            raise ErrorDatosPotencia(
                f"El nombre del equipo en la columna {indice} debe ser texto."
            )
        limpio = nombre.strip()
        if not limpio:
            raise ErrorDatosPotencia(
                f"Nombre de equipo vacío en la columna {indice} del encabezado."
            )
        nombres_limpios.append(limpio)

    if not nombres_limpios:
        raise ErrorDatosPotencia(
            "La tabla debe contener al menos un equipo en el encabezado."
        )

    return tuple(nombres_limpios)


def _validar_matriz_potencias(
    matriz: np.ndarray | Sequence[Sequence[float]],
    num_equipos_esperado: int,
) -> np.ndarray:
    """Convierte y valida la matriz de potencias como arreglo 2D float64."""
    try:
        arreglo = np.array(matriz, dtype=np.float64, copy=True)
    except (TypeError, ValueError) as exc:
        raise ErrorDatosPotencia(
            "La matriz de potencias debe ser rectangular y contener solo valores numéricos."
        ) from exc

    if arreglo.ndim != 2:
        raise ErrorDatosPotencia(
            f"La matriz de potencias debe ser bidimensional (recibidas {arreglo.ndim} dimensiones)."
        )

    filas, columnas = arreglo.shape
    if filas == 0 or columnas == 0:
        raise ErrorDatosPotencia(
            "La tabla de potencias está vacía: debe tener al menos un intervalo y un equipo."
        )

    if columnas != num_equipos_esperado:
        raise ErrorDatosPotencia(
            f"Cantidad inconsistente de columnas: el encabezado define {num_equipos_esperado} "
            f"equipos, pero la matriz tiene {columnas} columnas."
        )

    if not np.all(np.isfinite(arreglo)):
        raise ErrorDatosPotencia(
            "La matriz de potencias contiene valores no finitos (NaN o infinito)."
        )

    if np.any(arreglo < 0.0):
        raise ErrorDatosPotencia(
            "La matriz de potencias contiene valores negativos; "
            "todas las potencias deben ser >= 0 W."
        )

    arreglo.setflags(write=False)
    return arreglo


class TablaPotencias:
    """Representa una tabla validada de potencias en vatios (W).

    Las filas corresponden a intervalos temporales identificados por índice base cero
    (0 .. N-1) y las columnas corresponden a los equipos nombrados en el encabezado.
    """

    def __init__(
        self,
        nombres_equipos: Sequence[str],
        matriz: np.ndarray | Sequence[Sequence[float]],
    ) -> None:
        """Inicializa la tabla validando encabezados, dimensiones y dominio físico."""
        self._nombres_equipos = _validar_nombres_equipos(nombres_equipos)
        self._matriz = _validar_matriz_potencias(matriz, len(self._nombres_equipos))

    @classmethod
    def desde_csv(
        cls,
        ruta_csv: str | Path,
        encoding: str = "utf-8-sig",
    ) -> TablaPotencias:
        """Carga y valida una tabla de potencias desde un archivo CSV."""
        ruta = Path(ruta_csv)
        if not ruta.exists():
            raise ErrorDatosPotencia(f"No existe el archivo CSV: '{ruta}'.")
        if not ruta.is_file():
            raise ErrorDatosPotencia(f"La ruta '{ruta}' no es un archivo regular.")

        try:
            with ruta.open("r", encoding=encoding, newline="") as archivo:
                filas = list(csv.reader(archivo))
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            raise ErrorDatosPotencia(
                f"No se pudo leer el archivo CSV '{ruta}': {exc}"
            ) from exc

        if not filas:
            raise ErrorDatosPotencia(f"El archivo CSV '{ruta}' está vacío.")

        encabezado = _validar_nombres_equipos(filas[0])
        num_equipos = len(encabezado)
        filas_datos = filas[1:]

        if not filas_datos:
            raise ErrorDatosPotencia(
                f"La tabla en '{ruta}' está vacía: solo contiene el encabezado sin filas de potencias."
            )

        matriz_datos: list[list[float]] = []
        for indice_intervalo, fila in enumerate(filas_datos):
            fila_csv = indice_intervalo + 2
            if len(fila) != num_equipos:
                raise ErrorDatosPotencia(
                    f"Tabla no rectangular en la fila CSV {fila_csv} (intervalo {indice_intervalo}): "
                    f"se esperaban {num_equipos} columnas y se encontraron {len(fila)}."
                )
            fila_numerica = [
                _parsear_potencia(
                    celda,
                    fila_csv=fila_csv,
                    indice_intervalo=indice_intervalo,
                    indice_equipo=indice_equipo,
                    nombre_equipo=encabezado[indice_equipo],
                )
                for indice_equipo, celda in enumerate(fila)
            ]
            matriz_datos.append(fila_numerica)

        return cls(encabezado, matriz_datos)

    @property
    def nombres_equipos(self) -> tuple[str, ...]:
        """Nombres de los equipos en el orden de las columnas (base cero)."""
        return self._nombres_equipos

    @property
    def matriz(self) -> np.ndarray:
        """Matriz 2D NumPy (float64, solo lectura) de potencias en W."""
        return self._matriz

    @property
    def num_intervalos(self) -> int:
        """Cantidad de intervalos (filas) de la tabla."""
        return int(self._matriz.shape[0])

    @property
    def num_equipos(self) -> int:
        """Cantidad de equipos (columnas) de la tabla."""
        return int(self._matriz.shape[1])

    @property
    def shape(self) -> tuple[int, int]:
        """Dimensiones de la matriz (num_intervalos, num_equipos)."""
        return (self.num_intervalos, self.num_equipos)

    def mapa_indices_equipos(self) -> dict[int, str]:
        """Devuelve la relación índice base cero -> nombre de equipo."""
        return {
            indice: nombre
            for indice, nombre in enumerate(self._nombres_equipos)
        }

    def __repr__(self) -> str:
        return (
            f"TablaPotencias(num_intervalos={self.num_intervalos}, "
            f"num_equipos={self.num_equipos}, equipos={list(self._nombres_equipos)!r})"
        )
