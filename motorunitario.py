import ezdxf
import math
import re
import json
from google import genai
from ezdxf.tools.text import plain_text
import motor_areas

# ==========================================
# CONFIGURACIÓN DE IA
# ==========================================
client = genai.Client(api_key="AIzaSyDbqZE6G7hWrBthgh5LEsPZGhfaqld4SOU")

def limpiar_texto_autocad(texto):
    if not texto: return ""
    texto_limpio = plain_text(texto)
    texto_limpio = re.sub(r'\\[a-zA-Z0-9_|.-]+;', '', texto_limpio)
    texto_limpio = re.sub(r'[{}]', '', texto_limpio)
    texto_limpio = texto_limpio.replace('\\P', ' ').replace('\n', ' ')
    return re.sub(r'\s+', ' ', texto_limpio).strip()

# ==========================================
# 1. EL FILTRO SUPREMO DE IA
# ==========================================
def aplicar_filtro_supremo_ia(lista_descripciones, nombre_pestaña):
    if not lista_descripciones: return []
    print(f"   🤖 IA analizando {len(lista_descripciones)} materiales para '{nombre_pestaña}'...")
    
    prompt = f"""
    Eres un ingeniero evaluando materiales extraídos de un plano CAD.
    Especialidad/Pestaña actual: "{nombre_pestaña}".
    
    REGLAS ESTRICTAS:
    1. RECHAZA ROTUNDAMENTE cantidades o multiplicadores (ej: "x 3 unid", "2 unidades", "x 2").
    2. Si es "ENCHUFES" o "ELECTRICIDAD": Acepta solo enchufes, arranques, puntos de red/teléfono y racks. ELIMINA trampillas, puertas, ventanas, muros, pisos, muebles y cajas registradoras.
    3. Si es "ILUMINACIÓN": Acepta focos, luces, equipos led, sensores, balizas. ELIMINA muebles, enchufes o notas.
    4. ELIMINA SIEMPRE "SIMBOLOGIA", escalas, cotas numéricas y notas de dibujo.
    
    Devuelve ÚNICAMENTE un arreglo JSON de strings válidos.
    Lista: {json.dumps(lista_descripciones, ensure_ascii=False)}
    """
    try:
        response = client.models.generate_content(model='gemini-2.5-flash', contents=prompt)
        texto = response.text.replace('```json', '').replace('```', '').strip()
        aprobados = json.loads(texto)
        print(f"   ✅ IA aprobó {len(aprobados)} ítems exclusivos.")
        return aprobados
    except Exception as e:
        print(f"   ❌ Error IA: {e}")
        return lista_descripciones

# ==========================================
# 2. ESCÁNER DE LEYENDA (Soporta letras combinadas)
# ==========================================
def leer_leyenda(layout):
    print("   📖 Escaneando leyenda (buscando bloques y letras clave)...")
    bloques, textos_cortos, textos_largos = [], [], []
    mapa_leyenda = {}
    basura = ['SIMBOLOGÍA', 'SIMBOLOGIA', 'LEYENDA', 'NOTAS']

    for entidad in layout:
        if entidad.dxftype() == 'INSERT':
            bloques.append({'nombre': entidad.dxf.name, 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})
        elif entidad.dxftype() in ['TEXT', 'MTEXT']:
            txt = limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text).upper()
            if not any(b in txt for b in basura):
                # MAGIA: Busca letras sueltas dentro de un texto (ej: "C / E" se separan en C y E)
                letras_encontradas = re.findall(r'\b[A-Z]\b', txt)
                if letras_encontradas and len(txt) <= 8:
                    for letra in letras_encontradas:
                        textos_cortos.append({'texto': letra, 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})
                elif len(txt) > 3:
                    textos_largos.append({'texto': txt, 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})

    # Mapeo de Bloques -> Descripción Larga
    for bloque in bloques:
        bx, by = bloque['x'], bloque['y']
        mejor_texto, dist_min = None, float('inf')
        for txt in textos_largos:
            dist = math.dist((bx, by), (txt['x'], txt['y']))
            if dist < 2000 and dist < dist_min:
                dist_min, mejor_texto = dist, txt['texto']
        if mejor_texto: mapa_leyenda[bloque['nombre']] = mejor_texto

    # Mapeo de Letras -> Descripción Larga
    for corto in textos_cortos:
        cx, cy = corto['x'], corto['y']
        mejor_texto, dist_min = None, float('inf')
        for largo in textos_largos:
            dist = math.dist((cx, cy), (largo['x'], largo['y']))
            if dist < 2500 and dist < dist_min:
                dist_min, mejor_texto = dist, largo['texto']
        if mejor_texto: mapa_leyenda[f"LETRA_{corto['texto']}"] = mejor_texto

    return mapa_leyenda

# ==========================================
# 3. ESCÁNER IN-SITU (Ignora multiplicadores)
# ==========================================
def leer_in_situ(msp, caja_plano):
    print("   🔍 Mapeando elementos en el plano...")
    bloques, textos = [], []
    mapa_insitu = {}

    for entidad in msp:
        if entidad.dxftype() == 'INSERT':
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                bloques.append({'nombre': entidad.dxf.name, 'x': tx, 'y': ty})
                
        elif entidad.dxftype() in ['TEXT', 'MTEXT']:
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                txt = limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text).upper()
                
                # Expresión regular para detectar basura de multiplicadores ("X 3 UNID", "2 U.")
                es_multiplicador = bool(re.search(r'X?\s*\d+\s*(UNID|UNIDADES|UN|U)\.?', txt))
                
                if len(txt) > 4 and not es_multiplicador and 'SIMBOLOGIA' not in txt: 
                    textos.append({'texto': txt, 'x': tx, 'y': ty})

    for txt in textos:
        tx, ty = txt['x'], txt['y']
        bloque_cercano, dist_min = None, float('inf')
        for bloque in bloques:
            dist = math.dist((tx, ty), (bloque['x'], bloque['y']))
            if dist < 1500 and dist < dist_min:
                dist_min, bloque_cercano = dist, bloque['nombre']
        if bloque_cercano: mapa_insitu[bloque_cercano] = txt['texto']

    return mapa_insitu

# ==========================================
# 4. CONTADOR AVANZADO TIPO "RAYOS X" (Ojo Humano)
# ==========================================
def obtener_nombre_real_bloque(entidad):
    """Descubre el nombre real de los Bloques Dinámicos (*U...) de AutoCAD"""
    nombre = entidad.dxf.name
    # Si es un bloque anónimo (creado al rotar o modificar un bloque dinámico)
    if nombre.startswith('*U'):
        try:
            # Intentamos buscar el nombre de la definición original del bloque
            if entidad.has_extension_dict:
                # La lógica profunda para sacar el nombre del bloque dinámico original
                # a menudo requiere evaluar la entidad y su bloque de referencia.
                # Ezdxf permite a veces acceder a block_record.name.
                nombre_real = entidad.block_record.name
                if not nombre_real.startswith('*'):
                    return nombre_real
        except:
            pass
    return nombre

def extraer_entidades_recursivamente(entidad, msp, doc, transformacion_padre=None):
    """
    Rompe los bloques (grupos) como cajas rusas (Matryoshka).
    Si hay un enchufe dentro de un bloque de una mesa, lo encuentra.
    """
    entidades_encontradas = []
    
    if entidad.dxftype() == 'INSERT':
        nombre_real = obtener_nombre_real_bloque(entidad)
        
        # 1. Agregamos el bloque en sí mismo
        tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
        entidades_encontradas.append({
            'tipo': 'BLOQUE', 
            'nombre': nombre_real, 
            'x': tx, 
            'y': ty,
            'entidad_original': entidad
        })
        
        # 2. RAYOS X: Miramos QUÉ HAY ADENTRO de este bloque
        try:
            bloque_interno = doc.blocks.get(entidad.dxf.name)
            if bloque_interno:
                for sub_entidad in bloque_interno:
                    # Llamada recursiva: si hay un bloque dentro del bloque, lo abre
                    entidades_encontradas.extend(
                        extraer_entidades_recursivamente(sub_entidad, msp, doc)
                    )
        except:
            pass
            
    elif entidad.dxftype() in ['TEXT', 'MTEXT']:
        tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
        txt = limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text).upper()
        entidades_encontradas.append({
            'tipo': 'TEXTO', 
            'texto': txt, 
            'x': tx, 
            'y': ty
        })
        
    return entidades_encontradas


def hacer_suma_total(msp, caja_plano, mapa_filtrado, doc=None):
    print("   👁️ Activando Escáner de Rayos X (Desanidado de Bloques)...")
    conteo_final = {desc: 0 for desc in mapa_filtrado.values()}
    elementos_puros = []
    multiplicadores = []

    # PASO 1: Extraer TODO del espacio modelo, rompiendo los grupos
    for entidad in msp:
        # Obtenemos las coordenadas base para ver si está en la caja
        tx, ty = None, None
        if hasattr(entidad.dxf, 'insert'):
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            
        if tx is not None and ty is not None:
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                
                # ¡Usamos nuestro escáner profundo!
                lista_desanidada = extraer_entidades_recursivamente(entidad, msp, doc)
                
                for item in lista_desanidada:
                    if item['tipo'] == 'BLOQUE':
                        if item['nombre'] in mapa_filtrado:
                            elementos_puros.append({'desc': mapa_filtrado[item['nombre']], 'x': item['x'], 'y': item['y']})
                            
                        # Leer los atributos ocultos (Letras de luces)
                        if item['entidad_original'].has_attrib:
                            for attrib in item['entidad_original'].attribs:
                                txt_atrib = limpiar_texto_autocad(attrib.dxf.text).upper()
                                if f"LETRA_{txt_atrib}" in mapa_filtrado:
                                    elementos_puros.append({'desc': mapa_filtrado[f"LETRA_{txt_atrib}"], 'x': item['x'], 'y': item['y']})

                    elif item['tipo'] == 'TEXTO':
                        # Cazador de multiplicadores
                        match_mult = re.search(r'X?\s*(\d+)\s*(UNID|UNIDADES|UN|U)\.?', item['texto'])
                        if match_mult:
                            multiplicadores.append({'valor': int(match_mult.group(1)), 'x': item['x'], 'y': item['y']})
                            continue

                        if f"LETRA_{item['texto']}" in mapa_filtrado:
                            elementos_puros.append({'desc': mapa_filtrado[f"LETRA_{item['texto']}"], 'x': item['x'], 'y': item['y']})

    # PASO 2: Cruzar los elementos encontrados con los multiplicadores
    for elem in elementos_puros:
        cantidad = 1
        mult_cercano = None
        dist_min = 1200 # Ajustado un poco más estricto
        
        for mult in multiplicadores:
            dist = math.dist((elem['x'], elem['y']), (mult['x'], mult['y']))
            if dist < dist_min:
                dist_min = dist
                mult_cercano = mult
                
        if mult_cercano:
            cantidad = mult_cercano['valor']
            multiplicadores.remove(mult_cercano) 

        conteo_final[elem['desc']] += cantidad

    return {desc: {"valor": cant, "unidad": "u"} for desc, cant in conteo_final.items() if cant > 0}
# ==========================================
# FLUJO ORQUESTADOR
# ==========================================
def procesar_extraccion_unitaria(ruta_dxf, nombre_pestaña, caja_plano):
    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
        layout = doc.layouts.get(nombre_pestaña)
    except: return {}

    mapa_leyenda = leer_leyenda(layout)
    mapa_insitu = leer_in_situ(msp, caja_plano)
    
    mapa_maestro = {**mapa_insitu, **mapa_leyenda} 
    if not mapa_maestro: return {}

    # 🛡️ Aplicamos el Filtro Supremo de IA
    descripciones_unicas = list(set(mapa_maestro.values()))
    desc_validas = aplicar_filtro_supremo_ia(descripciones_unicas, nombre_pestaña)
    mapa_filtrado = {k: v for k, v in mapa_maestro.items() if v in desc_validas}

    return hacer_suma_total(msp, caja_plano, mapa_filtrado)

def procesar_todas_las_pestañas(ruta_dxf, config_json):
    reporte_final = {}
    print("\n" + "="*60 + "\n🚀 INICIANDO EXTRACCIÓN CON CAZADOR DE MULTIPLICADORES\n" + "="*60)
    lista_extracciones = config_json.get("extracciones", [])
    
    try: doc = ezdxf.readfile(ruta_dxf); msp = doc.modelspace()
    except: return {}

    for config in lista_extracciones:
        if config.get("tipo_calculo") == "unidad":
            nombre_pestaña = config.get("pestaña_leyenda")
            palabra_clave = config.get("palabra_clave_titulo", "")
            
            print(f"\n📂 Analizando sección: {nombre_pestaña}...")
            caja_real = motor_areas.localizar_plano(msp, palabra_clave)
            
            if not caja_real:
                print(f"   ⏭️ Saltando: No se encontró la caja '{palabra_clave}'.")
                continue 
            
            resultados = procesar_extraccion_unitaria(ruta_dxf, nombre_pestaña, caja_real)
            if resultados: reporte_final[nombre_pestaña] = resultados

    return reporte_final