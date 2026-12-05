"""Interfaz gráfica Tkinter + Matplotlib del analizador de consumo eléctrico."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from energia.datos import ErrorDatosPotencia, TablaPotencias
from energia.indexadores import (
    ErrorSeleccion,
    SeleccionPotencias,
    seleccionar_filas_y_columnas,
    seleccionar_por_corte,
    seleccionar_por_umbral_potencia,
)
from energia.nucleo import ErrorNucleoCpp, NucleoCpp

_RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
_RUTA_DATA_POR_DEFECTO = _RAIZ_PROYECTO / "data"

MODOS_SELECCION = (
    ("listas", "Listas (filas y columnas)"),
    ("corte", "Corte [inicio:fin:paso]"),
    ("mascara", "Máscara (umbral en W)"),
)


def _parsear_lista_enteros(texto: str, nombre_campo: str) -> list[int]:
    """Convierte una cadena separada por comas en una lista de enteros."""
    limpio = texto.strip()
    if not limpio:
        return []

    indices: list[int] = []
    for token_crudo in limpio.split(","):
        token = token_crudo.strip()
        if not token:
            raise ValueError(
                f"Formato inválido en '{nombre_campo}': hay una coma sin índice."
            )
        try:
            indices.append(int(token))
        except ValueError as exc:
            raise ValueError(
                f"Valor no entero '{token}' en '{nombre_campo}'. "
                "Ingresa índices enteros base cero separados por comas."
            ) from exc
    return indices


def _parsear_columnas_opcionales(texto: str) -> list[int] | None:
    """Devuelve lista de índices si hay texto o None si se deja vacío."""
    limpio = texto.strip()
    if not limpio:
        return None
    return _parsear_lista_enteros(limpio, "columnas")


def _parsear_entero_obligatorio(texto: str, nombre_campo: str) -> int:
    """Convierte un campo de texto obligatorio a int."""
    limpio = texto.strip()
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        return int(limpio)
    except ValueError as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un número entero (se recibió '{limpio}')."
        ) from exc


def _parsear_real_obligatorio(texto: str, nombre_campo: str) -> float:
    """Convierte un campo de texto obligatorio a float."""
    limpio = texto.strip()
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    if "_" in limpio:
        raise ValueError(f"Valor numérico inválido '{limpio}' en '{nombre_campo}'.")
    try:
        return float(limpio)
    except ValueError as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un número real (se recibió '{limpio}')."
        ) from exc


def comparar_selecciones(
    seleccion_a: SeleccionPotencias,
    resultado_a: dict[str, Any],
    seleccion_b: SeleccionPotencias,
    resultado_b: dict[str, Any],
) -> dict[str, Any]:
    """Construye el resumen comparativo único de A, B y su diferencia (B - A)."""
    energia_a = float(resultado_a["energia_total_kwh"])
    costo_a = float(resultado_a["costo_cop"])
    energia_b = float(resultado_b["energia_total_kwh"])
    costo_b = float(resultado_b["costo_cop"])

    return {
        "A": {
            "etiqueta": "Selección A",
            "filas": list(seleccion_a.indices_filas),
            "indices_columnas": list(seleccion_a.indices_columnas),
            "equipos": list(seleccion_a.nombres_equipos),
            "energia_total_kwh": energia_a,
            "costo_cop": costo_a,
        },
        "B": {
            "etiqueta": "Selección B",
            "filas": list(seleccion_b.indices_filas),
            "indices_columnas": list(seleccion_b.indices_columnas),
            "equipos": list(seleccion_b.nombres_equipos),
            "energia_total_kwh": energia_b,
            "costo_cop": costo_b,
        },
        "diferencia": {
            "etiqueta": "Diferencia (B - A)",
            "filas": "-",
            "equipos": "-",
            "energia_total_kwh": energia_b - energia_a,
            "costo_cop": costo_b - costo_a,
        },
    }


def _formatear_submatriz_texto(seleccion: SeleccionPotencias) -> str:
    """Formatea una submatriz con índices de fila originales y nombres de equipos."""
    encabezados = ["Fila"] + [
        f"{nombre} [{idx}]"
        for idx, nombre in zip(seleccion.indices_columnas, seleccion.nombres_equipos)
    ]
    filas_texto = [
        [str(idx_fila)] + [f"{float(valor):.2f}" for valor in fila]
        for idx_fila, fila in zip(seleccion.indices_filas, seleccion.submatriz)
    ]

    anchos = [
        max(len(encabezados[col]), *(len(fila[col]) for fila in filas_texto))
        for col in range(len(encabezados))
    ]

    def _alinear(celdas: list[str]) -> str:
        partes = [celdas[0].rjust(anchos[0])]
        for col in range(1, len(celdas)):
            partes.append(celdas[col].rjust(anchos[col]))
        return " | ".join(partes)

    separador = "-+-".join("-" * ancho for ancho in anchos)
    lineas = [_alinear(encabezados), separador]
    lineas.extend(_alinear(fila) for fila in filas_texto)
    return "\n".join(lineas)


def _formatear_energia_equipos_texto(
    seleccion_a: SeleccionPotencias,
    resultado_a: dict[str, Any],
    seleccion_b: SeleccionPotencias,
    resultado_b: dict[str, Any],
) -> str:
    """Formatea el desglose de energía por equipo (kWh) y totales para A y B."""

    def _bloque(nombre: str, sel: SeleccionPotencias, res: dict[str, Any]) -> list[str]:
        lineas = [
            f"{nombre} | Filas: {list(sel.indices_filas)} | "
            f"Energía total: {res['energia_total_kwh']:.6g} kWh | "
            f"Costo: {res['costo_cop']:.2f} COP"
        ]
        for idx_col, equipo, energia_j in zip(
            sel.indices_columnas,
            sel.nombres_equipos,
            res["energia_por_equipo_kwh"],
        ):
            lineas.append(f"  - [{idx_col}] {equipo}: {energia_j:.6g} kWh")
        return lineas

    secciones = _bloque("Selección A", seleccion_a, resultado_a)
    secciones.append("")
    secciones.extend(_bloque("Selección B", seleccion_b, resultado_b))
    return "\n".join(secciones)


def _escribir_texto_solo_lectura(widget: tk.Text, contenido: str) -> None:
    """Reemplaza el contenido de un widget Text manteniendo estado solo lectura."""
    widget.configure(state="normal")
    widget.delete("1.0", tk.END)
    widget.insert("1.0", contenido)
    widget.configure(state="disabled")


def _exportar_json_completo(
    ruta_salida: Path,
    analisis: dict[str, Any],
    ruta_csv_origen: Path | None,
) -> None:
    """Exporta a JSON los resultados completos de C++ para A y B y su comparación."""
    sel_a: SeleccionPotencias = analisis["seleccion_a"]
    sel_b: SeleccionPotencias = analisis["seleccion_b"]
    res_a: dict[str, Any] = analisis["resultado_a"]
    res_b: dict[str, Any] = analisis["resultado_b"]
    comparacion = comparar_selecciones(sel_a, res_a, sel_b, res_b)

    payload = {
        "archivo_origen": str(ruta_csv_origen) if ruta_csv_origen is not None else None,
        "motor": analisis["motor"],
        "dt_h": analisis["dt_h"],
        "tarifa_cop_kwh": analisis["tarifa_cop_kwh"],
        "seleccion_a": {
            "indices_filas": list(sel_a.indices_filas),
            "indices_columnas": list(sel_a.indices_columnas),
            "equipos": list(sel_a.nombres_equipos),
            "submatriz_w": sel_a.submatriz.tolist(),
            "resultado_cpp": res_a,
        },
        "seleccion_b": {
            "indices_filas": list(sel_b.indices_filas),
            "indices_columnas": list(sel_b.indices_columnas),
            "equipos": list(sel_b.nombres_equipos),
            "submatriz_w": sel_b.submatriz.tolist(),
            "resultado_cpp": res_b,
        },
        "comparacion_a_vs_b": comparacion,
    }
    ruta_salida.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _exportar_csv_comparativa(ruta_salida: Path, analisis: dict[str, Any]) -> None:
    """Exporta a CSV una única tabla con la comparativa A vs B."""
    comparacion = comparar_selecciones(
        analisis["seleccion_a"],
        analisis["resultado_a"],
        analisis["seleccion_b"],
        analisis["resultado_b"],
    )
    with ruta_salida.open("w", encoding="utf-8", newline="") as archivo:
        escritor = csv.writer(archivo)
        escritor.writerow(
            ["Seleccion", "Filas (base 0)", "Equipos", "Energia total (kWh)", "Costo (COP)"]
        )
        for clave in ("A", "B", "diferencia"):
            fila = comparacion[clave]
            filas_texto = (
                ", ".join(str(idx) for idx in fila["filas"])
                if isinstance(fila["filas"], list)
                else str(fila["filas"])
            )
            equipos_texto = (
                ", ".join(fila["equipos"])
                if isinstance(fila["equipos"], list)
                else str(fila["equipos"])
            )
            escritor.writerow(
                [
                    fila["etiqueta"],
                    filas_texto,
                    equipos_texto,
                    f"{fila['energia_total_kwh']:.6g}",
                    f"{fila['costo_cop']:.2f}",
                ]
            )


class VentanaEnergia(tk.Tk):
    """Ventana principal de la aplicación de análisis de consumo eléctrico."""

    def __init__(self) -> None:
        super().__init__()
        self.title("Análisis de Consumo Eléctrico — Núcleo C++")
        self.geometry("1100x700")
        self.minsize(980, 620)

        self._nucleo = NucleoCpp()
        self._tabla: TablaPotencias | None = None
        self._ruta_csv: Path | None = None
        self._ultimo_analisis: dict[str, Any] | None = None

        self._var_archivo = tk.StringVar(value="Sin archivo CSV cargado")
        self._var_dt = tk.StringVar(value="1.0")
        self._var_tarifa = tk.StringVar(value="800")
        self._var_motor = tk.StringVar(value="Motor C++: pendiente de ejecución")

        self._paneles: dict[str, dict[str, Any]] = {}

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        """Construye los controles de carga, parámetros, selecciones y resultados."""
        contenedor = ttk.Frame(self, padding=10)
        contenedor.pack(fill="both", expand=True)
        contenedor.columnconfigure(0, weight=1)
        contenedor.rowconfigure(2, weight=1)

        # 1. Barra superior: carga de CSV, parámetros físicos y botón de ejecución
        barra_superior = ttk.LabelFrame(
            contenedor,
            text="Archivo y parámetros globales",
            padding=8,
        )
        barra_superior.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        barra_superior.columnconfigure(1, weight=1)

        ttk.Button(
            barra_superior,
            text="Cargar CSV...",
            command=self._al_cargar_csv,
        ).grid(row=0, column=0, padx=(0, 8))

        ttk.Label(
            barra_superior,
            textvariable=self._var_archivo,
            anchor="w",
        ).grid(row=0, column=1, sticky="ew", padx=(0, 12))

        ttk.Label(barra_superior, text="dt (h):").grid(row=0, column=2, padx=(0, 4))
        ttk.Entry(
            barra_superior,
            textvariable=self._var_dt,
            width=8,
        ).grid(row=0, column=3, padx=(0, 10))

        ttk.Label(barra_superior, text="Tarifa (COP/kWh):").grid(row=0, column=4, padx=(0, 4))
        ttk.Entry(
            barra_superior,
            textvariable=self._var_tarifa,
            width=10,
        ).grid(row=0, column=5, padx=(0, 12))

        ttk.Button(
            barra_superior,
            text="Ejecutar núcleo C++",
            command=self._al_ejecutar_nucleo,
        ).grid(row=0, column=6, padx=(0, 8))

        ttk.Button(
            barra_superior,
            text="Exportar resultados...",
            command=self._al_exportar_resultados,
        ).grid(row=0, column=7)

        # 2. Zona media: mapa índice -> equipo y paneles de selección A y B
        zona_media = ttk.Frame(contenedor)
        zona_media.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        zona_media.columnconfigure(0, weight=1)
        zona_media.columnconfigure(1, weight=2)
        zona_media.columnconfigure(2, weight=2)

        marco_equipos = ttk.LabelFrame(
            zona_media,
            text="Equipos (índice base 0 -> nombre)",
            padding=6,
        )
        marco_equipos.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        marco_equipos.rowconfigure(0, weight=1)
        marco_equipos.columnconfigure(0, weight=1)

        self._tree_equipos = ttk.Treeview(
            marco_equipos,
            columns=("indice", "equipo"),
            show="headings",
            height=6,
        )
        self._tree_equipos.heading("indice", text="Índice")
        self._tree_equipos.heading("equipo", text="Equipo")
        self._tree_equipos.column("indice", width=55, anchor="center", stretch=False)
        self._tree_equipos.column("equipo", width=150, anchor="w")
        self._tree_equipos.grid(row=0, column=0, sticky="nsew")

        scroll_equipos = ttk.Scrollbar(
            marco_equipos,
            orient="vertical",
            command=self._tree_equipos.yview,
        )
        scroll_equipos.grid(row=0, column=1, sticky="ns")
        self._tree_equipos.configure(yscrollcommand=scroll_equipos.set)

        self._crear_panel_seleccion(
            zona_media,
            clave="A",
            titulo="Selección A",
            columna_grid=1,
            modo_inicial="listas",
            filas_inicial="0, 2",
            columnas_inicial="0, 2",
            umbral_inicial="350",
        )
        self._crear_panel_seleccion(
            zona_media,
            clave="B",
            titulo="Selección B",
            columna_grid=2,
            modo_inicial="mascara",
            filas_inicial="0, 1",
            columnas_inicial="",
            umbral_inicial="350",
        )

        # 3. Zona inferior: resultados comparativos, energía por equipo y submatrices
        cuaderno = ttk.Notebook(contenedor)
        cuaderno.grid(row=2, column=0, sticky="nsew")
        self._cuaderno_resultados = cuaderno

        tab_comparacion = ttk.Frame(cuaderno, padding=8)
        tab_comparacion.columnconfigure(0, weight=1)
        tab_comparacion.rowconfigure(3, weight=1)
        cuaderno.add(tab_comparacion, text="Comparación A vs B y energía por equipo")

        ttk.Label(
            tab_comparacion,
            textvariable=self._var_motor,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self._tree_comparacion = ttk.Treeview(
            tab_comparacion,
            columns=("seleccion", "filas", "equipos", "energia", "costo"),
            show="headings",
            height=4,
        )
        self._tree_comparacion.heading("seleccion", text="Selección")
        self._tree_comparacion.heading("filas", text="Filas (base 0)")
        self._tree_comparacion.heading("equipos", text="Equipos")
        self._tree_comparacion.heading("energia", text="Energía total (kWh)")
        self._tree_comparacion.heading("costo", text="Costo (COP)")
        self._tree_comparacion.column("seleccion", width=150, anchor="w", stretch=False)
        self._tree_comparacion.column("filas", width=160, anchor="w")
        self._tree_comparacion.column("equipos", width=340, anchor="w")
        self._tree_comparacion.column("energia", width=160, anchor="e", stretch=False)
        self._tree_comparacion.column("costo", width=150, anchor="e", stretch=False)
        self._tree_comparacion.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(
            tab_comparacion,
            text="Energía por equipo (kWh):",
            anchor="w",
        ).grid(row=2, column=0, sticky="ew", pady=(0, 4))

        marco_energia = ttk.Frame(tab_comparacion)
        marco_energia.grid(row=3, column=0, sticky="nsew")
        marco_energia.columnconfigure(0, weight=1)
        marco_energia.rowconfigure(0, weight=1)

        self._texto_energia_equipos = tk.Text(
            marco_energia,
            height=7,
            wrap="word",
            font=("TkFixedFont", 10),
            state="disabled",
        )
        self._texto_energia_equipos.grid(row=0, column=0, sticky="nsew")
        scroll_energia = ttk.Scrollbar(
            marco_energia,
            orient="vertical",
            command=self._texto_energia_equipos.yview,
        )
        scroll_energia.grid(row=0, column=1, sticky="ns")
        self._texto_energia_equipos.configure(yscrollcommand=scroll_energia.set)

        tab_submatrices = ttk.Frame(cuaderno, padding=8)
        tab_submatrices.columnconfigure(0, weight=1)
        tab_submatrices.columnconfigure(1, weight=1)
        tab_submatrices.rowconfigure(0, weight=1)
        cuaderno.add(tab_submatrices, text="Submatrices seleccionadas")

        self._texto_submatriz_a = self._crear_visor_submatriz(
            tab_submatrices,
            titulo="Submatriz Selección A",
            columna_grid=0,
        )
        self._texto_submatriz_b = self._crear_visor_submatriz(
            tab_submatrices,
            titulo="Submatriz Selección B",
            columna_grid=1,
        )

        tab_grafica = ttk.Frame(cuaderno, padding=8)
        tab_grafica.columnconfigure(0, weight=1)
        tab_grafica.rowconfigure(0, weight=1)
        cuaderno.add(tab_grafica, text="Gráfica")

        self._figura = Figure(figsize=(8.5, 3.2), dpi=100)
        self._ejes = self._figura.add_subplot(111)
        self._canvas_grafica = FigureCanvasTkAgg(self._figura, master=tab_grafica)
        self._canvas_grafica.get_tk_widget().grid(row=0, column=0, sticky="nsew")
        self._limpiar_grafica()

    def _crear_visor_submatriz(
        self,
        parent: ttk.Frame,
        titulo: str,
        columna_grid: int,
    ) -> tk.Text:
        """Crea un cuadro Text de solo lectura con scroll para mostrar una submatriz."""
        marco = ttk.LabelFrame(parent, text=titulo, padding=6)
        marco.grid(
            row=0,
            column=columna_grid,
            sticky="nsew",
            padx=(0, 6) if columna_grid == 0 else (6, 0),
        )
        marco.columnconfigure(0, weight=1)
        marco.rowconfigure(0, weight=1)

        texto = tk.Text(
            marco,
            wrap="none",
            font=("TkFixedFont", 10),
            state="disabled",
        )
        texto.grid(row=0, column=0, sticky="nsew")

        scroll_y = ttk.Scrollbar(marco, orient="vertical", command=texto.yview)
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x = ttk.Scrollbar(marco, orient="horizontal", command=texto.xview)
        scroll_x.grid(row=1, column=0, sticky="ew")
        texto.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        return texto

    def _crear_panel_seleccion(
        self,
        parent: ttk.Frame,
        clave: str,
        titulo: str,
        columna_grid: int,
        modo_inicial: str,
        filas_inicial: str,
        columnas_inicial: str,
        umbral_inicial: str,
    ) -> None:
        """Construye un panel de selección parametrizado (A o B) sin duplicar lógica."""
        marco = ttk.LabelFrame(parent, text=titulo, padding=8)
        marco.grid(
            row=0,
            column=columna_grid,
            sticky="nsew",
            padx=(0, 8) if columna_grid == 1 else (0, 0),
        )
        marco.columnconfigure(1, weight=1)

        var_modo = tk.StringVar(value=modo_inicial)
        var_filas = tk.StringVar(value=filas_inicial)
        var_inicio = tk.StringVar(value="0")
        var_fin = tk.StringVar(value="4")
        var_paso = tk.StringVar(value="2")
        var_umbral = tk.StringVar(value=umbral_inicial)
        var_columnas = tk.StringVar(value=columnas_inicial)

        fila_radios = ttk.Frame(marco)
        fila_radios.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        for idx, (valor_modo, etiqueta_modo) in enumerate(MODOS_SELECCION):
            ttk.Radiobutton(
                fila_radios,
                text=etiqueta_modo,
                value=valor_modo,
                variable=var_modo,
                command=lambda k=clave: self._actualizar_estado_panel(k),
            ).grid(row=0, column=idx, sticky="w", padx=(0, 8))

        ttk.Label(marco, text="Filas (ej. 0, 2):").grid(row=1, column=0, sticky="w", pady=2)
        entry_filas = ttk.Entry(marco, textvariable=var_filas)
        entry_filas.grid(row=1, column=1, sticky="ew", pady=2)

        ttk.Label(marco, text="Corte (inicio / fin / paso):").grid(row=2, column=0, sticky="w", pady=2)
        marco_corte = ttk.Frame(marco)
        marco_corte.grid(row=2, column=1, sticky="ew", pady=2)
        entry_inicio = ttk.Entry(marco_corte, textvariable=var_inicio, width=6)
        entry_inicio.pack(side="left", padx=(0, 4))
        entry_fin = ttk.Entry(marco_corte, textvariable=var_fin, width=6)
        entry_fin.pack(side="left", padx=(0, 4))
        entry_paso = ttk.Entry(marco_corte, textvariable=var_paso, width=6)
        entry_paso.pack(side="left")

        ttk.Label(marco, text="Umbral potencia (W):").grid(row=3, column=0, sticky="w", pady=2)
        entry_umbral = ttk.Entry(marco, textvariable=var_umbral)
        entry_umbral.grid(row=3, column=1, sticky="ew", pady=2)

        ttk.Label(marco, text="Columnas opc. (vacío = todas):").grid(row=4, column=0, sticky="w", pady=2)
        entry_columnas = ttk.Entry(marco, textvariable=var_columnas)
        entry_columnas.grid(row=4, column=1, sticky="ew", pady=2)

        self._paneles[clave] = {
            "modo": var_modo,
            "filas": var_filas,
            "inicio": var_inicio,
            "fin": var_fin,
            "paso": var_paso,
            "umbral": var_umbral,
            "columnas": var_columnas,
            "widgets_listas": [entry_filas],
            "widgets_corte": [entry_inicio, entry_fin, entry_paso],
            "widgets_mascara": [entry_umbral],
            "widget_columnas": entry_columnas,
        }
        self._actualizar_estado_panel(clave)

    def _actualizar_estado_panel(self, clave: str) -> None:
        """Habilita solo los campos correspondientes al modo activo en un panel."""
        panel = self._paneles[clave]
        modo = panel["modo"].get()
        mapa = {
            "listas": "widgets_listas",
            "corte": "widgets_corte",
            "mascara": "widgets_mascara",
        }
        for modo_iter, clave_widgets in mapa.items():
            estado = "normal" if modo_iter == modo else "disabled"
            for widget in panel[clave_widgets]:
                widget.configure(state=estado)

    def _construir_seleccion_desde_panel(self, clave: str) -> SeleccionPotencias:
        """Aplica el indexador correspondiente según los valores del panel indicado."""
        assert self._tabla is not None
        panel = self._paneles[clave]
        modo = panel["modo"].get()
        columnas_opc = _parsear_columnas_opcionales(panel["columnas"].get())
        panel = self._paneles[clave]
        modo = panel["modo"].get()

        try:
            columnas_opc = _parsear_columnas_opcionales(panel["columnas"].get())
    
            if modo == "listas":
                filas = _parsear_lista_enteros(panel["filas"].get(), f"Filas ({clave})")
                columnas = (
                    list(range(self._tabla.num_equipos))
                    if columnas_opc is None
                    else columnas_opc
                )
                return seleccionar_filas_y_columnas(self._tabla, filas, columnas)

            if modo == "corte":
                inicio = _parsear_entero_obligatorio(panel["inicio"].get(), f"Inicio ({clave})")
                fin = _parsear_entero_obligatorio(panel["fin"].get(), f"Fin ({clave})")
                paso = _parsear_entero_obligatorio(panel["paso"].get(), f"Paso ({clave})")
                return seleccionar_por_corte(
                    self._tabla,
                    inicio=inicio,
                    fin=fin,
                    paso=paso,
                    columnas=columnas_opc,
                )

            if modo == "mascara":
                umbral = _parsear_real_obligatorio(panel["umbral"].get(), f"Umbral ({clave})")
                return seleccionar_por_umbral_potencia(
                    self._tabla,
                    umbral_w=umbral,
                    columnas=columnas_opc,
                )
        except (ErrorSeleccion, ValueError) as exc:
            raise ErrorSeleccion(f"Selección {clave}: {exc}") from exc

        raise ErrorSeleccion(f"Modo de selección desconocido en {clave}: '{modo}'.")

    def _limpiar_grafica(self) -> None:
        """Restablece la gráfica Matplotlib a su estado vacío con ejes y unidades."""
        self._ejes.clear()
        self._ejes.set_title("Potencia total por intervalo (Selección A vs Selección B)")
        self._ejes.set_xlabel("Índice de intervalo (base 0)")
        self._ejes.set_ylabel("Potencia total (W)")
        self._ejes.grid(True, linestyle=":", alpha=0.6)
        self._figura.tight_layout()
        self._canvas_grafica.draw_idle()

    def _actualizar_grafica(
        self,
        seleccion_a: SeleccionPotencias,
        resultado_a: dict[str, Any],
        seleccion_b: SeleccionPotencias,
        resultado_b: dict[str, Any],
    ) -> None:
        """Dibuja la potencia total por intervalo (W) de A y B frente al índice original."""
        self._ejes.clear()
        indices_a = list(seleccion_a.indices_filas)
        potencias_a = list(resultado_a["potencia_total_por_intervalo_w"])
        indices_b = list(seleccion_b.indices_filas)
        potencias_b = list(resultado_b["potencia_total_por_intervalo_w"])

        self._ejes.plot(
            indices_a,
            potencias_a,
            marker="o",
            linewidth=1.8,
            label="Selección A",
        )
        self._ejes.plot(
            indices_b,
            potencias_b,
            marker="s",
            linestyle="--",
            linewidth=1.8,
            label="Selección B",
        )

        ticks_x = sorted(set(indices_a) | set(indices_b))
        self._ejes.set_xticks(ticks_x)
        self._ejes.set_title("Potencia total por intervalo (Selección A vs Selección B)")
        self._ejes.set_xlabel("Índice de intervalo (base 0)")
        self._ejes.set_ylabel("Potencia total (W)")
        self._ejes.grid(True, linestyle=":", alpha=0.6)
        self._ejes.legend(loc="best")
        self._figura.tight_layout()
        self._canvas_grafica.draw_idle()

    def _limpiar_resultados(self) -> None:
        """Limpia los resultados mostrados cuando se carga una tabla nueva."""
        self._ultimo_analisis = None
        self._var_motor.set("Motor C++: pendiente de ejecución")
        for item in self._tree_comparacion.get_children():
            self._tree_comparacion.delete(item)
        _escribir_texto_solo_lectura(self._texto_energia_equipos, "")
        _escribir_texto_solo_lectura(self._texto_submatriz_a, "")
        _escribir_texto_solo_lectura(self._texto_submatriz_b, "")
        self._limpiar_grafica()

    def _actualizar_mapa_equipos(self) -> None:
        """Actualiza la tabla de referencia índice base cero -> nombre de equipo."""
        for item in self._tree_equipos.get_children():
            self._tree_equipos.delete(item)
        if self._tabla is None:
            return
        for indice, nombre in self._tabla.mapa_indices_equipos().items():
            self._tree_equipos.insert("", "end", values=(indice, nombre))

    def _al_cargar_csv(self) -> None:
        """Evento del botón 'Cargar CSV...': lee y valida el archivo mediante TablaPotencias."""
        directorio_inicial = (
            str(_RUTA_DATA_POR_DEFECTO)
            if _RUTA_DATA_POR_DEFECTO.is_dir()
            else str(_RAIZ_PROYECTO)
        )
        ruta_texto = filedialog.askopenfilename(
            parent=self,
            title="Seleccionar archivo CSV de potencias",
            initialdir=directorio_inicial,
            filetypes=[("Archivos CSV", "*.csv"), ("Todos los archivos", "*.*")],
        )
        if not ruta_texto:
            return

        ruta = Path(ruta_texto)
        try:
            tabla = TablaPotencias.desde_csv(ruta)
        except ErrorDatosPotencia as exc:
            messagebox.showerror("Error al cargar CSV", str(exc), parent=self)
            return

        self._tabla = tabla
        self._ruta_csv = ruta
        self._var_archivo.set(
            f"{ruta.name} ({tabla.num_intervalos} intervalos × {tabla.num_equipos} equipos)"
        )
        for panel in self._paneles.values():
            panel["fin"].set(str(tabla.num_intervalos))
        self._actualizar_mapa_equipos()
        self._limpiar_resultados()

    def _al_ejecutar_nucleo(self) -> None:
        """Evento del botón 'Ejecutar núcleo C++': valida selecciones, invoca C++ y muestra resultados."""
        if self._tabla is None:
            messagebox.showerror(
                "Sin datos",
                "Primero carga un archivo CSV válido usando el botón 'Cargar CSV...'.",
                parent=self,
            )
            return

        try:
            seleccion_a = self._construir_seleccion_desde_panel("A")
            seleccion_b = self._construir_seleccion_desde_panel("B")
        except ErrorSeleccion as exc:
            messagebox.showerror("Error en la selección", str(exc), parent=self)
            return

        dt_texto = self._var_dt.get().strip()
        tarifa_texto = self._var_tarifa.get().strip()

        try:
            resultado_a = self._nucleo.calcular(seleccion_a, dt_texto, tarifa_texto)
            resultado_b = self._nucleo.calcular(seleccion_b, dt_texto, tarifa_texto)
        except ErrorNucleoCpp as exc:
            messagebox.showerror("Error del núcleo C++", str(exc), parent=self)
            return

        comparacion = comparar_selecciones(seleccion_a, resultado_a, seleccion_b, resultado_b)
        self._ultimo_analisis = {
            "dt_h": resultado_a["dt_h"],
            "tarifa_cop_kwh": resultado_a["tarifa_cop_kwh"],
            "motor": resultado_a["motor"],
            "seleccion_a": seleccion_a,
            "resultado_a": resultado_a,
            "seleccion_b": seleccion_b,
            "resultado_b": resultado_b,
            "comparacion": comparacion,
        }

        self._mostrar_resultados(
            seleccion_a=seleccion_a,
            resultado_a=resultado_a,
            seleccion_b=seleccion_b,
            resultado_b=resultado_b,
            comparacion=comparacion,
        )

    def _mostrar_resultados(
        self,
        seleccion_a: SeleccionPotencias,
        resultado_a: dict[str, Any],
        seleccion_b: SeleccionPotencias,
        resultado_b: dict[str, Any],
        comparacion: dict[str, Any],
    ) -> None:
        """Actualiza la tabla comparativa, la energía por equipo y los visores de submatriz."""
        self._var_motor.set(
            f"Motor C++: {resultado_a['motor']} | "
            f"dt = {resultado_a['dt_h']:g} h | "
            f"Tarifa = {resultado_a['tarifa_cop_kwh']:g} COP/kWh"
        )

        for item in self._tree_comparacion.get_children():
            self._tree_comparacion.delete(item)

        for clave in ("A", "B", "diferencia"):
            fila = comparacion[clave]
            filas_str = (
                ", ".join(str(i) for i in fila["filas"])
                if isinstance(fila["filas"], list)
                else str(fila["filas"])
            )
            equipos_str = (
                ", ".join(fila["equipos"])
                if isinstance(fila["equipos"], list)
                else str(fila["equipos"])
            )
            self._tree_comparacion.insert(
                "",
                "end",
                values=(
                    fila["etiqueta"],
                    filas_str,
                    equipos_str,
                    f"{fila['energia_total_kwh']:.6g}",
                    f"{fila['costo_cop']:.2f}",
                ),
            )

        _escribir_texto_solo_lectura(
            self._texto_energia_equipos,
            _formatear_energia_equipos_texto(
                seleccion_a,
                resultado_a,
                seleccion_b,
                resultado_b,
            ),
        )
        _escribir_texto_solo_lectura(
            self._texto_submatriz_a,
            _formatear_submatriz_texto(seleccion_a),
        )
        _escribir_texto_solo_lectura(
            self._texto_submatriz_b,
            _formatear_submatriz_texto(seleccion_b),
        )
        self._actualizar_grafica(
            seleccion_a=seleccion_a,
            resultado_a=resultado_a,
            seleccion_b=seleccion_b,
            resultado_b=resultado_b,
        )

    def _al_exportar_resultados(self) -> None:
        """Evento del botón 'Exportar resultados...': guarda resultados en JSON o CSV."""
        if self._ultimo_analisis is None:
            messagebox.showwarning(
                "Sin resultados para exportar",
                "Primero carga un archivo CSV y pulsa 'Ejecutar núcleo C++' antes de exportar.",
                parent=self,
            )
            return

        ruta_texto = filedialog.asksaveasfilename(
            parent=self,
            title="Exportar resultados",
            defaultextension=".json",
            filetypes=[
                ("Archivo JSON (*.json)", "*.json"),
                ("Tabla comparativa CSV (*.csv)", "*.csv"),
            ],
        )
        if not ruta_texto:
            return

        ruta = Path(ruta_texto)
        extension = ruta.suffix.lower()
        try:
            if extension == ".csv":
                _exportar_csv_comparativa(ruta, self._ultimo_analisis)
            elif extension in ("", ".json"):
                if extension == "":
                    ruta = ruta.with_suffix(".json")
                _exportar_json_completo(ruta, self._ultimo_analisis, self._ruta_csv)
            else:
                raise ValueError(
                    f"Extensión '{ruta.suffix}' no soportada. Usa '.json' o '.csv'."
                )
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror("Error al exportar", str(exc), parent=self)
            return

        messagebox.showinfo(
            "Exportación completada",
            f"Resultados exportados correctamente en:\n{ruta}",
            parent=self,
        )


def main() -> None:
    """Inicia el bucle principal de la interfaz gráfica."""
    app = VentanaEnergia()
    app.mainloop()


if __name__ == "__main__":
    main()
