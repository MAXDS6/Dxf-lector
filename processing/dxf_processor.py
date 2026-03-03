"""
dxf_processor.py
Módulo de procesamiento de archivos DXF.
Detecta ítems de iluminación (por letras) y enchufes (por bloques) y los asocia
a sus descripciones leyendo dinámicamente la leyenda del plano.
"""

import ezdxf
from pathlib import Path
import ezdxf.tools.text as text_tools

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


def _limpiar_texto_dxf(texto: str) -> str:
    """Limpia la sintaxis de formato de MTEXT de ezdxf."""
    limpio = text_tools.plain_text(texto)
    return limpio.strip()

# ---------------------------------------------------------------------------
# Extracción de Leyendas
# ---------------------------------------------------------------------------

def _extraer_leyenda_iluminacion(layout) -> dict:
    """Extrae la tabla de leyenda de iluminación. Retorna dict: {letra: descripcion}."""
    textos = []
    bloques = []
    
    for entity in layout:
        tipo = entity.dxftype()
        if tipo in ("TEXT", "MTEXT"):
            texto = getattr(entity.dxf, "text", "") if tipo == "TEXT" else getattr(entity, "text", "")
            if texto:
                textos.append({"text": _limpiar_texto_dxf(texto), "x": entity.dxf.insert.x, "y": entity.dxf.insert.y})
        elif tipo == "INSERT":
            attrs = {attrib.dxf.tag.upper(): attrib.dxf.text.strip() for attrib in entity.attribs}
            bloques.append({"name": entity.dxf.name, "x": entity.dxf.insert.x, "y": entity.dxf.insert.y, "attrs": attrs})
            
    if not textos: return {}
    min_x = min(t["x"] for t in textos)
    
    textos_leyenda = [t for t in textos if t["x"] < min_x + 5000]
    
    letras_leyenda = []
    for t in textos_leyenda:
        txt = t["text"].upper()
        if len(txt) == 1 and txt.isalpha():
            letras_leyenda.append({"letra": txt, "x": t["x"], "y": t["y"]})
            
    for b in bloques:
        if b["x"] < min_x + 5000:
            if "TE" in b["attrs"] and len(b["attrs"]["TE"]) == 1 and b["attrs"]["TE"].isalpha():
                letras_leyenda.append({"letra": b["attrs"]["TE"].upper(), "x": b["x"], "y": b["y"]})

    descripciones = [t for t in textos_leyenda if len(t["text"]) > 3]
    
    mapping = {}
    for l in letras_leyenda:
        closest_desc = None
        min_dist = float('inf')
        for d in descripciones:
            dy = abs(l["y"] - d["y"])
            if dy < 50:
                if dy < min_dist:
                    min_dist = dy
                    closest_desc = d["text"]
        if closest_desc:
            mapping[l["letra"]] = closest_desc
            
    return mapping


def _extraer_leyenda_enchufes(layout) -> dict:
    """Extrae la tabla de leyenda de enchufes. Retorna dict: {nombre_bloque: descripcion}."""
    textos = []
    bloques_leyenda = []
    
    for entity in layout:
        tipo = entity.dxftype()
        if tipo in ("TEXT", "MTEXT"):
            texto = getattr(entity.dxf, "text", "") if tipo == "TEXT" else getattr(entity, "text", "")
            if texto:
                textos.append({"text": _limpiar_texto_dxf(texto), "x": entity.dxf.insert.x, "y": entity.dxf.insert.y})
        elif tipo == "INSERT":
            bloques_leyenda.append({"name": entity.dxf.name, "x": entity.dxf.insert.x, "y": entity.dxf.insert.y})
            
    if not textos: return {}
    min_x = min(t["x"] for t in textos)
    
    textos_leyenda = [t for t in textos if t["x"] < min_x + 5000 and len(t["text"]) > 3]
    bloques_izq = [b for b in bloques_leyenda if b["x"] < min_x + 5000]
    
    mapping = {}
    for b in bloques_izq:
        closest_desc = None
        min_dist = float('inf')
        for t in textos_leyenda:
            dy = abs(b["y"] - t["y"])
            if dy < 30:
                if dy < min_dist:
                    min_dist = dy
                    closest_desc = t["text"]
        
        if closest_desc:
            nombre_lower = b["name"].lower()
            if 'viñeta' not in nombre_lower and 'lamina' not in nombre_lower:
                mapping[nombre_lower] = closest_desc
            
    return mapping

# ---------------------------------------------------------------------------
# Procesamiento de layouts
# ---------------------------------------------------------------------------

def _procesar_iluminacion(layout, msp, layout_name: str, capas_relevantes: list[str]) -> dict:
    leyenda = _extraer_leyenda_iluminacion(layout)
    conteo_letras: dict[str, int] = {}
    detalle_bloques: dict[str, dict] = {}
    capas_encontradas: set[str] = set()

    # Escanear el modelo (plano) en lugar del layout (leyenda)
    for entity in msp:
        capa = entity.dxf.layer
        if not _es_capa_iluminacion(capa):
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
                conteo_letras[letra] = conteo_letras.get(letra, 0) + 1

            if nombre_bloque not in detalle_bloques:
                detalle_bloques[nombre_bloque] = {"cantidad": 0, "letra": letra}
            detalle_bloques[nombre_bloque]["cantidad"] += 1

        elif tipo in ("TEXT", "MTEXT"):
            texto = getattr(entity.dxf, "text", "") if tipo == "TEXT" else getattr(entity, "text", "")
            texto = text_tools.plain_text(texto).strip().upper()
            if len(texto) == 1 and texto.isalpha():
                conteo_letras[texto] = conteo_letras.get(texto, 0) + 1

    # Agrupar usando la leyenda extraída dinámicamente
    items = []
    
    # IMPORTANTE: Filtrar opcionalmente para solo mostrar letras que aparezcan en la leyenda, o mostrar todas.
    # El usuario dijo: "cuentes todos los simbolos u o letras que aparecen en la tabla y también en el plano"
    for letra, cant in conteo_letras.items():
        if letra in leyenda:
            desc = leyenda[letra]
            display_name = desc
        else:
            display_name = f"[{letra}] Ítem No Definido en Leyenda"
        
        items.append({"nombre": display_name, "letra": letra, "cantidad": cant})
        
    items = sorted(items, key=lambda x: x["nombre"])
    total = sum(item["cantidad"] for item in items)

    return {
        "layout": layout_name,
        "capas_analizadas": capas_relevantes,
        "capas_en_layout": sorted(capas_encontradas),
        "items": items,
        "total_items": total,
        "detalle_bloques": {
            k: v for k, v in sorted(detalle_bloques.items(), key=lambda x: -x[1]["cantidad"])
        },
    }

def _procesar_enchufes(layout, msp, layout_name: str, capas_relevantes: list[str]) -> dict:
    leyenda = _extraer_leyenda_enchufes(layout)
    conteo_bloques: dict[str, int] = {}
    capas_encontradas: set[str] = set()

    for entity in msp:
        capa = entity.dxf.layer

        es_capa_enc = _es_capa_enchufes(capa)
        es_capa_cero = (capa == "0")

        if not es_capa_enc and not es_capa_cero:
            continue
            
        capas_encontradas.add(capa)
        tipo = entity.dxftype()

        if tipo == "INSERT":
            nombre_bloque = entity.dxf.name
            nombre_lower = nombre_bloque.lower()

            # Contar bloques con equivalencia en la leyenda o en capas de enchufes
            if nombre_lower in leyenda:
                display_name = leyenda[nombre_lower]
                conteo_bloques[display_name] = conteo_bloques.get(display_name, 0) + 1
            elif es_capa_enc:
                # Si está en la capa de enchufes pero no está en la leyenda, se agrupa por nombre de bloque si
                # es de tipo relevante aproximado.
                if "tomada" in nombre_lower or "elec" in nombre_lower or "ponto" in nombre_lower or "telefone" in nombre_lower or "cmr" in nombre_lower or "som" in nombre_lower:
                    display_name = f"Genérico: {nombre_bloque}"
                    conteo_bloques[display_name] = conteo_bloques.get(display_name, 0) + 1


    items = sorted(
        [{"nombre": nombre, "cantidad": cant} for nombre, cant in conteo_bloques.items()],
        key=lambda x: -x["cantidad"],
    )
    total = sum(item["cantidad"] for item in items)

    return {
        "layout": layout_name,
        "capas_analizadas": capas_relevantes,
        "capas_en_layout": sorted(capas_encontradas),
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

    return {
        "archivo": filepath.name,
        "layouts_disponibles": layouts_disponibles,
        "iluminacion": resultado_iluminacion,
        "enchufes": resultado_enchufes,
    }

def listar_capas(filepath: str) -> list[str]:
    doc = ezdxf.readfile(str(filepath))
    return sorted(layer.dxf.name for layer in doc.layers)

def listar_layouts(filepath: str) -> list[str]:
    doc = ezdxf.readfile(str(filepath))
    return [name for name in doc.layouts.names()]
