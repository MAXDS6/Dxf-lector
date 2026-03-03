import ezdxf
import json
import ezdxf.tools.text as text_tools

def search_text_in_dxf(filepath):
    doc = ezdxf.readfile(filepath)
    
    found = []
    
    def process_entity(entity, location):
        if entity.dxftype() in ('TEXT', 'MTEXT'):
            t = getattr(entity.dxf, 'text', '') if entity.dxftype() == 'TEXT' else getattr(entity, 'text', '')
            t = text_tools.plain_text(t)
            # search for clues for F, D, C or lighting legend
            upper_t = t.upper()
            if 'FLUORESCENTE' in upper_t or 'EMBUTIDO' in upper_t or 'FOCO' in upper_t or 'LUMINARIA' in upper_t or 'CINTA LED' in upper_t or 'F' == upper_t.strip() or 'D' == upper_t.strip() or 'LETRAS' in upper_t or len(t) > 30:
                found.append({
                    "location": location,
                    "layer": entity.dxf.layer,
                    "text": t.strip().replace('\n', ' ')[:100],
                    "x": entity.dxf.insert.x,
                    "y": entity.dxf.insert.y
                })
                
    # Modelspace
    for e in doc.modelspace():
        process_entity(e, "ModelSpace")
        
    # Layouts
    for name in doc.layouts.names():
        layout = doc.layouts.get(name)
        for e in layout:
            process_entity(e, f"Layout: {name}")

    with open('search_texts.json', 'w', encoding='utf-8') as f:
        json.dump(found, f, indent=2, ensure_ascii=False)

if __name__ == '__main__':
    search_text_in_dxf('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf')
