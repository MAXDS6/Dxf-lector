import ezdxf
import json

from processing.dxf_processor import _extraer_leyenda_iluminacion, _extraer_leyenda_enchufes, _es_capa_iluminacion, _es_capa_enchufes

def debug_counts(filepath):
    doc = ezdxf.readfile(filepath)
    
    out = {}
    
    # ILUMINACION
    layout_ilum = doc.layouts.get('07_iluminación')
    leyenda_ilum = _extraer_leyenda_iluminacion(layout_ilum)
    
    counts_ilum = {}
    for entity in layout_ilum:
        if not _es_capa_iluminacion(entity.dxf.layer): continue
        if entity.dxftype() == 'INSERT':
            letra = None
            for attrib in entity.attribs:
                if attrib.dxf.tag.upper() == 'TE':
                    letra = attrib.dxf.text.strip().upper()
            if letra and len(letra) == 1 and letra.isalpha():
                counts_ilum[letra] = counts_ilum.get(letra, 0) + 1
        elif entity.dxftype() in ('TEXT', 'MTEXT'):
            t = getattr(entity.dxf, 'text', '') if entity.dxftype() == 'TEXT' else getattr(entity, 'text', '')
            import ezdxf.tools.text as text_tools
            t = text_tools.plain_text(t).strip().upper()
            if len(t) == 1 and t.isalpha():
                counts_ilum[t] = counts_ilum.get(t, 0) + 1
    
    out['iluminacion'] = {
        'leyenda': leyenda_ilum,
        'plano': counts_ilum
    }
    
    # ENCHUFES
    layout_enc = doc.layouts.get('08_enchufes')
    leyenda_enc = _extraer_leyenda_enchufes(layout_enc)
    
    counts_enc = {}
    for entity in layout_enc:
        capa = entity.dxf.layer
        if not _es_capa_enchufes(capa) and capa != "0": continue
        if entity.dxftype() == 'INSERT':
            name = entity.dxf.name.lower()
            counts_enc[name] = counts_enc.get(name, 0) + 1
            
    out['enchufes'] = {
        'leyenda': leyenda_enc,
        'plano': counts_enc
    }

    with open('debug_out.json', 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

if __name__ == '__main__':
    debug_counts('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf')
