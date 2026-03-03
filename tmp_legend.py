import ezdxf

def explore_legend(filepath, layout_name, f):
    f.write(f"\n--- {layout_name} ---\n")
    doc = ezdxf.readfile(filepath)
    layout = doc.layouts.get(layout_name)
    
    texts = []
    blocks = []
    
    for e in layout:
        if e.dxftype() in ('TEXT', 'MTEXT'):
            t = getattr(e.dxf, 'text', '') if e.dxftype() == 'TEXT' else getattr(e, 'text', '')
            texts.append({'text': t.replace('\n', ' ').strip(), 'x': e.dxf.insert.x, 'y': e.dxf.insert.y, 'type': e.dxftype()})
        elif e.dxftype() == 'INSERT':
            attrs = {}
            for attrib in e.attribs:
                attrs[attrib.dxf.tag] = attrib.dxf.text
            blocks.append({'name': e.dxf.name, 'x': e.dxf.insert.x, 'y': e.dxf.insert.y, 'attrs': attrs})

    if not texts: return
    
    min_x = min(t['x'] for t in texts)
    max_x = max(t['x'] for t in texts)
    left_limit = min_x + (max_x - min_x) * 0.25
    
    legend_texts = [t for t in texts if t['x'] <= left_limit]
    legend_texts.sort(key=lambda t: t['y'], reverse=True)
    
    f.write("Legend texts (y, x, text):\n")
    for t in legend_texts:
        if len(t['text']) > 0:
            f.write(f"  {t['y']:.1f}, {t['x']:.1f}: {t['text'][:60]}\n")
            
    f.write("\nBlocks near left:\n")
    left_blocks = [b for b in blocks if b['x'] <= left_limit + (max_x - min_x) * 0.1]
    left_blocks.sort(key=lambda b: b['y'], reverse=True)
    for b in left_blocks:
        f.write(f"  {b['y']:.1f}, {b['x']:.1f}: {b['name']} {b['attrs']}\n")

if __name__ == '__main__':
    with open('tmp_legend_out.txt', 'w', encoding='utf-8') as f:
        explore_legend('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf', '07_iluminación', f)
        explore_legend('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf', '08_enchufes', f)
