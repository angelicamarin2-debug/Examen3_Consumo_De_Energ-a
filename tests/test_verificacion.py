"""Pruebas de verificación de integración Python-C++ para el analizador de consumo eléctrico.

Nota de ejecución:
Como la carpeta `tests/` no contiene `__init__.py`, las pruebas se descubren y
ejecutan desde la raíz del repositorio con:
    cd ~/examen3 && python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np

from energia.datos import ErrorDatosPotencia, TablaPotencias
from energia.indexadores import (
    ErrorSeleccion,
    SeleccionPotencias,
    seleccionar_filas_y_columnas,
    seleccionar_por_corte,
    seleccionar_por_umbral_potencia,
)
from energia.nucleo import COMANDO_COMPILACION_CONTRATO, ErrorNucleoCpp, NucleoCpp


RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
RUTA_EJEMPLO_CSV = RAIZ_PROYECTO / "data" / "ejemplo.csv"
RUTA_FUENTE_CPP = RAIZ_PROYECTO / "cpp" / "energy_core.cpp"
RUTA_BINARIO_CPP = RAIZ_PROYECTO / "build" / "energy_core"

DT_ESTANDAR_H = 1.0
TARIFA_ESTANDAR_COP = 800.0


def _asegurar_binario_cpp() -> None:
    """Verifica que `build/energy_core` exista o lo compila desde `cpp/energy_core.cpp`."""
    if RUTA_BINARIO_CPP.exists() and RUTA_BINARIO_CPP.is_file() and os.access(RUTA_BINARIO_CPP, os.X_OK):
        return

    if not RUTA_FUENTE_CPP.is_file():
        raise RuntimeError(
            f"No existe el binario '{RUTA_BINARIO_CPP}' ni su código fuente '{RUTA_FUENTE_CPP}'."
        )

    RUTA_BINARIO_CPP.parent.mkdir(parents=True, exist_ok=True)
    comando = [
        "g++",
        "-std=c++17",
        "-O2",
        str(RUTA_FUENTE_CPP),
        "-o",
        str(RUTA_BINARIO_CPP),
    ]
    try:
        proceso = subprocess.run(
            comando,
            cwd=str(RAIZ_PROYECTO),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(
            f"No existe '{RUTA_BINARIO_CPP}' y no se pudo invocar g++ para compilarlo ({exc}). "
            f"Compílalo manualmente con:\n  {COMANDO_COMPILACION_CONTRATO}"
        ) from exc

    if proceso.returncode != 0 or not RUTA_BINARIO_CPP.is_file():
        detalle = proceso.stderr.strip() or proceso.stdout.strip() or "sin detalles"
        raise RuntimeError(
            f"Falló la compilación de '{RUTA_BINARIO_CPP}' (código {proceso.returncode}): {detalle}\n"
            f"Comando esperado:\n  {COMANDO_COMPILACION_CONTRATO}"
        )


class TestVerificacionConsumoElectrico(unittest.TestCase):
    """Casos de verificación end-to-end usando el núcleo compilado C++ (`NucleoCpp`)."""

    @classmethod
    def setUpClass(cls) -> None:
        _asegurar_binario_cpp()
        cls.nucleo = NucleoCpp(ruta_ejecutable=RUTA_BINARIO_CPP)
        cls.tabla = TablaPotencias.desde_csv(RUTA_EJEMPLO_CSV)

    def _assert_calculo_cpp(
        self,
        resultado: dict,
        filas_esperadas: int,
        columnas_esperadas: int,
        energia_equipos_esperada: list[float],
        energia_total_esperada: float,
        costo_esperado: float,
        potencias_intervalo_esperadas: list[float],
    ) -> None:
        """Comprueba que la respuesta provenga del motor C++ y coincida con los esperados."""
        self.assertIs(resultado.get("ok"), True)
        self.assertEqual(resultado.get("motor"), "energy_core 1.0 (C++17)")
        self.assertEqual(resultado.get("filas"), filas_esperadas)
        self.assertEqual(resultado.get("columnas"), columnas_esperadas)
        self.assertAlmostEqual(resultado.get("dt_h"), DT_ESTANDAR_H, places=9)
        self.assertAlmostEqual(resultado.get("tarifa_cop_kwh"), TARIFA_ESTANDAR_COP, places=9)

        energias_obtenidas = resultado.get("energia_por_equipo_kwh")
        self.assertEqual(len(energias_obtenidas), len(energia_equipos_esperada))
        for obtenida, esperada in zip(energias_obtenidas, energia_equipos_esperada):
            self.assertAlmostEqual(obtenida, esperada, places=9)

        self.assertAlmostEqual(resultado.get("energia_total_kwh"), energia_total_esperada, places=9)
        self.assertAlmostEqual(resultado.get("costo_cop"), costo_esperado, places=9)

        potencias_obtenidas = resultado.get("potencia_total_por_intervalo_w")
        self.assertEqual(len(potencias_obtenidas), len(potencias_intervalo_esperadas))
        for obtenida, esperada in zip(potencias_obtenidas, potencias_intervalo_esperadas):
            self.assertAlmostEqual(obtenida, esperada, places=9)

    def _resumir_seleccion_con_cpp(self, seleccion: SeleccionPotencias) -> dict:
        """Calcula con `NucleoCpp` y construye el resumen trazable de una selección."""
        resultado = self.nucleo.calcular(seleccion, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self.assertIs(resultado.get("ok"), True)
        self.assertEqual(resultado.get("motor"), "energy_core 1.0 (C++17)")
        return {
            "filas": seleccion.indices_filas,
            "equipos": seleccion.nombres_equipos,
            "energia_kwh": resultado["energia_total_kwh"],
            "costo_cop": resultado["costo_cop"],
            "motor": resultado["motor"],
        }

    def test_01_caso_obligatorio_matriz_completa(self) -> None:
        """Caso 1: matriz completa de ejemplo.csv (A=0.4, B=0.6, C=0.2, total=1.2 kWh, 960 COP)."""
        seleccion = seleccionar_filas_y_columnas(self.tabla, [0, 1, 2, 3], [0, 1, 2])
        resultado = self.nucleo.calcular(seleccion, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self._assert_calculo_cpp(
            resultado,
            filas_esperadas=4,
            columnas_esperadas=3,
            energia_equipos_esperada=[0.4, 0.6, 0.2],
            energia_total_esperada=1.2,
            costo_esperado=960.0,
            potencias_intervalo_esperadas=[300.0, 350.0, 400.0, 150.0],
        )

    def test_02_filas_0_2_y_columnas_0_2(self) -> None:
        """Caso 2: filas [0, 2] y columnas [0, 2] -> [[100, 0], [0, 100]], 0.2 kWh, 160 COP."""
        seleccion = seleccionar_filas_y_columnas(self.tabla, [0, 2], [0, 2])
        self.assertEqual(seleccion.indices_filas, (0, 2))
        self.assertEqual(seleccion.indices_columnas, (0, 2))
        self.assertEqual(seleccion.nombres_equipos, ("Equipo A", "Equipo C"))
        np.testing.assert_allclose(seleccion.submatriz, [[100.0, 0.0], [0.0, 100.0]])

        resultado = self.nucleo.calcular(seleccion, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self._assert_calculo_cpp(
            resultado,
            filas_esperadas=2,
            columnas_esperadas=2,
            energia_equipos_esperada=[0.1, 0.1],
            energia_total_esperada=0.2,
            costo_esperado=160.0,
            potencias_intervalo_esperadas=[100.0, 100.0],
        )

    def test_03_corte_0_4_2(self) -> None:
        """Caso 3: corte [0:4:2] selecciona las filas 0 y 2 conservando dt = 1 h por fila."""
        seleccion = seleccionar_por_corte(self.tabla, inicio=0, fin=4, paso=2)
        self.assertEqual(seleccion.indices_filas, (0, 2))
        self.assertEqual(seleccion.indices_columnas, (0, 1, 2))
        np.testing.assert_allclose(
            seleccion.submatriz,
            [[100.0, 200.0, 0.0], [0.0, 300.0, 100.0]],
        )

        resultado = self.nucleo.calcular(seleccion, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self._assert_calculo_cpp(
            resultado,
            filas_esperadas=2,
            columnas_esperadas=3,
            energia_equipos_esperada=[0.1, 0.5, 0.1],
            energia_total_esperada=0.7,
            costo_esperado=560.0,
            potencias_intervalo_esperadas=[300.0, 400.0],
        )

    def test_04_mascara_350_w_sobre_matriz_original(self) -> None:
        """Caso 4: máscara >= 350 W sobre la matriz original -> filas 1 y 2; 0.75 kWh y 600 COP."""
        seleccion = seleccionar_por_umbral_potencia(self.tabla, umbral_w=350.0)
        self.assertEqual(seleccion.indices_filas, (1, 2))
        self.assertEqual(seleccion.indices_columnas, (0, 1, 2))

        resultado = self.nucleo.calcular(seleccion, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self._assert_calculo_cpp(
            resultado,
            filas_esperadas=2,
            columnas_esperadas=3,
            energia_equipos_esperada=[0.2, 0.4, 0.15],
            energia_total_esperada=0.75,
            costo_esperado=600.0,
            potencias_intervalo_esperadas=[350.0, 400.0],
        )

        # Verifica el orden en dos pasos: aunque se pida solo Equipo A, el umbral se evalúa primero
        # sobre la suma de TODAS las columnas de la matriz original.
        seleccion_col_a = seleccionar_por_umbral_potencia(
            self.tabla,
            umbral_w=350.0,
            columnas=[0],
        )
        self.assertEqual(seleccion_col_a.indices_filas, (1, 2))
        self.assertEqual(seleccion_col_a.nombres_equipos, ("Equipo A",))
        resultado_col_a = self.nucleo.calcular(seleccion_col_a, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self._assert_calculo_cpp(
            resultado_col_a,
            filas_esperadas=2,
            columnas_esperadas=1,
            energia_equipos_esperada=[0.2],
            energia_total_esperada=0.2,
            costo_esperado=160.0,
            potencias_intervalo_esperadas=[200.0, 0.0],
        )

    def test_05_comparacion_dos_selecciones(self) -> None:
        """Caso 5: comparación de dos selecciones con filas, equipos, energía y costo desde C++."""
        sel_1 = seleccionar_filas_y_columnas(self.tabla, [0, 2], [0, 2])
        sel_2 = seleccionar_por_umbral_potencia(self.tabla, umbral_w=350.0)

        resumen_1 = self._resumir_seleccion_con_cpp(sel_1)
        resumen_2 = self._resumir_seleccion_con_cpp(sel_2)

        self.assertEqual(resumen_1["filas"], (0, 2))
        self.assertEqual(resumen_1["equipos"], ("Equipo A", "Equipo C"))
        self.assertAlmostEqual(resumen_1["energia_kwh"], 0.2, places=9)
        self.assertAlmostEqual(resumen_1["costo_cop"], 160.0, places=9)

        self.assertEqual(resumen_2["filas"], (1, 2))
        self.assertEqual(resumen_2["equipos"], ("Equipo A", "Equipo B", "Equipo C"))
        self.assertAlmostEqual(resumen_2["energia_kwh"], 0.75, places=9)
        self.assertAlmostEqual(resumen_2["costo_cop"], 600.0, places=9)

        self.assertAlmostEqual(resumen_2["energia_kwh"] - resumen_1["energia_kwh"], 0.55, places=9)
        self.assertAlmostEqual(resumen_2["costo_cop"] - resumen_1["costo_cop"], 440.0, places=9)

    def test_06_un_solo_dato_matriz_1x1(self) -> None:
        """Caso 6: matriz 1x1 procesada por el núcleo C++."""
        tabla_1x1 = TablaPotencias(["Equipo Unico"], [[500.0]])
        seleccion = seleccionar_filas_y_columnas(tabla_1x1, [0], [0])
        resultado = self.nucleo.calcular(seleccion, DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)
        self._assert_calculo_cpp(
            resultado,
            filas_esperadas=1,
            columnas_esperadas=1,
            energia_equipos_esperada=[0.5],
            energia_total_esperada=0.5,
            costo_esperado=400.0,
            potencias_intervalo_esperadas=[500.0],
        )

    def test_07_seleccion_vacia_rechazada(self) -> None:
        """Caso 7: toda selección vacía debe rechazarse en indexadores y en el núcleo C++."""
        with self.assertRaises(ErrorSeleccion):
            seleccionar_filas_y_columnas(self.tabla, [], [0])
        with self.assertRaises(ErrorSeleccion):
            seleccionar_filas_y_columnas(self.tabla, [0], [])
        with self.assertRaises(ErrorSeleccion):
            seleccionar_por_corte(self.tabla, 0, 4, 2, columnas=[])
        with self.assertRaises(ErrorSeleccion):
            seleccionar_por_umbral_potencia(self.tabla, umbral_w=500.0)
        with self.assertRaises(ErrorSeleccion):
            seleccionar_por_umbral_potencia(self.tabla, umbral_w=350.0, columnas=[])
        with self.assertRaises(ErrorNucleoCpp):
            self.nucleo.calcular([], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP)

    def test_08a_entradas_invalidas_nucleo_cpp(self) -> None:
        """Caso 8a: C++ rechaza dt <= 0, tarifa < 0, potencias < 0, NaN, texto, no rectangular y vacía."""
        casos_invalidos = [
            ("dt cero", [[100.0]], 0.0, TARIFA_ESTANDAR_COP),
            ("dt negativo", [[100.0]], -0.5, TARIFA_ESTANDAR_COP),
            ("dt NaN", [[100.0]], float("nan"), TARIFA_ESTANDAR_COP),
            ("tarifa negativa", [[100.0]], DT_ESTANDAR_H, -10.0),
            ("tarifa NaN", [[100.0]], DT_ESTANDAR_H, float("nan")),
            ("potencia negativa", [[-50.0]], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
            ("potencia NaN", [[float("nan")]], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
            ("valor de texto", [["abc"]], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
            ("numero con sufijo texto", [["12abc"]], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
            ("tabla no rectangular", [[100.0, 200.0], [300.0]], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
            ("tabla vacía sin filas", [], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
            ("tabla vacía sin columnas", [[]], DT_ESTANDAR_H, TARIFA_ESTANDAR_COP),
        ]
        for nombre, submatriz, dt, tarifa in casos_invalidos:
            with self.subTest(caso=nombre):
                with self.assertRaises(ErrorNucleoCpp):
                    self.nucleo.calcular(submatriz, dt, tarifa)

    def test_08b_entradas_invalidas_tabla_y_csv(self) -> None:
        """Caso 8b: TablaPotencias y CSV rechazan tabla vacía, no rectangular, texto, NaN y negativos."""
        casos_csv = [
            ("csv vacío", ""),
            ("csv solo encabezado", "Equipo A,Equipo B\n"),
            ("csv no rectangular", "Equipo A,Equipo B\n100,200\n300\n"),
            ("csv con texto", "Equipo A,Equipo B\n100,abc\n"),
            ("csv con NaN", "Equipo A,Equipo B\n100,NaN\n"),
            ("csv con potencia negativa", "Equipo A,Equipo B\n100,-5\n"),
        ]
        with tempfile.TemporaryDirectory(prefix="test_csv_") as dir_temp:
            for idx, (nombre, contenido) in enumerate(casos_csv):
                with self.subTest(caso=nombre):
                    ruta = Path(dir_temp) / f"invalido_{idx}.csv"
                    ruta.write_text(contenido, encoding="utf-8")
                    with self.assertRaises(ErrorDatosPotencia):
                        TablaPotencias.desde_csv(ruta)

        with self.subTest(caso="TablaPotencias vacía"):
            with self.assertRaises(ErrorDatosPotencia):
                TablaPotencias(["Equipo A"], [])
        with self.subTest(caso="TablaPotencias no rectangular"):
            with self.assertRaises(ErrorDatosPotencia):
                TablaPotencias(["Equipo A", "Equipo B"], [[100.0, 200.0], [300.0]])
        with self.subTest(caso="TablaPotencias NaN"):
            with self.assertRaises(ErrorDatosPotencia):
                TablaPotencias(["Equipo A"], [[float("nan")]])
        with self.subTest(caso="TablaPotencias potencia negativa"):
            with self.assertRaises(ErrorDatosPotencia):
                TablaPotencias(["Equipo A"], [[-1.0]])

    def test_08c_indices_y_cortes_invalidos(self) -> None:
        """Caso 8c: indexadores rechazan índices fuera de rango, paso 0/negativo y límites inválidos."""
        with self.subTest(caso="fila negativa"):
            with self.assertRaises(ErrorSeleccion):
                seleccionar_filas_y_columnas(self.tabla, [-1], [0])
        with self.subTest(caso="fila >= N"):
            with self.assertRaises(ErrorSeleccion):
                seleccionar_filas_y_columnas(self.tabla, [4], [0])
        with self.subTest(caso="columna negativa"):
            with self.assertRaises(ErrorSeleccion):
                seleccionar_filas_y_columnas(self.tabla, [0], [-1])
        with self.subTest(caso="columna >= M"):
            with self.assertRaises(ErrorSeleccion):
                seleccionar_filas_y_columnas(self.tabla, [0], [3])
        with self.subTest(caso="columna fuera de rango en corte"):
            with self.assertRaises(ErrorSeleccion):
                seleccionar_por_corte(self.tabla, 0, 2, 1, columnas=[3])
        with self.subTest(caso="columna fuera de rango en máscara"):
            with self.assertRaises(ErrorSeleccion):
                seleccionar_por_umbral_potencia(self.tabla, 350.0, columnas=[3])

        cortes_invalidos = [
            ("paso 0", 0, 4, 0),
            ("paso negativo", 0, 4, -1),
            ("inicio negativo", -1, 2, 1),
            ("inicio igual a fin", 2, 2, 1),
            ("inicio mayor que fin", 3, 1, 1),
            ("fin mayor que N", 0, 5, 1),
        ]
        for nombre, inicio, fin, paso in cortes_invalidos:
            with self.subTest(caso=nombre):
                with self.assertRaises(ErrorSeleccion):
                    seleccionar_por_corte(self.tabla, inicio, fin, paso)


if __name__ == "__main__":
    unittest.main()
