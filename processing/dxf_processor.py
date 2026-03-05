"""
dxf_processor.py
Módulo de procesamiento de archivos DXF.
Detecta ítems de iluminación (por letras) y enchufes (por bloques) y los asocia
a sus descripciones leyendo dinámicamente la leyenda del plano.
"""

import ezdxf
from pathlib import Path
import ezdxf.tools.text as text_tools
from processing.spatial_analysis import extraer_textos_ancla, asignar_sectores

# ---------------------------------------------------------------------------
# Keywords para identificar capas
# ---------------------------------------------------------------------------
_KEYWORDS_ILUMINACION = [
    "iluminacion", "iluminación", "iluminarias", "luminarias",
    "alumbrado", "lighting", "electricidad",
]

_KEYWORDS_ENCHUFES = [
    "sistemas electricos", "sistemas eléctricos", "fa-sistemas",
    "enchufes", "tomada", "outlet",
]


def _es_capa_iluminacion(nombre_capa: str) -> bool:
    nombre_lower = nombre_capa.lower()
    return any(kw in nombre_lower for kw in _KEYWORDS_ILUMINACION)


def _es_capa_enchufes(nombre_capa: str) -> bool:
    nombre_lower = nombre_capa.lower()
    return any(kw in nombre_lower for kw in _KEYWORDS_ENCHUFES)


_KEYWORDS_SANITARIO_TEXTOS = [
    "LAVAMANOS", "WC", "DESAGÜE", "DESAGUE", "SANITARIO", "INODORO",
    "PILETA", "BIDON AGUA", "BIDON - AGUA",
    "PUNTO DE DESAGÜE", "PUNTO DE DESAGUE",
]

# Capas que deben excluirse del escaneo sanitario (son eléctricas / no sanitarias)
_CAPAS_EXCLUIR_SANITARIO = [
    "FA-SISTEMAS", "FA_SISTEMAS ELECTRICOS", "FA_SISTEMAS ELECTRICOS 2",
    "TEXTO_M",
]

# Palabras que indican que el texto NO es sanitario (es eléctrico / otro)
_BLACKLIST_SANITARIO = [
    "ESMALTE AL AGUA", "PINTADO", "REMARCADOR", "CIRCUITO",
    "ALIMENTACION", "ALIMENTACIÓN", "TABLERO", "ENCHUFE",
]

def _es_texto_sanitario(texto: str) -> bool:
    texto_upper = texto.upper()
    # Descartar textos con formato residual / basura
    if ";" in texto_upper and any(c.isdigit() for c in texto_upper[:5]):
        return False
    if "\\F" in texto_upper:
        return False
    # Descartar falsos positivos conocidos
    if any(bl in texto_upper for bl in _BLACKLIST_SANITARIO):
        return False
    return any(kw in texto_upper for kw in _KEYWORDS_SANITARIO_TEXTOS)

def _limpiar_texto_dxf(texto: str) -> str:
    """Limpia la sintaxis de formato de MTEXT de ezdxf."""
    import re
    limpio = texto.replace('\\P', ' - ').replace('\\p', ' - ')
    limpio = re.sub(r'{\\[^;]+;', '', limpio)
    limpio = re.sub(r'\\[a-zA-Z0-9.\-]+;', '', limpio)
    # Limpiar \f (font change) y \L (underline) residuales
    limpio = re.sub(r'\\f[^;]*;', '', limpio, flags=re.IGNORECASE)
    limpio = re.sub(r'\\[LlOo]', '', limpio)
    limpio = limpio.replace('{', '').replace('}', '')
    limpio = text_tools.plain_text(limpio).strip()
    return limpio

# ---------------------------------------------------------------------------
# Extracción de Leyendas
# ---------------------------------------------------------------------------

# Se ha eliminado la función _extraer_leyenda_iluminacion porque el usuario solicitó 
# que solo se cuenten las letras y que no se intente asociarlas con la tabla de leyenda para Iluminación.


def _extraer_leyenda_enchufes(layout) -> dict:
    """Extrae la tabla de leyenda de enchufes."""
    import re
    def limpiar_texto_autocad(texto):
        texto_limpio = re.sub(r'{\\[^;]+;', '', texto)
        texto_limpio = re.sub(r'\\[A-Za-z0-9]+;', '', texto_limpio)
        texto_limpio = texto_limpio.replace('}', '').replace('{', '')
        texto_limpio = texto_limpio.replace('\\P', ' - ')
        return texto_limpio.strip()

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
        if "lamina" in bloque['nombre'].lower() or "viñeta" in bloque['nombre'].lower():
            continue
            
        bx, by = bloque['x'], bloque['y']
        texto_asignado = None
        distancia_min = 100
        
        for texto in textos:
            tx, ty = texto['x'], texto['y']
            if abs(by - ty) <= 2.5 and tx > bx:
                distancia = tx - bx
                if distancia < distancia_min:
                    distancia_min = distancia
                    texto_asignado = texto['texto']
        
        if texto_asignado:
            diccionario_leyenda[bloque['nombre']] = texto_asignado

    return diccionario_leyenda

# ---------------------------------------------------------------------------
# Procesamiento de layouts
# ---------------------------------------------------------------------------

def _procesar_iluminacion(layout, msp, layout_name: str, capas_relevantes: list[str]) -> dict:
    elementos_iluminacion = []
    detalle_bloques: dict[str, dict] = {}
    capas_encontradas: set[str] = set()

    # Escanear el modelo (plano) en lugar del layout (leyenda)
    for entity in msp:
        capa = entity.dxf.layer
        if not (_es_capa_iluminacion(capa) or capa == "0"):
            continue
            
        capas_encontradas.add(capa)
        tipo = entity.dxftype()

        if tipo == "INSERT":
            nombre_bloque = entity.dxf.name
            letra = None
            for attrib in entity.attribs:
                if attrib.dxf.tag.upper() == "TE":
                    letra = attrib.dxf.text.strip().upper()
                    break

            if letra and len(letra) == 1 and letra.isalpha():
                elementos_iluminacion.append({
                    "letra": letra,
                    "x": entity.dxf.insert.x,
                    "y": entity.dxf.insert.y
                })

            if nombre_bloque not in detalle_bloques:
                detalle_bloques[nombre_bloque] = {"cantidad": 0, "letra": letra}
            detalle_bloques[nombre_bloque]["cantidad"] += 1

        elif tipo in ("TEXT", "MTEXT"):
            texto = getattr(entity.dxf, "text", "") if tipo == "TEXT" else getattr(entity, "text", "")
            texto = text_tools.plain_text(texto).strip().upper()
            if len(texto) == 1 and texto.isalpha():
                elementos_iluminacion.append({
                    "letra": texto,
                    "x": entity.dxf.insert.x,
                    "y": entity.dxf.insert.y
                })

    # Extraer sectores del modelo y asignarlos por proximidad
    textos_ancla = extraer_textos_ancla(msp)
    # Consideramos un umbral de 15,000 unidades (ej. 15 metros en mm)
    elementos_mapeados = asignar_sectores(elementos_iluminacion, textos_ancla, distancia_maxima=15000.0)

    # Agrupar por Letra y Sector
    conteo_agrupado = {}
    for elem in elementos_mapeados:
        letra = elem['letra']
        sector = elem['sector']
        clave = (letra, sector)
        conteo_agrupado[clave] = conteo_agrupado.get(clave, 0) + 1

    items = []
    resumen_letras_dict = {}
    
    for (letra, sector), cant in conteo_agrupado.items():
        if sector == "Sector Desconocido":
            nombre_display = f"Símbolo / Letra {letra}"
        else:
            nombre_display = f"Símbolo / Letra {letra} - Sector: {sector}"
            
        items.append({
            "nombre": nombre_display, 
            "letra": letra, 
            "cantidad": cant, 
            "sector": sector
        })
        
        # Agregar al resumen global
        resumen_letras_dict[letra] = resumen_letras_dict.get(letra, 0) + cant
        
    resumen_letras = [{"letra": k, "cantidad": v} for k, v in sorted(resumen_letras_dict.items())]
        
    items = sorted(items, key=lambda x: (x["letra"], x["sector"]))
    total = sum(item["cantidad"] for item in items)

    return {
        "layout": layout_name,
        "capas_analizadas": capas_relevantes,
        "capas_en_layout": sorted(capas_encontradas),
        "resumen_letras": resumen_letras,
        "items": items,
        "total_items": total,
        "detalle_bloques": {
            k: v for k, v in sorted(detalle_bloques.items(), key=lambda x: -x[1]["cantidad"])
        },
    }

def _procesar_enchufes(layout, msp, layout_name: str, capas_relevantes: list[str]) -> dict:
    diccionario_leyenda = _extraer_leyenda_enchufes(layout)
    capas_encontradas: set[str] = set()

    conteo_model_space = {nombre: 0 for nombre in diccionario_leyenda.keys()}
    conteo_layout = {nombre: 0 for nombre in diccionario_leyenda.keys()}

    for entidad in msp:
        capa = entidad.dxf.layer
        if _es_capa_enchufes(capa) or capa == "0":
            capas_encontradas.add(capa)
        if entidad.dxftype() == 'INSERT':
            nombre_bloque = entidad.dxf.name
            if nombre_bloque in conteo_model_space:
                conteo_model_space[nombre_bloque] += 1

    for entidad in layout:
        capa = entidad.dxf.layer
        if _es_capa_enchufes(capa) or capa == "0":
            capas_encontradas.add(capa)
        if entidad.dxftype() == 'INSERT':
            nombre_bloque = entidad.dxf.name
            if nombre_bloque in conteo_layout:
                conteo_layout[nombre_bloque] += 1

    items = []
    total = 0
    for nombre_bloque, descripcion in diccionario_leyenda.items():
        cantidad_real = conteo_model_space[nombre_bloque] + max(0, conteo_layout[nombre_bloque] - 1)
        if cantidad_real > 0:
            items.append({"nombre": descripcion, "cantidad": cantidad_real})
            total += cantidad_real

    items = sorted(items, key=lambda x: -x["cantidad"])

    return {
        "layout": layout_name,
        "capas_analizadas": capas_relevantes,
        "capas_en_layout": sorted(capas_encontradas),
        "items": items,
        "total_items": total,
    }

def _procesar_sanitario(layout, msp, layout_name: str) -> dict:
    conteo_textos = {}
    capas_encontradas: set[str] = set()
    capas_excluir = {c.upper() for c in _CAPAS_EXCLUIR_SANITARIO}
    
    for entidad in msp:
        # Saltar capas que son claramente eléctricas / no sanitarias
        capa = entidad.dxf.layer
        if capa.upper() in capas_excluir:
            continue

        if entidad.dxftype() in ('TEXT', 'MTEXT'):
            texto_raw = getattr(entidad.dxf, 'text', '') if entidad.dxftype() == 'TEXT' else getattr(entidad, 'text', '')
            texto_limpio = _limpiar_texto_dxf(texto_raw).upper()
            
            if _es_texto_sanitario(texto_limpio):
                capas_encontradas.add(capa)
                # Acortar textos muy largos
                if len(texto_limpio) > 80:
                    texto_limpio = texto_limpio[:77] + "..."
                conteo_textos[texto_limpio] = conteo_textos.get(texto_limpio, 0) + 1

    items = []
    total = sum(conteo_textos.values())
    
    for texto, cantidad in conteo_textos.items():
        items.append({"nombre": texto, "cantidad": cantidad})
        
    items = sorted(items, key=lambda x: -x["cantidad"])

    return {
        "layout": layout_name,
        "capas_analizadas": ["(Búsqueda Global por Textos)"],
        "capas_en_layout": sorted(capas_encontradas),
        "items": items,
        "total_items": total,
    }


# ---------------------------------------------------------------------------
# Procesamiento de terminaciones (símbolos)
# ---------------------------------------------------------------------------

# Bloques de símbolo de terminaciones y su tag de atributo
_SIMBOLOS_TERMINACIONES = {
    "INDICAÇÃO PAREDE": {"tag": "PR", "categoria": "Muro"},
    "INDICAÇÃO PISO":   {"tag": "PI", "categoria": "Piso"},
    "INDICAÇÃO TETO":   {"tag": "TE", "categoria": "Cielo"},
}

def _extraer_leyenda_terminaciones(layout) -> dict:
    """Extrae las dos tablas de leyenda del layout de terminaciones.
    
    Usa los encabezados 'NOMENCLATURA - TERMINACIONES' y 'NOMENCLATURA - TABIQUES'
    para separar las dos tablas por zona Y.
    
    Devuelve: {"terminaciones": {"1": "desc...", ...}, "tabiques": {"01": "desc...", ...}}
    """
    textos = []
    for ent in layout:
        if ent.dxftype() in ('TEXT', 'MTEXT'):
            raw = ent.dxf.text if ent.dxftype() == 'TEXT' else ent.text
            limpio = _limpiar_texto_dxf(raw)
            if limpio.strip():
                textos.append({
                    'texto': limpio,
                    'x': ent.dxf.insert.x,
                    'y': ent.dxf.insert.y,
                })

    # Localizar los encabezados para determinar las zonas Y
    y_enc_term = None
    y_enc_tab = None
    for t in textos:
        txt_upper = t['texto'].upper()
        if 'NOMENCLATURA' in txt_upper and 'TERMINACION' in txt_upper:
            y_enc_term = t['y']
        elif 'NOMENCLATURA' in txt_upper and 'TABIQUE' in txt_upper:
            y_enc_tab = t['y']

    _ignorar_upper = {'NOTAS', 'OBSERVACIONES IMPORTANTES', 'N°', 'Nº', 'N░',
                      'SIMBOLOGÍA', 'SIMBOLOG═A', 'DESRIPCCIO', 'DESRIPCCIËN',
                      'DESRIPCCIÓN', 'DESCRIPCIÓN', 'DESCRIPCION',
                      'PARED', 'PLANTA DE TERMINACIONES', 'NOMENCLATURA - TERMINACIONES',
                      'NOMENCLATURA - TABIQUES'}

    def _emparejar(zona_textos):
        numeros = []
        descripciones = []
        for t in zona_textos:
            txt = t['texto'].strip()
            if txt.isdigit() and len(txt) <= 2:
                numeros.append(t)
            elif len(txt) > 10 and txt.upper() not in _ignorar_upper:
                descripciones.append(t)
        resultado = {}
        usados = set()
        for num_t in numeros:
            mejor = None
            mejor_dist = float('inf')
            ny = num_t['y']
            for i, desc_t in enumerate(descripciones):
                if i in usados:
                    continue
                dist = abs(ny - desc_t['y'])
                if dist < mejor_dist:
                    mejor_dist = dist
                    mejor = (i, desc_t['texto'])
            if mejor and mejor_dist < 30:
                usados.add(mejor[0])
                resultado[num_t['texto']] = mejor[1]
        return resultado

    ley_term = {}
    ley_tab = {}

    if y_enc_term is not None:
        zona = [t for t in textos if t['y'] < y_enc_term]
        ley_term = _emparejar(zona)

    if y_enc_tab is not None:
        # Tabiques: textos entre encabezado de tabiques y encabezado de terminaciones
        zona = [t for t in textos
                if t['y'] < y_enc_tab and (y_enc_term is None or t['y'] > y_enc_term)]
        ley_tab = _emparejar(zona)
        # Si no se encontraron números sueltos, asignar secuencial por posición Y
        if not ley_tab:
            descs = [t for t in zona
                     if not t['texto'].strip().isdigit()
                     and len(t['texto'].strip()) > 10
                     and t['texto'].upper() not in _ignorar_upper]
            descs_sorted = sorted(descs, key=lambda t: -t['y'])  # top-to-bottom
            for idx, d in enumerate(descs_sorted, start=1):
                ley_tab[f"{idx:02d}"] = d['texto']

    # Acortar descripciones de tabiques: solo el nombre, sin materialidad
    for k in ley_tab:
        txt = ley_tab[k]
        for sep in [' - MATERIALIDAD', '. MATERIALIDAD', '.  - MATERIALIDAD']:
            if sep.upper() in txt.upper():
                idx_sep = txt.upper().index(sep.upper())
                txt = txt[:idx_sep].rstrip('. ')
                break
        ley_tab[k] = txt

    return {"terminaciones": ley_term, "tabiques": ley_tab}


def _procesar_terminaciones(layout, msp, layout_name: str) -> dict:
    """Cuenta símbolos de terminaciones (PAREDE/PISO/TETO) en ModelSpace,
    agrupa por número y muestra ambas nomenclaturas (terminación + tabique)."""
    leyendas = _extraer_leyenda_terminaciones(layout) if layout else {}
    ley_term = leyendas.get("terminaciones", {})
    ley_tab = leyendas.get("tabiques", {})

    # Contar símbolos en ModelSpace
    conteo: dict[str, dict[str, int]] = {}  # {categoria: {numero: cantidad}}
    for ent in msp:
        if ent.dxftype() != 'INSERT' or ent.dxf.layer != 'SIMBOLO_OBRA':
            continue
        nombre = ent.dxf.name
        if nombre not in _SIMBOLOS_TERMINACIONES:
            continue
        info = _SIMBOLOS_TERMINACIONES[nombre]
        tag = info['tag']
        cat = info['categoria']
        for a in ent.attribs:
            if a.dxf.tag.upper() == tag:
                num = a.dxf.text.strip()
                if cat not in conteo:
                    conteo[cat] = {}
                conteo[cat][num] = conteo[cat].get(num, 0) + 1

    def _buscar(leyenda, num):
        return leyenda.get(num) or leyenda.get(num.lstrip('0') or '0') or ""

    # Recopilar todos los números únicos
    todos_nums = set()
    for cat_dict in conteo.values():
        todos_nums.update(cat_dict.keys())

    items = []
    total = 0
    orden_categorias = ['Muro', 'Piso', 'Cielo']
    for cat in orden_categorias:
        nums = conteo.get(cat, {})
        for num in sorted(nums.keys()):
            desc_term = _buscar(ley_term, num)
            desc_tab = _buscar(ley_tab, num)

            # Ocultar ítems sin descripción en ninguna leyenda
            if not desc_term and not desc_tab:
                continue

            cant = nums[num]
            items.append({
                "numero": num,
                "categoria": cat,
                "terminacion": desc_term,
                "tabique": desc_tab,
                "cantidad": cant,
            })
            total += cant

    return {
        "layout": layout_name,
        "capas_analizadas": ["SIMBOLO_OBRA"],
        "capas_en_layout": [],
        "leyenda_terminaciones": ley_term,
        "leyenda_tabiques": ley_tab,
        "items": items,
        "total_items": total,
    }

# ---------------------------------------------------------------------------
# Nombres de layouts / pestañas a analizar
# ---------------------------------------------------------------------------
_LAYOUT_ILUMINACION = "07_iluminación"
_LAYOUT_ENCHUFES = "08_enchufes"


def process_dxf(filepath: str) -> dict:
    filepath = Path(filepath)
    doc = ezdxf.readfile(str(filepath))

    layouts_disponibles = [name for name in doc.layouts.names() if name != "Model"]
    
    capas_iluminacion = sorted(set(
        layer.dxf.name for layer in doc.layers
        if _es_capa_iluminacion(layer.dxf.name)
    ))

    capas_enchufes = sorted(set(
        layer.dxf.name for layer in doc.layers
        if _es_capa_enchufes(layer.dxf.name)
    ))

    # --- Iluminación ---
    resultado_iluminacion = {}
    msp = doc.modelspace()
    try:
        layout_ilum = doc.layouts.get(_LAYOUT_ILUMINACION)
        resultado_iluminacion = _procesar_iluminacion(layout_ilum, msp, _LAYOUT_ILUMINACION, capas_iluminacion)
    except KeyError:
        resultado_iluminacion = {
            "layout": _LAYOUT_ILUMINACION,
            "error": f"No se encontró la pestaña '{_LAYOUT_ILUMINACION}'",
            "layouts_disponibles": layouts_disponibles,
            "items": [],
            "total_items": 0,
        }

    # --- Enchufes ---
    resultado_enchufes = {}
    try:
        layout_enc = doc.layouts.get(_LAYOUT_ENCHUFES)
        resultado_enchufes = _procesar_enchufes(layout_enc, msp, _LAYOUT_ENCHUFES, capas_enchufes)
    except KeyError:
        resultado_enchufes = {
            "layout": _LAYOUT_ENCHUFES,
            "error": f"No se encontró la pestaña '{_LAYOUT_ENCHUFES}'",
            "layouts_disponibles": layouts_disponibles,
            "items": [],
            "total_items": 0,
        }

    # --- Sanitario ---
    resultado_sanitario = {}
    _LAYOUT_SANITARIO = "09_sanitario"
    try:
        layout_san = doc.layouts.get(_LAYOUT_SANITARIO)
        resultado_sanitario = _procesar_sanitario(layout_san, msp, _LAYOUT_SANITARIO)
    except KeyError:
        resultado_sanitario = {
            "layout": _LAYOUT_SANITARIO,
            "error": f"No se encontró la pestaña '{_LAYOUT_SANITARIO}'",
            "layouts_disponibles": layouts_disponibles,
            "items": [],
            "total_items": 0,
        }

    # --- Terminaciones ---
    resultado_terminaciones = {}
    _LAYOUT_TERMINACIONES = "06_TERMINACIONES"
    try:
        layout_term = doc.layouts.get(_LAYOUT_TERMINACIONES)
        resultado_terminaciones = _procesar_terminaciones(layout_term, msp, _LAYOUT_TERMINACIONES)
    except KeyError:
        resultado_terminaciones = {
            "layout": _LAYOUT_TERMINACIONES,
            "error": f"No se encontró la pestaña '{_LAYOUT_TERMINACIONES}'",
            "layouts_disponibles": layouts_disponibles,
            "items": [],
            "total_items": 0,
        }

    return {
        "archivo": filepath.name,
        "layouts_disponibles": layouts_disponibles,
        "iluminacion": resultado_iluminacion,
        "enchufes": resultado_enchufes,
        "sanitario": resultado_sanitario,
        "terminaciones": resultado_terminaciones,
    }

def listar_capas(filepath: str) -> list[str]:
    doc = ezdxf.readfile(str(filepath))
    return sorted(layer.dxf.name for layer in doc.layers)

def listar_layouts(filepath: str) -> list[str]:
    doc = ezdxf.readfile(str(filepath))
    return [name for name in doc.layouts.names()]
