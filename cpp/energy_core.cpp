#include <cctype>
#include <cmath>
#include <cstddef>
#include <exception>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

// Identificador del motor exigido por docs/CONTRATO.md para trazabilidad.
constexpr const char* kMotorId = "energy_core 1.0 (C++17)";

// Elimina '\r' final para tolerar archivos generados con saltos de linea CRLF (\r\n).
void limpiar_cr(std::string& linea) {
    if (!linea.empty() && linea.back() == '\r') {
        linea.pop_back();
    }
}

// Recorta espacios y tabulaciones unicamente en los extremos de un token.
std::string recortar_extremos(const std::string& texto) {
    std::size_t inicio = 0;
    while (inicio < texto.size() && (texto[inicio] == ' ' || texto[inicio] == '\t')) {
        ++inicio;
    }
    std::size_t fin = texto.size();
    while (fin > inicio && (texto[fin - 1] == ' ' || texto[fin - 1] == '\t')) {
        --fin;
    }
    return texto.substr(inicio, fin - inicio);
}

// Verifica que el token sea un numero decimal valido con punto como separador.
// Rechaza explicitamente notacion hexadecimal (0x...), espacios internos,
// texto no numerico, NaN, inf y cadenas vacias.
bool es_decimal_valido(const std::string& token) {
    if (token.empty()) {
        return false;
    }

    std::size_t i = 0;
    if (token[i] == '+' || token[i] == '-') {
        ++i;
        if (i >= token.size()) {
            return false;
        }
    }

    bool tiene_digito_mantisa = false;
    bool tiene_punto = false;

    while (i < token.size()) {
        const char ch = token[i];
        if (std::isdigit(static_cast<unsigned char>(ch))) {
            tiene_digito_mantisa = true;
            ++i;
        } else if (ch == '.') {
            if (tiene_punto) {
                return false;
            }
            tiene_punto = true;
            ++i;
        } else if (ch == 'e' || ch == 'E') {
            break;
        } else {
            // Rechaza letras (incluyendo 'x'/'X' de 0x10, 'n' de NaN, 'i' de inf),
            // espacios internos, comas y simbolos inesperados.
            return false;
        }
    }

    if (!tiene_digito_mantisa) {
        return false;
    }

    // Si hay parte exponente, exige al menos un digito despues de e/E y signo opcional.
    if (i < token.size() && (token[i] == 'e' || token[i] == 'E')) {
        ++i;
        if (i < token.size() && (token[i] == '+' || token[i] == '-')) {
            ++i;
        }
        bool tiene_digito_exp = false;
        while (i < token.size()) {
            if (!std::isdigit(static_cast<unsigned char>(token[i]))) {
                return false;
            }
            tiene_digito_exp = true;
            ++i;
        }
        if (!tiene_digito_exp) {
            return false;
        }
    }

    return i == token.size();
}

// Parsea un numero real estricto y comprueba que sea finito.
double parsear_real_estricto(const std::string& crudo, const std::string& contexto) {
    const std::string token = recortar_extremos(crudo);
    if (!es_decimal_valido(token)) {
        throw std::runtime_error("Valor numerico decimal invalido en " + contexto + ": '" + token + "'");
    }

    std::size_t consumidos = 0;
    double valor = 0.0;
    try {
        valor = std::stod(token, &consumidos);
    } catch (const std::out_of_range&) {
        throw std::runtime_error("Valor fuera de rango numerico (overflow/underflow) en " + contexto + ": '" + token + "'");
    } catch (const std::invalid_argument&) {
        throw std::runtime_error("No se pudo interpretar el numero en " + contexto + ": '" + token + "'");
    }

    if (consumidos != token.size() || !std::isfinite(valor)) {
        throw std::runtime_error("Valor no finito o mal formado en " + contexto + ": '" + token + "'");
    }

    return valor;
}

// Parsea un entero estricto positivo para dimensiones de la matriz.
std::size_t parsear_entero_positivo(const std::string& crudo, const std::string& nombre) {
    const std::string token = recortar_extremos(crudo);
    if (token.empty()) {
        throw std::runtime_error("Falta el valor entero para '" + nombre + "'");
    }

    std::size_t i = 0;
    if (token[i] == '+' || token[i] == '-') {
        ++i;
    }
    if (i >= token.size()) {
        throw std::runtime_error("Valor entero invalido para '" + nombre + "': '" + token + "'");
    }
    for (; i < token.size(); ++i) {
        if (!std::isdigit(static_cast<unsigned char>(token[i]))) {
            throw std::runtime_error("Valor entero invalido para '" + nombre + "': '" + token + "'");
        }
    }

    std::size_t consumidos = 0;
    long long valor = 0;
    try {
        valor = std::stoll(token, &consumidos, 10);
    } catch (const std::exception&) {
        throw std::runtime_error("Valor entero fuera de rango para '" + nombre + "': '" + token + "'");
    }

    if (consumidos != token.size()) {
        throw std::runtime_error("Texto inesperado en '" + nombre + "': '" + token + "'");
    }
    if (valor <= 0) {
        throw std::runtime_error("'" + nombre + "' debe ser un entero mayor que 0 (se recibio " + std::to_string(valor) + ")");
    }
    if (static_cast<unsigned long long>(valor) > std::numeric_limits<std::size_t>::max()) {
        throw std::runtime_error("'" + nombre + "' excede el tamano maximo soportado");
    }

    return static_cast<std::size_t>(valor);
}

// Lee una linea obligatoria del encabezado y valida su prefijo exacto "clave=".
std::string leer_valor_encabezado(std::ifstream& entrada, const std::string& clave) {
    std::string linea;
    if (!std::getline(entrada, linea)) {
        throw std::runtime_error("Encabezado incompleto: se esperaba la linea '" + clave + "=...'");
    }
    limpiar_cr(linea);

    const std::string prefijo = clave + "=";
    if (linea.rfind(prefijo, 0) != 0) {
        throw std::runtime_error("Encabezado mal formado: se esperaba '" + prefijo + "...' y se recibio '" + linea + "'");
    }
    return linea.substr(prefijo.size());
}

// Divide una fila por ',' conservando campos vacios (ej. "100,200," -> 3 tokens, ultimo vacio).
std::vector<std::string> dividir_por_coma(const std::string& linea) {
    std::vector<std::string> celdas;
    std::size_t inicio = 0;
    while (true) {
        const std::size_t pos = linea.find(',', inicio);
        if (pos == std::string::npos) {
            celdas.push_back(linea.substr(inicio));
            break;
        }
        celdas.push_back(linea.substr(inicio, pos - inicio));
        inicio = pos + 1;
    }
    return celdas;
}

// Escapa caracteres especiales para producir cadenas JSON validas.
std::string escapar_json(const std::string& texto) {
    std::ostringstream out;
    for (unsigned char ch : texto) {
        switch (ch) {
            case '"':  out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\b': out << "\\b";  break;
            case '\f': out << "\\f";  break;
            case '\n': out << "\\n";  break;
            case '\r': out << "\\r";  break;
            case '\t': out << "\\t";  break;
            default:
                if (ch < 0x20) {
                    out << "\\u"
                        << std::hex << std::setw(4) << std::setfill('0')
                        << static_cast<int>(ch)
                        << std::dec;
                } else {
                    out << static_cast<char>(ch);
                }
                break;
        }
    }
    return out.str();
}

// Formatea un double evitando "-0" y preservando precision IEEE-754 suficiente.
std::string formatear_numero(double valor) {
    if (valor == 0.0) {
        valor = 0.0;  // Normaliza -0.0 a 0.0.
    }
    std::ostringstream oss;
    oss << std::setprecision(15) << valor;
    return oss.str();
}

struct DatosEntrada {
    double dt = 0.0;
    double tarifa = 0.0;
    std::size_t filas = 0;
    std::size_t columnas = 0;
    std::vector<double> matriz;  // Almacenamiento contiguo row-major: i * columnas + j
};

struct ResultadoCalculo {
    std::vector<double> energia_por_equipo_kwh;
    double energia_total_kwh = 0.0;
    double costo_cop = 0.0;
    std::vector<double> potencia_total_por_intervalo_w;
};

DatosEntrada leer_y_validar_entrada(const std::string& ruta_entrada) {
    std::ifstream entrada(ruta_entrada);
    if (!entrada.is_open()) {
        throw std::runtime_error("No se pudo abrir el archivo de entrada: " + ruta_entrada);
    }

    DatosEntrada datos;

    // 1. Lectura y validacion del encabezado en el orden exacto del contrato.
    const std::string raw_dt = leer_valor_encabezado(entrada, "dt");
    const std::string raw_tarifa = leer_valor_encabezado(entrada, "tarifa");
    const std::string raw_filas = leer_valor_encabezado(entrada, "filas");
    const std::string raw_columnas = leer_valor_encabezado(entrada, "columnas");

    datos.dt = parsear_real_estricto(raw_dt, "dt");
    if (datos.dt <= 0.0) {
        throw std::runtime_error("dt debe ser estrictamente mayor que 0 (se recibio " + formatear_numero(datos.dt) + ")");
    }

    datos.tarifa = parsear_real_estricto(raw_tarifa, "tarifa");
    if (datos.tarifa < 0.0) {
        throw std::runtime_error("La tarifa no puede ser negativa (se recibio " + formatear_numero(datos.tarifa) + ")");
    }

    datos.filas = parsear_entero_positivo(raw_filas, "filas");
    datos.columnas = parsear_entero_positivo(raw_columnas, "columnas");

    // Previene desbordamiento al calcular filas * columnas.
    if (datos.filas > std::numeric_limits<std::size_t>::max() / datos.columnas) {
        throw std::runtime_error("Las dimensiones de la matriz exceden el limite de memoria");
    }
    datos.matriz.resize(datos.filas * datos.columnas);

    // 2. Lectura de exactamente 'filas' filas de la matriz.
    std::string linea;
    for (std::size_t i = 0; i < datos.filas; ++i) {
        if (!std::getline(entrada, linea)) {
            throw std::runtime_error(
                "La tabla esta vacia o tiene menos filas (" + std::to_string(i) +
                ") que las declaradas en filas=" + std::to_string(datos.filas)
            );
        }
        limpiar_cr(linea);

        if (recortar_extremos(linea).empty()) {
            throw std::runtime_error("Fila " + std::to_string(i) + " vacia en la matriz de potencias");
        }

        const std::vector<std::string> celdas = dividir_por_coma(linea);
        if (celdas.size() != datos.columnas) {
            throw std::runtime_error(
                "Tabla no rectangular en fila " + std::to_string(i) + ": se esperaban " +
                std::to_string(datos.columnas) + " columnas y se recibieron " +
                std::to_string(celdas.size())
            );
        }

        for (std::size_t j = 0; j < datos.columnas; ++j) {
            const std::string contexto = "celda (" + std::to_string(i) + ", " + std::to_string(j) + ")";
            const double potencia = parsear_real_estricto(celdas[j], contexto);
            if (potencia < 0.0) {
                throw std::runtime_error(
                    "Potencia negativa en " + contexto + ": " + formatear_numero(potencia)
                );
            }
            datos.matriz[i * datos.columnas + j] = potencia;
        }
    }

    // 3. Verifica que no existan filas adicionales despues de las declaradas.
    std::size_t filas_extra = 0;
    while (std::getline(entrada, linea)) {
        ++filas_extra;
    }
    if (filas_extra > 0) {
        throw std::runtime_error(
            "La cantidad de filas en el archivo (" + std::to_string(datos.filas + filas_extra) +
            ") difiere de la declarada en filas=" + std::to_string(datos.filas)
        );
    }

    return datos;
}

ResultadoCalculo calcular_consumo(const DatosEntrada& datos) {
    ResultadoCalculo res;
    res.energia_por_equipo_kwh.assign(datos.columnas, 0.0);
    res.potencia_total_por_intervalo_w.assign(datos.filas, 0.0);

    // Factor de conversion: W * h / 1000 = kWh.
    // Cada fila conserva intacta su duracion dt sin importar si proviene de filas no contiguas.
    const double factor_kwh = datos.dt / 1000.0;

    std::vector<double> suma_potencia_por_equipo(datos.columnas, 0.0);
    for (std::size_t i = 0; i < datos.filas; ++i) {
        double suma_fila = 0.0;
        const std::size_t base = i * datos.columnas;
        for (std::size_t j = 0; j < datos.columnas; ++j) {
            const double p = datos.matriz[base + j];
            suma_fila += p;
            suma_potencia_por_equipo[j] += p;
        }
        if (!std::isfinite(suma_fila)) {
            throw std::runtime_error("Desbordamiento numerico al sumar la potencia del intervalo " + std::to_string(i));
        }
        res.potencia_total_por_intervalo_w[i] = suma_fila;
    }

    double energia_total = 0.0;
    for (std::size_t j = 0; j < datos.columnas; ++j) {
        const double energia_equipo = factor_kwh * suma_potencia_por_equipo[j];
        if (!std::isfinite(energia_equipo)) {
            throw std::runtime_error("Desbordamiento numerico al calcular la energia del equipo " + std::to_string(j));
        }
        res.energia_por_equipo_kwh[j] = energia_equipo;
        energia_total += energia_equipo;
    }

    if (!std::isfinite(energia_total)) {
        throw std::runtime_error("Desbordamiento numerico al calcular la energia total");
    }
    res.energia_total_kwh = energia_total;

    res.costo_cop = datos.tarifa * res.energia_total_kwh;
    if (!std::isfinite(res.costo_cop)) {
        throw std::runtime_error("Desbordamiento numerico al calcular el costo total");
    }

    return res;
}

void escribir_arreglo_json(std::ostream& out, const std::vector<double>& valores) {
    out << "[";
    for (std::size_t idx = 0; idx < valores.size(); ++idx) {
        if (idx > 0) {
            out << ", ";
        }
        out << formatear_numero(valores[idx]);
    }
    out << "]";
}

void escribir_salida_exito(const std::string& ruta_salida,
                           const DatosEntrada& datos,
                           const ResultadoCalculo& res) {
    std::ofstream salida(ruta_salida);
    if (!salida.is_open()) {
        throw std::runtime_error("No se pudo abrir el archivo de salida para escritura: " + ruta_salida);
    }

    salida << "{\n"
           << "  \"ok\": true,\n"
           << "  \"motor\": \"" << escapar_json(kMotorId) << "\",\n"
           << "  \"filas\": " << datos.filas << ",\n"
           << "  \"columnas\": " << datos.columnas << ",\n"
           << "  \"dt_h\": " << formatear_numero(datos.dt) << ",\n"
           << "  \"tarifa_cop_kwh\": " << formatear_numero(datos.tarifa) << ",\n"
           << "  \"energia_por_equipo_kwh\": ";
    escribir_arreglo_json(salida, res.energia_por_equipo_kwh);
    salida << ",\n"
           << "  \"energia_total_kwh\": " << formatear_numero(res.energia_total_kwh) << ",\n"
           << "  \"costo_cop\": " << formatear_numero(res.costo_cop) << ",\n"
           << "  \"potencia_total_por_intervalo_w\": ";
    escribir_arreglo_json(salida, res.potencia_total_por_intervalo_w);
    salida << "\n}\n";

    salida.flush();
    if (!salida) {
        throw std::runtime_error("Error de escritura al guardar el archivo JSON: " + ruta_salida);
    }
}

void escribir_salida_error(const std::string& ruta_salida, const std::string& mensaje) {
    if (ruta_salida.empty()) {
        return;
    }
    std::ofstream salida(ruta_salida);
    if (!salida.is_open()) {
        std::cerr << "Advertencia: tampoco se pudo escribir el JSON de error en " << ruta_salida << "\n";
        return;
    }
    salida << "{\"ok\": false, \"error\": \"" << escapar_json(mensaje) << "\"}\n";
}

}  // namespace

int main(int argc, char* argv[]) {
    if (argc != 3) {
        const std::string mensaje = "Uso esperado: energy_core <entrada.txt> <salida.json>";
        std::cerr << "Error: " << mensaje << "\n";
        return 1;
    }

    const std::string ruta_entrada = argv[1];
    const std::string ruta_salida = argv[2];

    try {
        const DatosEntrada datos = leer_y_validar_entrada(ruta_entrada);
        const ResultadoCalculo res = calcular_consumo(datos);
        escribir_salida_exito(ruta_salida, datos, res);
        return 0;
    } catch (const std::exception& ex) {
        const std::string mensaje = ex.what();
        std::cerr << "Error: " << mensaje << "\n";
        escribir_salida_error(ruta_salida, mensaje);
        return 1;
    } catch (...) {
        const std::string mensaje = "Error interno no identificado en energy_core";
        std::cerr << "Error: " << mensaje << "\n";
        escribir_salida_error(ruta_salida, mensaje);
        return 1;
    }
}
