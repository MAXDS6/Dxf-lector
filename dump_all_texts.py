import ezdxf
import json
import ezdxf.tools.text as text_tools

def dump_all_texts(filepath):
    doc = ezdxf.readfile(filepath)
    layout = doc.layouts.get('07_iluminación')
    
    texts = []
    
    for entity in layout:
        if entity.dxftype() in ('TEXT', 'MTEXT'):
            t = getattr(entity.dxf, 'text', '') if entity.dxftype() == 'TEXT' else getattr(entity, 'text', '')
            t = text_tools.plain_text(t).strip()
            texts.append({"text": t, "x": entity.dxf.insert.x, "y": entity.dxf.insert.y})
            
    with open('all_texts_ilum.json', 'w', encoding='utf-8') as f:
        json.dump(texts, f, indent=2, ensure_ascii=False)

if __name__ == '__main__':
    dump_all_texts('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf')
