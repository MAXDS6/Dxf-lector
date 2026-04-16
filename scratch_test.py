from rapidfuzz import fuzz

def _extract_keywords(text: str) -> set[str]:
    _STOPWORDS = {
        "DE", "LA", "EL", "LOS", "LAS", "EN", "CON", "PARA", "POR",
        "DEL", "AL", "UN", "UNA", "SU", "MAS", "Y", "O", "A", "E",
        "QUE", "SE", "NO", "ES",
    }
    words = text.upper().split()
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS}

def _keyword_overlap_ratio(query_keywords: set[str], candidate_text: str) -> float:
    if not query_keywords:
        return 1.0
    candidate_upper = candidate_text.upper()
    hits = sum(1 for kw in query_keywords if kw in candidate_upper)
    return hits / len(query_keywords)

queries = ["Tubo PVC 110mm", "Fuente de poder 12V", "Codo Cobre 3/4"]
targets = ["Tubo de PVC Sanitario 110mm de 3 Metros Gris", "Fuente de Poder Exterior 120w 12v Pack x2", "Codo Cobre 3/4x90 HE"]

for q, t in zip(queries, targets):
    
    q_kw = _extract_keywords(q)
    overlap = _keyword_overlap_ratio(q_kw, t)
    
    # Old logic
    s1 = fuzz.token_sort_ratio(q, t)
    s2 = fuzz.token_set_ratio(q, t)
    old_base = s1 * 0.6 + s2 * 0.4
    
    if overlap < 0.5:
        old_pen = 0.4 + (overlap * 0.6)
    elif overlap < 0.75:
        old_pen = 0.7 + ((overlap - 0.5) * 1.2)
    else:
        old_pen = 1.0
    old_final = old_base * old_pen
    
    # New logic
    new_base = fuzz.WRatio(q, t)
    if overlap == 0 and len(q_kw) > 0:
        new_pen = 0.5
    elif overlap < 0.4:
        new_pen = 0.85
    else:
        new_pen = 1.0
    new_final = new_base * new_pen
    
    print(f"[{q}] vs [{t}]")
    print(f"  Old: Base={old_base:.1f}, Pen={old_pen:.2f} -> Final={old_final:.1f}")
    print(f"  New: Base={new_base:.1f}, Pen={new_pen:.2f} -> Final={new_final:.1f}")
    print("-" * 40)
