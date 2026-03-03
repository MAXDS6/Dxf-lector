import ezdxf
import sys
import codecs

sys.stdout = codecs.getwriter("utf-8")(sys.stdout.detach())

def explore_full(filepath, layout_name):
    print(f"\n--- {layout_name} ---")
    doc = ezdxf.readfile(filepath)
    layout = doc.layouts.get(layout_name)
    
    texts = []
    
    for e in layout:
        if e.dxftype() in ('TEXT', 'MTEXT'):
            t = getattr(e.dxf, 'text', '') if e.dxftype() == 'TEXT' else getattr(e, 'text', '')
            texts.append({'text': t.replace('\n', ' ').strip(), 'x': e.dxf.insert.x, 'y': e.dxf.insert.y})

    texts.sort(key=lambda t: t['x'])
    
    for t in texts:
        if len(t['text']) == 1 and t['text'].isalpha():
            print(f"Single letter: '{t['text']}' at x={t['x']:.1f}, y={t['y']:.1f}")

    print("\nPotential descriptions (x > 300 or similar):")
    for t in texts:
        if len(t['text']) > 5:
            print(f"'{t['text'][:50]}' at x={t['x']:.1f}, y={t['y']:.1f}")

if __name__ == '__main__':
    explore_full('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf', '07_iluminación')
