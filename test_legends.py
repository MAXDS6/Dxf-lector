import ezdxf
import sys
import codecs

# Use UTF-8 encoding for standard output to avoid encoding errors on Windows
sys.stdout = codecs.getwriter("utf-8")(sys.stdout.detach())

def _limpiar_texto_dxf(texto: str) -> str:
    """Limpia la sintaxis de formato de MTEXT de ezdxf."""
    import re
    # Eliminar formato como {\fArial|b0...;Texto}
    # Tomamos lo que viene después del último ';' adentro de llaves, 
    # o usamos regex. Una forma más sencilla para el texto de la leyenda es ezdxf inline codes.
    # Pero una limpieza rápida:
    import ezdxf.tools.text as text_tools
    limpio = text_tools.plain_text(texto)
    return limpio.strip()

def _extraer_leyenda_iluminacion(layout):
    textos = []
    bloques = []
    
    for entity in layout:
        tipo = entity.dxftype()
        if tipo in ("TEXT", "MTEXT"):
            texto = ""
            if hasattr(entity.dxf, "text"):
                texto = entity.dxf.text.strip()
            if texto:
                textos.append({"text": _limpiar_texto_dxf(texto), "x": entity.dxf.insert.x, "y": entity.dxf.insert.y})
        elif tipo == "INSERT":
            attrs = {}
            for attrib in entity.attribs:
                attrs[attrib.dxf.tag.upper()] = attrib.dxf.text.strip()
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

def _extraer_leyenda_enchufes(layout):
    textos = []
    bloques_leyenda = []
    
    for entity in layout:
        tipo = entity.dxftype()
        if tipo in ("TEXT", "MTEXT"):
            texto = ""
            if hasattr(entity.dxf, "text"):
                texto = entity.dxf.text.strip()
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
            if dy < 30: # adjusted since lines are close
                if dy < min_dist:
                    min_dist = dy
                    closest_desc = t["text"]
        
        if closest_desc:
            # Usually decorative blocks in the legend don't need mappings, but let's filter out
            # only blocks that look like symbols.
            # Actually, to be safe, filter blocks that have description matching ENCHUFE or PUNTO
            if 'viñeta' not in b["name"].lower() and 'lamina' not in b["name"].lower():
                mapping[b["name"].lower()] = closest_desc
            
    return mapping

if __name__ == '__main__':
    doc = ezdxf.readfile('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf')
    layout_ilum = doc.layouts.get('07_iluminación')
    mapping_ilum = _extraer_leyenda_iluminacion(layout_ilum)
    print("Mapping Iluminación:")
    for k, v in mapping_ilum.items():
        print(f"  {k}: {v}")
        
    layout_enc = doc.layouts.get('08_enchufes')
    mapping_enc = _extraer_leyenda_enchufes(layout_enc)
    print("\nMapping Enchufes:")
    for k, v in mapping_enc.items():
        print(f"  {k}: {v}")
