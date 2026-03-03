import ezdxf

def analyze_legend(filepath, layout_name):
    doc = ezdxf.readfile(filepath)
    layout = doc.layouts.get(layout_name)

    texts = []
    inserts = []

    for e in layout:
        if e.dxftype() == 'MTEXT':
            texts.append({'text': e.text.replace('\n', ' ').strip(), 'x': e.dxf.insert.x, 'y': e.dxf.insert.y})
        elif e.dxftype() == 'INSERT':
            inserts.append({'name': e.dxf.name, 'x': e.dxf.insert.x, 'y': e.dxf.insert.y})

    # The legend table is usually a vertical list of items.
    # Let's find all texts that are in the left part of the drawing
    if not texts:
        print("No texts found")
        return

    min_x = min(t['x'] for t in texts)
    max_x = max(t['x'] for t in texts)
    
    # Let's just sort texts by Y descending (top to bottom)
    # in the leftmost 20% of the screen
    left_threshold = min_x + (max_x - min_x) * 0.2
    table_texts = [t for t in texts if t['x'] < left_threshold]
    table_texts.sort(key=lambda t: t['y'], reverse=True)

    print(f'--- {layout_name} Potential legend items ---')
    unmatched_count = 0
    for t in table_texts:
        if len(t['text']) < 3: 
            continue # skip single letters
            
        closest_insert = None
        min_dist = float('inf')
        for ins in inserts:
            dx = abs(ins['x'] - t['x'])
            dy = abs(ins['y'] - t['y'])
            
            # The block is usually on the same line (small dy) and usually to the left (text.x > ins.x)
            if dy < 50 and ins['x'] < t['x'] + 100: 
                dist = (dx**2 + dy**2)**0.5
                if dist < min_dist:
                    min_dist = dist
                    closest_insert = ins
        
        if closest_insert and min_dist < 100:
            print(f"MATCH: Text={t['text'][:50]!r} -> Block={closest_insert['name']!r} (dist={min_dist:.1f})")
        else:
            unmatched_count += 1
            if unmatched_count < 10:
                print(f"UNMATCHED: {t['text'][:50]!r}")

analyze_legend('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf', '08_enchufes')
analyze_legend('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf', '07_iluminación')
