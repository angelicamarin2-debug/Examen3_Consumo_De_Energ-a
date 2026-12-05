"""Puente de comunicación entre Python y el núcleo de cálculo en C++."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Sequence

import numpy as np

from energia.indexadores import SeleccionPotencias

COMANDO_COMPILACION_CONTRATO = (
    "g++ -std=c++17 -O2 cpp/energy_core.cpp -o build/energy_core"
)
_RUTA_EJECUTABLE_POR_DEFECTO = (
    Path(__file__).resolve().parent.parent / "build" / "energy_core"
)


class ErrorNucleoCpp(RuntimeError):
    """Excepción lanzada cuando falla el ejecutable C++ o reporta ok = false."""


def _formatear_escalar(valor: Any) -> str:
    """Convierte un valor escalar a texto plano preservando escalares NumPy."""
    if isinstance(valor, (np.bool_, bool)):
        return str(bool(valor))
    if isinstance(valor, np.integer):
        return str(int(valor))
    if isinstance(valor, np.floating):
        return str(float(valor))
    return str(valor)


def _extraer_filas_submatriz(submatriz: Any) -> tuple[int, int, list[list[Any]]]:
    """Extrae dimensiones y filas crudas sin validar ni recalcular el dominio físico."""
    datos = submatriz.submatriz if isinstance(submatriz, SeleccionPotencias) else submatriz

    if isinstance(datos, np.ndarray):
        if datos.ndim > 2:
            raise ErrorNucleoCpp(
                f"La submatriz debe ser bidimensional (recibidas {datos.ndim} dimensiones)."
            )
        if datos.ndim == 0:
            return 0, 0, []
        if datos.ndim == 1:
            fila = datos.tolist()
            return (1, len(fila), [fila]) if fila else (0, 0, [])
        num_filas, num_columnas = int(datos.shape[0]), int(datos.shape[1])
        filas = [datos[i, :].tolist() for i in range(num_filas)]
        return num_filas, num_columnas, filas

    if isinstance(datos, (str, bytes)) or not isinstance(datos, Sequence):
        raise ErrorNucleoCpp(
            "La submatriz debe ser un SeleccionPotencias, un arreglo NumPy 2D "
            "o una secuencia bidimensional."
        )

    filas_lista: list[list[Any]] = []
    for fila in datos:
        if isinstance(fila, (str, bytes)) or not isinstance(fila, Sequence):
            raise ErrorNucleoCpp("Cada fila de la submatriz debe ser una secuencia de valores.")
        filas_lista.append(list(fila))

    num_filas = len(filas_lista)
    num_columnas = len(filas_lista[0]) if num_filas > 0 else 0
    return num_filas, num_columnas, filas_lista


def _serializar_entrada(submatriz: Any, dt: Any, tarifa: Any) -> str:
    """Construye el texto de entrada según la sección 3 de docs/CONTRATO.md."""
    num_filas, num_columnas, filas = _extraer_filas_submatriz(submatriz)
    lineas = [
        f"dt={_formatear_escalar(dt)}",
        f"tarifa={_formatear_escalar(tarifa)}",
        f"filas={num_filas}",
        f"columnas={num_columnas}",
    ]
    for fila in filas:
        lineas.append(",".join(_formatear_escalar(celda) for celda in fila))
    return "\n".join(lineas) + "\n"


class NucleoCpp:
    """Cliente de ejecución por subproceso para el binario `build/energy_core`."""

    def __init__(
        self,
        ruta_ejecutable: str | Path | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        """Configura la ruta del ejecutable C++ y el tiempo límite de espera."""
        self._ruta_ejecutable = (
            _RUTA_EJECUTABLE_POR_DEFECTO
            if ruta_ejecutable is None
            else Path(ruta_ejecutable)
        )
        self._timeout_s = float(timeout_s)

    @property
    def ruta_ejecutable(self) -> Path:
        """Ruta del ejecutable compilado del núcleo C++."""
        return self._ruta_ejecutable

    def _verificar_ejecutable(self) -> None:
        """Verifica que el binario C++ exista y pueda ejecutarse."""
        if not self._ruta_ejecutable.exists() or not self._ruta_ejecutable.is_file():
            raise ErrorNucleoCpp(
                f"No existe el ejecutable del núcleo C++ en '{self._ruta_ejecutable}'. "
                f"Compílalo con:\n  {COMANDO_COMPILACION_CONTRATO}"
            )
        if not os.access(self._ruta_ejecutable, os.X_OK):
            raise ErrorNucleoCpp(
                f"El archivo '{self._ruta_ejecutable}' no tiene permiso de ejecución. "
                f"Vuelve a compilarlo con:\n  {COMANDO_COMPILACION_CONTRATO}"
            )

    def calcular(
        self,
        submatriz: SeleccionPotencias | np.ndarray | Sequence[Sequence[Any]],
        dt: float,
        tarifa: float,
    ) -> dict[str, Any]:
        """Envía la submatriz, dt y tarifa al binario C++ y devuelve el JSON como dict.

        No repite validaciones de dominio ni realiza cálculos físicos en Python:
        toda validación numérica/estructural y todo cálculo provienen de `energy_core`.
        """
        self._verificar_ejecutable()
        contenido_entrada = _serializar_entrada(submatriz, dt, tarifa)

        with tempfile.TemporaryDirectory(prefix="energy_core_") as directorio_temporal:
            ruta_temp = Path(directorio_temporal)
            ruta_entrada = ruta_temp / "entrada.txt"
            ruta_salida = ruta_temp / "salida.json"
            ruta_entrada.write_text(contenido_entrada, encoding="utf-8")

            try:
                proceso = subprocess.run(
                    [str(self._ruta_ejecutable), str(ruta_entrada), str(ruta_salida)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                    timeout=self._timeout_s,
                )
            except subprocess.TimeoutExpired as exc:
                raise ErrorNucleoCpp(
                    f"El núcleo C++ excedió el tiempo límite de {self._timeout_s} s."
                ) from exc
            except OSError as exc:
                raise ErrorNucleoCpp(
                    f"No se pudo ejecutar el núcleo C++ '{self._ruta_ejecutable}': {exc}"
                ) from exc

            if not ruta_salida.exists():
                detalle = (
                    proceso.stderr.strip()
                    or proceso.stdout.strip()
                    or "no generó salida"
                )
                raise ErrorNucleoCpp(
                    f"El núcleo C++ falló (código {proceso.returncode}) sin escribir "
                    f"el JSON de salida: {detalle}"
                )

            try:
                resultado = json.loads(ruta_salida.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ErrorNucleoCpp(
                    f"No se pudo leer o parsear el JSON devuelto por C++: {exc}"
                ) from exc

            if not isinstance(resultado, dict):
                raise ErrorNucleoCpp(
                    "La salida JSON del núcleo C++ debe ser un objeto JSON."
                )

            if not resultado.get("ok", False):
                mensaje_error = (
                    resultado.get("error")
                    or proceso.stderr.strip()
                    or "Error reportado por el núcleo C++."
                )
                raise ErrorNucleoCpp(str(mensaje_error))

            if proceso.returncode != 0:
                raise ErrorNucleoCpp(
                    f"El núcleo C++ terminó con código {proceso.returncode} "
                    "a pesar de devolver ok=true."
                )

            if "motor" not in resultado:
                raise ErrorNucleoCpp(
                    "La respuesta del núcleo C++ no incluye el campo obligatorio 'motor'."
                )

            return resultado
