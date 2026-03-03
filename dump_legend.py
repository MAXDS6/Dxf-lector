import ezdxf
import json

def dump_legend(filepath, layout_name, out_file):
    doc = ezdxf.readfile(filepath)
    layout = doc.layouts.get(layout_name)
    
    data = {"texts": [], "blocks": []}
    
    for e in layout:
        if e.dxftype() in ('TEXT', 'MTEXT'):
            t = getattr(e.dxf, 'text', '') if e.dxftype() == 'TEXT' else getattr(e, 'text', '')
            data["texts"].append({'text': t.replace('\n', ' ').strip(), 'x': e.dxf.insert.x, 'y': e.dxf.insert.y})
        elif e.dxftype() == 'INSERT':
            attrs = {}
            for attrib in e.attribs:
                attrs[attrib.dxf.tag] = attrib.dxf.text
            data["blocks"].append({'name': e.dxf.name, 'x': e.dxf.insert.x, 'y': e.dxf.insert.y, 'attrs': attrs})

    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

if __name__ == '__main__':
    dump_legend('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf', '07_iluminación', 'ilum_data.json')
