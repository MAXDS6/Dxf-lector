import fitz  # PyMuPDF
import json
from google import genai
from PIL import Image
import io

def analizar_pdf_completo_con_ia(ruta_pdf):
    """
    Toma el PDF completo, lo convierte en imagen de alta resolución 
    y le pide a Gemini que lea la leyenda y cuente los símbolos automáticamente.
    """
    print("   📄 Convirtiendo PDF para los ojos de la IA...")
    try:
        # 1. Convertir el PDF a una imagen de alta resolución
        doc = fitz.open(ruta_pdf)
        pagina = doc.load_page(0)
        # Matriz de zoom para que la IA pueda leer los textos pequeños (aprox 300 DPI)
        matriz = fitz.Matrix(300/72, 300/72) 
        pix = pagina.get_pixmap(matrix=matriz, alpha=False)
        
        # Convertimos a imagen compatible con Gemini
        img_data = pix.tobytes("png")
        imagen = Image.open(io.BytesIO(img_data))
        
    except Exception as e:
        return {"error": f"No se pudo procesar el PDF: {e}"}

    print("   🧠 Gemini está leyendo la leyenda y contando símbolos por todo el plano. Esto tomará unos segundos...")
    
    # 2. El Prompt Maestro (Ingeniería de Instrucciones)
    client = genai.Client(api_key="AIzaSyDbqZE6G7hWrBthgh5LEsPZGhfaqld4SOU")
    prompt = """
    Eres un ingeniero civil experto en cubicación y lectura de planos.
    Analiza detalladamente este plano CAD (Especialidad Eléctrica/Iluminación).
    
    Tu tarea es EXTRAER y CONTAR todos los elementos.
    
    INSTRUCCIONES:
    1. Busca la LEYENDA o CUADRO DE SIMBOLOGÍA para entender qué figura geométrica corresponde a qué material.
    2. Si no hay leyenda oficial, busca símbolos que tengan líneas/flechas apuntando hacia textos descriptivos.
    3. Una vez sepas qué es cada símbolo, búscalo por todo el dibujo de la planta y CUENTA cuántos hay con la mayor precisión posible.
    4. IGNORA elementos de arquitectura (puertas, muros) y textos irrelevantes.
    
    Devuelve ÚNICAMENTE un arreglo JSON válido con este formato exacto:
    [
        {"descripcion": "ENCHUFE DE FUERZA ALTO", "cantidad": 12},
        {"descripcion": "EQUIPO FLUORESCENTE 2X36W", "cantidad": 30}
    ]
    Si no encuentras nada, devuelve []. No escribas nada más fuera del JSON.
    """
    
    try:
        # Usamos el modelo PRO porque requiere razonamiento visual complejo
        response = client.models.generate_content(
            model='gemini-2.5-pro', 
            contents=[prompt, imagen]
        )
        
        # Limpiar la respuesta para extraer solo el JSON
        texto = response.text.replace('```json', '').replace('```', '').strip()
        resultados = json.loads(texto)
        return resultados
    except Exception as e:
        print(f"Error en IA: {response.text if 'response' in locals() else str(e)}")
        return {"error": "La IA no pudo generar un JSON válido o hubo un error de conexión."}