import ezdxf
import re
import math
import unicodedata
from shapely.geometry import Point, Polygon, LineString
import matplotlib.pyplot as plt
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy

# ==========================================
# 1. FUNCIONES AUXILIARES Y DE LIMPIEZA
# ==========================================
def normalizar_texto_busqueda(texto):
    """Elimina tildes, acentos y pasa a mayúsculas para búsquedas a prueba de errores."""
    if not texto: return ""
    texto_sin_tildes = ''.join(c for c in unicodedata.normalize('NFD', texto)
                               if unicodedata.category(c) != 'Mn')
    return texto_sin_tildes.strip().upper()

def limpiar_texto_autocad(texto):
    texto_limpio = re.sub(r'\\[A-Za-z0-9\-\|]+;', '', texto)
    texto_limpio = re.sub(r'\\[A-Za-z]', '', texto_limpio) 
    texto_limpio = re.sub(r'{\\[^;]+;', '', texto_limpio)
    texto_limpio = texto_limpio.replace('}', '').replace('{', '')
    texto_limpio = texto_limpio.replace('\\P', ' - ')
    return texto_limpio.strip()

def normalizar_codigo(codigo):
    codigo = codigo.strip()
    if codigo.isdigit():
        return str(int(codigo))
    return codigo

def aprender_leyenda(layout):
    """Aprende la leyenda de la pestaña indicada usando puntaje magnético."""
    textos = []
    diccionario = {}
    for entidad in layout:
        if entidad.dxftype() in ['TEXT', 'MTEXT']:
            texto_crudo = entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text
            textos.append({'texto': limpiar_texto_autocad(texto_crudo), 'x': entidad.dxf.insert.x, 'y': entidad.dxf.insert.y})

    for t1 in textos:
        if len(t1['texto']) <= 4 and (t1['texto'].isdigit() or "-" in t1['texto']): 
            codigo = normalizar_codigo(t1['texto'])
            bx, by = t1['x'], t1['y']
            texto_asignado = None
            mejor_puntaje = float('inf')
            
            for t2 in textos:
                tx, ty = t2['x'], t2['y']
                if t1['texto'] != t2['texto'] and len(t2['texto']) > 3:
                    if tx > bx: 
                        dist_x = tx - bx
                        dist_y = abs(by - ty)
                        if dist_x < 1000 and dist_y < 50:
                            puntaje = (dist_y * 10) + dist_x
                            if puntaje < mejor_puntaje:
                                mejor_puntaje = puntaje
                                texto_asignado = t2['texto']
            
            if texto_asignado:
                diccionario[codigo] = texto_asignado
    return diccionario

def localizar_plano(msp, titulo_buscar):
    """Busca el título en el espacio modelo y crea una caja de captura ESTRICTA."""
    titulo_norm = normalizar_texto_busqueda(titulo_buscar)
    
    for entidad in msp.query('TEXT MTEXT'):
        contenido_crudo = entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text
        if contenido_crudo:
            contenido_norm = normalizar_texto_busqueda(contenido_crudo)
            
            # Si encuentra la palabra clave en el texto (ej: "ENCHUFES")
            if titulo_norm in contenido_norm:
                cx, cy = entidad.dxf.insert.x, entidad.dxf.insert.y
                
                # REDUCIMOS EL RADIO A 15.000 (15 metros aprox) para no chocar con otros planos
                radio_x = 15000 
                radio_y = 15000 
                return {'x_min': cx - radio_x, 'x_max': cx + radio_x, 'y_min': cy - radio_y, 'y_max': cy + radio_y}
    return None

def exportar_zona_para_ml(ruta_archivo, caja_exacta, archivo_salida):
    """Renderiza el plano recortado para el motor de Machine Learning."""
    try:
        doc = ezdxf.readfile(ruta_archivo)
        msp = doc.modelspace()
        fig = plt.figure(figsize=(16, 16), dpi=300)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(caja_exacta['x_min'], caja_exacta['x_max'])
        ax.set_ylim(caja_exacta['y_min'], caja_exacta['y_max'])
        ax.set_aspect('equal') 
        ax.axis('off')
        
        config_ml = Configuration(background_policy=BackgroundPolicy.WHITE, lineweight_scaling=2.0)
        ctx = RenderContext(doc)
        out = MatplotlibBackend(ax)
        Frontend(ctx, out, config=config_ml).draw_layout(msp, finalize=True)
        
        fig.savefig(archivo_salida, dpi=300, facecolor='white', bbox_inches='tight', pad_inches=0.1)
        plt.close(fig)
        print(f"   📸 [Machine Learning] Imagen generada: {archivo_salida}")
    except Exception as e:
        pass

# ==========================================
# 2. LAS FÁBRICAS DE CÁLCULO MATEMÁTICO
# ==========================================
def calcular_areas_superficie(msp, caja_plano, diccionario_leyenda, archivo_dxf, nombre_seccion):
    """Extrae áreas de polígonos cerrados y Hatches (Point-in-Polygon)."""
    areas_totales = {codigo: 0.0 for codigo in diccionario_leyenda.keys()}
    poligonos_validos = []
    textos_candidatos = []

    for entidad in msp:
        if entidad.dxftype() == 'LWPOLYLINE' and entidad.closed:
            puntos = [(p[0], p[1]) for p in entidad.get_points('xy')]
            if len(puntos) >= 3:
                px, py = puntos[0]
                if caja_plano['x_min'] <= px <= caja_plano['x_max'] and caja_plano['y_min'] <= py <= caja_plano['y_max']:
                    poligonos_validos.append(Polygon(puntos))
                    
        elif entidad.dxftype() == 'HATCH':
            hx, hy = entidad.dxf.elevation.x, entidad.dxf.elevation.y
            if caja_plano['x_min'] <= hx <= caja_plano['x_max'] and caja_plano['y_min'] <= hy <= caja_plano['y_max']:
                for path in entidad.paths:
                    puntos_hatch = [(v[0], v[1]) for v in path.vertices] if path.PATH_TYPE == 1 else []
                    if len(puntos_hatch) >= 3:
                        try:
                            poly = Polygon(puntos_hatch)
                            if poly.is_valid: poligonos_validos.append(poly)
                        except: pass 

        elif entidad.dxftype() in ['TEXT', 'MTEXT']:
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                texto = normalizar_codigo(limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text))
                if texto in diccionario_leyenda:
                    textos_candidatos.append((texto, Point(tx, ty)))

    poligonos_validos.sort(key=lambda p: p.area)
    textos_huerfanos = set()

    for codigo, punto_texto in textos_candidatos:
        adentro = False
        for poligono in poligonos_validos:
            if poligono.contains(punto_texto):
                areas_totales[codigo] += poligono.area
                poligonos_validos.remove(poligono)
                adentro = True
                break
        if not adentro:
            textos_huerfanos.add(codigo)

    if textos_huerfanos:
        caja_exacta = caja_plano
        if poligonos_validos:
            min_x = min([p.bounds[0] for p in poligonos_validos])
            max_x = max([p.bounds[2] for p in poligonos_validos])
            min_y = min([p.bounds[1] for p in poligonos_validos])
            max_y = max([p.bounds[3] for p in poligonos_validos])
            caja_exacta = {'x_min': min_x-1500, 'x_max': max_x+1500, 'y_min': min_y-1500, 'y_max': max_y+1500}
        
        exportar_zona_para_ml(archivo_dxf, caja_exacta, f"ML_Pendiente_{nombre_seccion}.png")

    resultados = {}
    for k, v in areas_totales.items():
        area_m2 = v / 1000000 
        if area_m2 > 0:
            resultados[diccionario_leyenda[k]] = {"valor": round(area_m2, 2), "unidad": "m²"}
    return resultados

def calcular_elementos_lineales(msp, caja_plano, diccionario_leyenda, regla):
    """Suma las longitudes de las líneas y exporta en ml o m²."""
    formato_salida = regla.get("formato_salida", "metros_lineales")
    altura_m = regla.get("altura_metros", 1.0)
    resultados_ml = {codigo: 0.0 for codigo in diccionario_leyenda.keys()}
    
    textos_etiquetas = []
    lineas_geometria = []

    for entidad in msp:
        if entidad.dxftype() in ['TEXT', 'MTEXT']:
            tx, ty = entidad.dxf.insert.x, entidad.dxf.insert.y
            if caja_plano['x_min'] <= tx <= caja_plano['x_max'] and caja_plano['y_min'] <= ty <= caja_plano['y_max']:
                texto = normalizar_codigo(limpiar_texto_autocad(entidad.dxf.text if entidad.dxftype() == 'TEXT' else entidad.text))
                if texto in diccionario_leyenda:
                    textos_etiquetas.append({'codigo': texto, 'punto': Point(tx, ty)})
        
        elif entidad.dxftype() == 'LINE':
            x1, y1 = entidad.dxf.start.x, entidad.dxf.start.y
            x2, y2 = entidad.dxf.end.x, entidad.dxf.end.y
            if caja_plano['x_min'] <= x1 <= caja_plano['x_max'] and caja_plano['y_min'] <= y1 <= caja_plano['y_max']:
                largo = math.sqrt((x2 - x1)**2 + (y2 - y1)**2)
                lineas_geometria.append({'geom': LineString([(x1, y1), (x2, y2)]), 'largo': largo})
                
        elif entidad.dxftype() == 'LWPOLYLINE':
            puntos = [(p[0], p[1]) for p in entidad.get_points('xy')]
            if len(puntos) >= 2:
                px, py = puntos[0]
                if caja_plano['x_min'] <= px <= caja_plano['x_max'] and caja_plano['y_min'] <= py <= caja_plano['y_max']:
                    linea_shapely = LineString(puntos)
                    lineas_geometria.append({'geom': linea_shapely, 'largo': linea_shapely.length})

    for etiqueta in textos_etiquetas:
        for linea in lineas_geometria:
            if linea['geom'].distance(etiqueta['punto']) < 500:
                resultados_ml[etiqueta['codigo']] += linea['largo']

    resultados_finales = {}
    for codigo, longitud_total in resultados_ml.items():
        metros_lineales = longitud_total / 1000 
        if metros_lineales > 0:
            if formato_salida == "metros_cuadrados":
                resultados_finales[diccionario_leyenda[codigo]] = {"valor": round(metros_lineales * altura_m, 2), "unidad": "m²"}
            else:
                resultados_finales[diccionario_leyenda[codigo]] = {"valor": round(metros_lineales, 2), "unidad": "ml"}

    return resultados_finales

# ==========================================
# 3. CONECTOR PARA LA INTERFAZ (UI)
# ==========================================
def procesar_todas_las_areas(ruta_dxf, config_json, caja_plano):
    """
    Punto de entrada desde la Interfaz Gráfica (app.py).
    Actualmente en estado STAND BY.
    """
    # ---------------------------------------------------------
    # 🛑 SWITCH DE STAND BY
    # Cambia esto a True cuando quieras habilitar las áreas
    # ---------------------------------------------------------
    MODO_ACTIVO = False 
    
    reporte_final = {}
    
    if not MODO_ACTIVO:
        print("   🚧 Motor de Áreas y Geometría en 'Stand By'. Omitiendo cálculos...")
        return reporte_final

    # --- LÓGICA DURMIENTE (Se ejecutará cuando MODO_ACTIVO = True) ---
    print("\n🚀 INICIANDO EXTRACCIÓN GEOMÉTRICA (ÁREAS Y LÍNEAS)")
    
    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
    except:
        return {}

    lista_extracciones = config_json.get("extracciones", [])

    for regla in lista_extracciones:
        tipo = regla.get("tipo_calculo")
        pestaña = regla.get("pestaña_leyenda")
        
        if tipo in ["area_superficie", "elemento_lineal"]:
            print(f"\n📐 Analizando Geometría: {pestaña}...")
            layout = doc.layouts.get(pestaña)
            if not layout: continue
                
            diccionario = aprender_leyenda(layout)
            if not diccionario: continue
            
            # Aquí es donde usamos tu poderosa función localizar_plano
            # Si la caja_plano que viene de la UI es infinita, buscamos la real
            caja_real = caja_plano
            if caja_plano.get('x_max') == float('inf'):
                caja_buscada = localizar_plano(msp, regla.get("palabra_clave_titulo", ""))
                if caja_buscada: caja_real = caja_buscada

            if tipo == "area_superficie":
                res = calcular_areas_superficie(msp, caja_real, diccionario, ruta_dxf, pestaña)
                if res: reporte_final[pestaña] = res
            elif tipo == "elemento_lineal":
                res = calcular_elementos_lineales(msp, caja_real, diccionario, regla)
                if res: reporte_final[pestaña] = res

    return reporte_final