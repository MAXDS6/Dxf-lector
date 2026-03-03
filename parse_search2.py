import json

with open('search_texts.json', encoding='utf-8') as f:
    texts = json.load(f)

letters_f_d_c = [t for t in texts if t['text'].strip() in ['F', 'D', 'C', 'E']]

# print their bounding boxes to see if they are a legend (clustered) or scattered
xs = [t['x'] for t in letters_f_d_c]
ys = [t['y'] for t in letters_f_d_c]

print(f"Letters F,D,C summary: N={len(letters_f_d_c)}")
if xs:
    print(f"X range: {min(xs)} to {max(xs)}")
    print(f"Y range: {min(ys)} to {max(ys)}")

# Is there any point clustered together?
# A legend would be e.g.
# x1, y1 = 'F'
# x1, y1 - 20 = 'D'
# x1, y1 - 40 = 'C'

for t1 in letters_f_d_c:
    for t2 in letters_f_d_c:
        if t1 != t2:
            dx = abs(t1['x'] - t2['x'])
            dy = abs(t1['y'] - t2['y'])
            # if they have same X but different Y, they might be in a vertical list
            if dx < 10 and 10 < dy < 1000:
                print(f"Potential legend pair: {t1['text']} at y={t1['y']:.1f} and {t2['text']} at y={t2['y']:.1f} (dx={dx:.1f})")

