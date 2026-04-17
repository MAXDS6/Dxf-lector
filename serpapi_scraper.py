import os
import time
import re
import pandas as pd
from dotenv import load_dotenv
from serpapi import GoogleSearch
from thefuzz import fuzz

# Cargar variables de entorno
load_dotenv()
SERPAPI_KEY = os.getenv("SERPAPI_KEY")

if not SERPAPI_KEY:
    raise ValueError("No se encontró la variable de entorno SERPAPI_KEY en el archivo .env")

# --- Configuración ---
UMBRAL_SIMILITUD = 70


def limpiar_precio(precio_str):
    """
    Convierte un precio en formato string (ej: '$ 12.990', '12.990 CLP') a float.
    """
    if not precio_str:
        return 0.0
    
    # Nos quedamos con dígitos y coma/punto
    numeros = re.sub(r'[^\d]', '', str(precio_str))
    try:
        return float(numeros) if numeros else 0.0
    except ValueError:
        return 0.0


def buscar_en_serpapi(query):
    """
    Realiza la búsqueda en SerpApi usando Google Shopping Chile.
    """
    params = {
        "engine": "google_shopping",
        "q": query,
        "google_domain": "google.cl",
        "gl": "cl",
        "hl": "es",
        "api_key": SERPAPI_KEY
    }

    try:
        search = GoogleSearch(params)
        results = search.get_dict()
        return results.get("shopping_results", [])
    except Exception as e:
        print(f"Error al realizar la búsqueda en SerpApi para '{query}': {e}")
        return []


def get_best_match(query, shopping_results, umbral=UMBRAL_SIMILITUD):
    """
    De una lista de resultados de shopping, selecciona el que tenga mayor 
    similitud difusa con la consulta, superando el umbral.
    """
    mejor_resultado = None
    mejor_score = 0

    for item in shopping_results:
        titulo = item.get("title", "")
        # Fuzzy string matching (token_set_ratio suele lidiar bien con palabras en otro orden)
        score = fuzz.token_set_ratio(query.lower(), titulo.lower())

        if score > mejor_score and score >= umbral:
            mejor_score = score
            mejor_resultado = item

    if mejor_resultado:
        precio_raw = mejor_resultado.get("price", "0")
        return {
            "nombre_encontrado": mejor_resultado.get("title", ""),
            "precio": limpiar_precio(precio_raw),
            "source": mejor_resultado.get("source", "Desconocido"),
            "link": mejor_resultado.get("link", ""),
            "similitud": mejor_score
        }
    
    return None


def load_data(filepath, columna_nombre):
    """
    Carga el Excel usando pandas.
    """
    try:
        df = pd.read_excel(filepath)
        if columna_nombre not in df.columns:
            raise ValueError(f"La columna '{columna_nombre}' no existe en el Excel.")
        return df
    except Exception as e:
        print(f"Error al cargar el archivo de Excel: {e}")
        return pd.DataFrame()


def save_results(df, base_filepath="cotizacion_resultados.xlsx"):
    """
    Guarda el DataFrame de resultados en un archivo Excel.
    """
    try:
        df.to_excel(base_filepath, index=False)
        print(f"✅ Resultados guardados exitosamente en {base_filepath}")
    except Exception as e:
        print(f"Error al guardar los resultados en Excel: {e}")


def main():
    # 1. Parámetros de entrada
    excel_entrada = "materiales_entrada.xlsx"  # Cambia por la ruta a tu Excel real
    columna_item = "Nombre Item"               # Cambia por el nombre de columna en tu Excel

    # Si tu Excel original no existe, creamos el de "Ejemplo" para testear el script:
    if not os.path.exists(excel_entrada):
        print(f"⚠ Archivo '{excel_entrada}' no encontrado. Creando archivo de ejemplo...")
        df_ejemplo = pd.DataFrame({
            "ID": [1, 2, 3],
            "Nombre Item": ["Volcanita ST 15mm 1.2x2.4", "OSB 9mm", "Ladrillo inexistente asdasdasd"],
            "Cantidad": [10, 5, 100]
        })
        df_ejemplo.to_excel(excel_entrada, index=False)

    print("=== Iniciando Cotizador SerpApi ===")
    
    # 2. Cargar Datos
    df = load_data(excel_entrada, columna_item)
    if df.empty:
        return

    # Preparar columnas para resultados
    df["Precio_Encontrado"] = None
    df["Tienda"] = "No encontrado"
    df["Link"] = None
    df["Similitud"] = 0

    # 3. Iterar por cada ítem y cotizar
    for index, row in df.iterrows():
        item_query = row[columna_item]
        print(f"Buscando: {item_query}...")

        # Consultar API
        resultados = buscar_en_serpapi(item_query)

        # 4. Obtener Mejor Coincidencia
        mejor_match = get_best_match(item_query, resultados)

        if mejor_match:
            print(f"   -> Match ({mejor_match['similitud']}%): {mejor_match['nombre_encontrado']} a ${mejor_match['precio']}")
            df.at[index, "Precio_Encontrado"] = mejor_match["precio"]
            df.at[index, "Tienda"] = mejor_match["source"]
            df.at[index, "Link"] = mejor_match["link"]
            df.at[index, "Similitud"] = mejor_match["similitud"]
        else:
            print("   -> No encontrado (Ningún resultado superó el umbral)")

        # Ser respetuoso con el rate limit y evitar bloqueos (incluso desde la API)
        time.sleep(1.5)

    # 5. Generar Output Final
    save_results(df, "cotizacion_resultados.xlsx")
    print("=== Proceso Finalizado ===")

if __name__ == "__main__":
    main()
