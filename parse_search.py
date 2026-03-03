import json

with open('search_texts.json', encoding='utf-8') as f:
    texts = json.load(f)

results = []
for t in texts:
    txt = t['text'].upper()
    if 'LUMINARIA' in txt or 'FLUORESCENTE' in txt or 'EMBUTIDO' in txt or 'FOCO' in txt or 'CINTA LED' in txt or 'SPOT' in txt or 'HALOGEN' in txt:
        results.append(f"[{t['location']}] Layer {t['layer']} | x={t['x']:.1f}, y={t['y']:.1f}: {t['text']}")

with open('search_clues.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, indent=2, ensure_ascii=False)
