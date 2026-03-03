import ezdxf
import sys
import re

def limpiar_texto_autocad(texto):
    """Limpia la basura de formato que deja AutoCAD en los textos"""
    texto_limpio = re.sub(r'{\\[^;]+;', '', texto) # Quita fuentes
    texto_limpio = re.sub(r'\\[A-Za-z0-9]+;', '', texto_limpio) 
    texto_limpio = texto_limpio.replace('}', '').replace('{', '')
    texto_limpio = texto_limpio.replace('\\P', ' - ') # Cambia saltos de línea por guiones
    return texto_limpio.strip()

def contar_enchufes_en_plano(ruta_archivo, nombre_pestana):
    try:
        doc = ezdxf.readfile(ruta_archivo)
    except Exception as e:
        print(f"❌ Error al leer el archivo: {e}")
        return

    layout = doc.layouts.get(nombre_pestana)
    if not layout:
        print(f"⚠️ Pestaña '{nombre_pestana}' no encontrada.")
        return

    print(f"⏳ Analizando '{ruta_archivo}'...")

    # --- PASO 1: LEER LA LEYENDA (APRENDER) ---
    textos = []
    bloques_leyenda = []

    for entidad in layout:
        if entidad.dxftype() in ['TEXT', 'MTEXT']:
            texto_crudo = entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text
            textos.append({'texto': limpiar_texto_autocad(texto_crudo), 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})
        elif entidad.dxftype() == 'INSERT':
            bloques_leyenda.append({'nombre': entidad.dxf.name, 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})

    diccionario_leyenda = {}
    for bloque in bloques_leyenda:
        # Ignorar marcos del plano
        if "lamina" in bloque['nombre'].lower() or "viñeta" in bloque['nombre'].lower():
            continue
            
        bx, by = bloque['x'], bloque['y']
        texto_asignado = None
        distancia_min = 100 # Buscar texto máximo a 100 unidades de distancia
        
        for texto in textos:
            tx, ty = texto['x'], texto['y']
            # Si el texto está a la misma altura (Y) y a la derecha del dibujo (X)
            if abs(by - ty) <= 2.5 and tx > bx:
                distancia = tx - bx
                if distancia < distancia_min:
                    distancia_min = distancia
                    texto_asignado = texto['texto']
        
        if texto_asignado:
            diccionario_leyenda[bloque['nombre']] = texto_asignado

    # --- PASO 2: CONTAR EN TODO EL PLANO ---
    print("\n--- 📊 RESULTADOS DEL CONTEO TOTAL ---")
    
    # Preparamos contadores en cero para cada tipo de enchufe que aprendimos
    conteo_model_space = {nombre: 0 for nombre in diccionario_leyenda.keys()}
    conteo_layout = {nombre: 0 for nombre in diccionario_leyenda.keys()}

    # 1. Buscar en el Espacio Modelo (Donde suele estar el plano real del edificio)
    for entidad in doc.modelspace():
        if entidad.dxftype() == 'INSERT':
            nombre_bloque = entidad.dxf.name
            if nombre_bloque in conteo_model_space:
                conteo_model_space[nombre_bloque] += 1

    # 2. Buscar en la Pestaña actual (Por si dibujaron el edificio aquí en vez de en el Model Space)
    for entidad in layout:
        if entidad.dxftype() == 'INSERT':
            nombre_bloque = entidad.dxf.name
            if nombre_bloque in conteo_layout:
                conteo_layout[nombre_bloque] += 1

    # --- PASO 3: MOSTRAR TOTALES ---
    total_general = 0
    for nombre_bloque, descripcion in diccionario_leyenda.items():
        # Sumamos lo del model space + lo del layout. 
        # Restamos 1 al layout para no contar el dibujo de muestra de la propia leyenda.
        cantidad_real = conteo_model_space[nombre_bloque] + max(0, conteo_layout[nombre_bloque] - 1)
        
        if cantidad_real > 0:
            print(f"🔌 {descripcion}: {cantidad_real} unidades")
            total_general += cantidad_real

    print("-" * 40)
    print(f"TOTAL DE ENCHUFES DETECTADOS: {total_general}")

# --- Ejecución ---
# Reemplaza la ruta con tu archivo test.dxf
contar_enchufes_en_plano('test.dxf', '08_ENCHUFES')