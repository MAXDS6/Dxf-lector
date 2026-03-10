import ezdxf
import math
import re
import json
import motor_areas
from google import genai
from ezdxf.tools.text import plain_text

# ==========================================
# CONFIGURACIÓN DE IA
# ==========================================
# Recuerda poner tu llave real de Google AI Studio aquí
client = genai.Client(api_key="AIzaSyDbqZE6G7hWrBthgh5LEsPZGhfaqld4SOU")

# ==========================================
# 1. HERRAMIENTAS DE LIMPIEZA
# ==========================================
def limpiar_texto_autocad(texto):
    """Limpia la basura de formato MTEXT y deja el texto humano."""
    if not texto: return ""
    
    texto_limpio = plain_text(texto)
    # BAZUCA REGEX: Destruye códigos de formato de AutoCAD (ej. \A1; \Fromans|c0;)
    texto_limpio = re.sub(r'\\[a-zA-Z0-9_|.-]+;', '', texto_limpio)
    texto_limpio = re.sub(r'[{}]', '', texto_limpio)
    # Reemplaza saltos de línea y quita espacios dobles
    texto_limpio = texto_limpio.replace('\\P', ' ').replace('\n', ' ')
    texto_limpio = re.sub(r'\s+', ' ', texto_limpio)
    
    return texto_limpio.strip()

# ==========================================
# 2. FILTRO DE INTELIGENCIA ARTIFICIAL
# ==========================================
def filtrar_textos_con_ia(lista_textos_unicos):
    """Evalúa la lista de textos y filtra notas de dibujo."""
    print(f"   🤖 Consultando a Gemini 2.5 Flash para clasificar {len(lista_textos_unicos)} textos únicos...")
    
    prompt = f"""
    Eres un experto en cubicación y lectura de planos de arquitectura.
    A continuación, te entregaré una lista de textos extraídos de un archivo CAD.
    
    Tu tarea es filtrar esta lista y devolver SOLAMENTE los textos que representan:
    - Materiales de construcción (ej: "Porcelanato", "Tabique volcanita").
    - Elementos unitarios, eléctricos o sanitarios (ej: "Enchufe doble", "Luminaria Led", "Lavamanos").
    - Nombres de recintos válidos si están etiquetados (ej: "Oficina 1", "Baño").
    
    DEBES EXCLUIR ESTRICTAMENTE:
    - Notas de dibujo, escalas, referencias a cortes o elevaciones (ej: "ESC 1:50", "VER DETALLE", "CORTE A-A").
    - Títulos generales de lámina.
    - Cotas, dimensiones puras numéricas o coordenadas sin contexto.
    
    Devuelve tu respuesta ÚNICAMENTE como un arreglo JSON de strings. Sin formato Markdown, sin explicaciones.
    Ejemplo de salida: ["ENCHUFE DE FUERZA", "LUMINARIA COLGANTE"]
    
    Textos a analizar:
    {json.dumps(lista_textos_unicos, ensure_ascii=False)}
    """
    
    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=prompt,
        )
        texto_respuesta = response.text.replace('```json', '').replace('```', '').strip()
        textos_aprobados = json.loads(texto_respuesta)
        
        print(f"   ✅ La IA aprobó {len(textos_aprobados)} textos como elementos válidos.")
        return textos_aprobados
    except Exception as e:
        print(f"   ❌ Error en la IA: {e}")
        return lista_textos_unicos

# ==========================================
# 3. ESCÁNER DE LEYENDA (Espacial)
# ==========================================
def leer_leyenda(layout):
    """Vincula bloques geométricos con textos en la pestaña Layout por cercanía."""
    print("   📖 Buscando tabla de leyenda en la pestaña...")
    bloques = []
    textos = []
    mapa_leyenda = {}

    for entidad in layout:
        if entidad.dxftype() == 'INSERT':
            bloques.append({'nombre': entidad.dxf.name, 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})
        elif entidad.dxftype() in ['TEXT', 'MTEXT']:
            txt = limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text)
            
            # 🛡️ BARRERA DE HORMIGÓN TAMBIÉN PARA LA LEYENDA
            # Así evitamos que atrape los títulos de la tabla
            basura_conocida = ['SIMBOLOGÍA', 'SIMBOLOGIA', 'LEYENDA', 'NOTAS', 'PLANTA', 'CORTE', 'DETALLE', 'CUADRO']
            es_valido = not any(b in txt.upper() for b in basura_conocida)

            if len(txt) > 3 and es_valido:
                textos.append({'texto': txt, 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})
    for bloque in bloques:
        bx, by = bloque['x'], bloque['y']
        mejor_texto = None
        distancia_min = float('inf')

        for txt in textos:
            tx, ty = txt['x'], txt['y']
            dist = math.dist((bx, by), (tx, ty))
            if dist < 2000 and dist < distancia_min:
                distancia_min = dist
                mejor_texto = txt['texto']

        if mejor_texto:
            mapa_leyenda[bloque['nombre']] = mejor_texto

    print(f"   ✅ Leyenda: Se encontraron {len(mapa_leyenda)} definiciones de bloques.")
    return mapa_leyenda

# ==========================================
# 4. ESCÁNER IN-SITU (Híbrido IA)
# ==========================================
def leer_in_situ(msp, caja_plano):
    """Vincula anotaciones directas dentro del plano con la IA."""
    print("   🔍 Escaneando anotaciones directas en el espacio modelo...")
    bloques = []
    textos_crudos = []
    mapa_insitu = {}

    for entidad in msp:
        if entidad.dxftype() == 'INSERT':
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                bloques.append({'nombre': entidad.dxf.name, 'x': tx, 'y': ty})
                
        elif entidad.dxftype() in ['TEXT', 'MTEXT']:
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                txt = limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text)
                
                # Lista Negra estática para ahorrar tokens en palabras obvias
                basura_conocida = ['SIMBOLOGÍA', 'LEYENDA', 'NOTAS', 'PLANTA', 'CORTE', 'DETALLE']
                es_valido = not any(b in txt.upper() for b in basura_conocida)

                if len(txt) > 5 and es_valido:
                    textos_crudos.append({'texto': txt, 'x': tx, 'y': ty})

    textos_unicos = list(set([t['texto'] for t in textos_crudos]))
    if not textos_unicos:
        return {}
        
    textos_aprobados_ia = filtrar_textos_con_ia(textos_unicos)
    textos_validados = [t for t in textos_crudos if t['texto'] in textos_aprobados_ia]

    for txt in textos_validados:
        tx, ty = txt['x'], txt['y']
        bloque_cercano = None
        distancia_min = float('inf')

        for bloque in bloques:
            bx, by = bloque['x'], bloque['y']
            dist = math.dist((tx, ty), (bx, by))
            
            if dist < 1500 and dist < distancia_min:
                distancia_min = dist
                bloque_cercano = bloque['nombre']
                
        if bloque_cercano and bloque_cercano not in mapa_insitu:
            mapa_insitu[bloque_cercano] = txt['texto']

    print(f"   🧠 In-Situ + IA: Se dedujeron {len(mapa_insitu)} definiciones de elementos reales.")
    return mapa_insitu

# ==========================================
# 5. CONTADOR UNIVERSAL
# ==========================================
def hacer_suma_total(msp, caja_plano, mapa_general):
    """Suma total basada en el diccionario unificado."""
    print(f"   🔌 Iniciando conteo total para {len(mapa_general)} tipos de elementos...")
    conteo_final = {descripcion: 0 for descripcion in mapa_general.values()}
    
    for entidad in msp:
        if entidad.dxftype() == 'INSERT':
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                nombre_bloque = entidad.dxf.name
                if nombre_bloque in mapa_general:
                    descripcion = mapa_general[nombre_bloque]
                    conteo_final[descripcion] += 1

    # Retorna el formato estándar para exportar a Excel {"Nombre": {"valor": 10, "unidad": "u"}}
    return {desc: {"valor": cant, "unidad": "u"} for desc, cant in conteo_final.items() if cant > 0}

# ==========================================
# FLUJO ORQUESTADOR INDIVIDUAL
# ==========================================
def procesar_extraccion_unitaria(ruta_dxf, nombre_pestaña, caja_plano):
    """Procesa una sola pestaña y devuelve sus cantidades."""
    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
        layout = doc.layouts.get(nombre_pestaña)
    except Exception as e:
        print(f"   ❌ Error leyendo la pestaña '{nombre_pestaña}': {e}")
        return {}

    mapa_leyenda = leer_leyenda(layout)
    mapa_insitu = leer_in_situ(msp, caja_plano)
    
    # Fusión priorizando la leyenda oficial
    mapa_maestro = {**mapa_insitu, **mapa_leyenda} 
    
    if not mapa_maestro:
        print("   ⚠️ No se pudo determinar ningún elemento para contar.")
        return {}

    return hacer_suma_total(msp, caja_plano, mapa_maestro)

def procesar_todas_las_pestañas(ruta_dxf, config_json): 
    reporte_final = {}
    
    print("\n" + "="*60)
    print("🚀 INICIANDO EXTRACCIÓN UNITARIA ESTRICTA")
    print("="*60)

    lista_extracciones = config_json.get("extracciones", [])
    
    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
    except Exception as e:
        print(f"❌ Error crítico leyendo CAD: {e}")
        return {}

    for config in lista_extracciones:
        tipo_calculo = config.get("tipo_calculo")
        nombre_pestaña = config.get("pestaña_leyenda")
        palabra_clave = config.get("palabra_clave_titulo", "")
        
        if tipo_calculo == "unidad":
            print(f"\n📂 Analizando sección: {nombre_pestaña}...")
            
            # 📍 BUSCAMOS LA CAJA REAL
            caja_real = motor_areas.localizar_plano(msp, palabra_clave)
            
            if not caja_real:
                # 🚫 ELIMINAMOS LA CAJA INFINITA. Si no hay caja, NO medimos.
                print(f"   ❌ ALERTA: No se encontró el título '{palabra_clave}' en el dibujo.")
                print("   ⏭️ Se omitirá esta pestaña para evitar datos cruzados.")
                continue 
            else:
                print(f"   🎯 Caja de medición anclada con éxito en el título '{palabra_clave}'")
            
            # Procesamos con la caja estricta
            resultados_pestaña = procesar_extraccion_unitaria(ruta_dxf, nombre_pestaña, caja_real)
            
            if resultados_pestaña:
                reporte_final[nombre_pestaña] = resultados_pestaña
        else:
            print(f"⏭️  Saltando '{nombre_pestaña}' (Tipo: {tipo_calculo})")

    return reporte_final
# --- PRUEBA DEL CÓDIGO POR LOTES ---
if __name__ == "__main__":
    # Pegamos tu master_config.json real para la prueba
    master_config = {
        "extracciones": [
            {
                "pestaña_leyenda": "01_ARQUITECTURA",
                "palabra_clave_titulo": "LAYOUT",
                "tipo_calculo": "unidad",
                "formato_salida": "estandar"
            },
            {
                "pestaña_leyenda": "04_CIELOS",
                "palabra_clave_titulo": "CIELOS",
                "tipo_calculo": "area_superficie",
                "formato_salida": "estandar"
            },
            {
                "pestaña_leyenda": "08_ENCHUFES",
                "palabra_clave_titulo": "ENCHUFES",
                "tipo_calculo": "unidad",
                "formato_salida": "estandar"
            }
        ]
    }
    
    # Usamos la caja infinita temporalmente
    caja_infinita = {
        'x_min': -float('inf'), 
        'x_max': float('inf'), 
        'y_min': -float('inf'), 
        'y_max': float('inf')
    }
    
    # Lanzamos el motor maestro de unidades
    procesar_todas_las_pestañas("test.dxf", master_config, caja_infinita)