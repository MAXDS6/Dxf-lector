"""
dxf_processor.py
Módulo de procesamiento de archivos DXF.
Detecta ítems de iluminación (por letras) y enchufes (por bloques) automáticamente.
"""

import ezdxf
from pathlib import Path
from collections import defaultdict

# ---------------------------------------------------------------------------
# Keywords para identificar capas
# ---------------------------------------------------------------------------
_KEYWORDS_ILUMINACION = [
    "iluminacion", "iluminación", "iluminarias", "luminarias",
    "alumbrado", "lighting", "electricidad",
]

_KEYWORDS_ENCHUFES = [
    "sistemas electricos", "sistemas eléctricos", "fa-sistemas",
    "enchufes", "tomada", "outlet",
]


def _es_capa_iluminacion(nombre_capa: str) -> bool:
    """Determina si una capa está relacionada con iluminación/electricidad."""
    nombre_lower = nombre_capa.lower()
    return any(kw in nombre_lower for kw in _KEYWORDS_ILUMINACION)


def _es_capa_enchufes(nombre_capa: str) -> bool:
    """Determina si una capa está relacionada con enchufes/sistemas eléctricos."""
    nombre_lower = nombre_capa.lower()
    return any(kw in nombre_lower for kw in _KEYWORDS_ENCHUFES)


# ---------------------------------------------------------------------------
# Procesamiento de iluminación (ítems por letra)
# ---------------------------------------------------------------------------

def _procesar_iluminacion(msp, capas_relevantes: list[str]) -> dict:
    """Analiza capas de iluminación y cuenta ítems por letra."""
    conteo_letras: dict[str, int] = {}
    detalle_bloques: dict[str, dict] = {}

    for entity in msp:
        capa = entity.dxf.layer
        if not _es_capa_iluminacion(capa):
            continue

        tipo = entity.dxftype()

        if tipo == "INSERT":
            nombre_bloque = entity.dxf.name
            letra = None
            for attrib in entity.attribs:
                if attrib.dxf.tag.upper() == "TE":
                    letra = attrib.dxf.text.strip().upper()
                    break

            if letra and len(letra) == 1 and letra.isalpha():
                conteo_letras[letra] = conteo_letras.get(letra, 0) + 1

            if nombre_bloque not in detalle_bloques:
                detalle_bloques[nombre_bloque] = {"cantidad": 0, "letra": letra}
            detalle_bloques[nombre_bloque]["cantidad"] += 1

        elif tipo in ("TEXT", "MTEXT"):
            texto = ""
            if hasattr(entity.dxf, "text"):
                texto = entity.dxf.text.strip().upper()
            if len(texto) == 1 and texto.isalpha():
                conteo_letras[texto] = conteo_letras.get(texto, 0) + 1

    items = sorted(
        [{"letra": letra, "cantidad": cant} for letra, cant in conteo_letras.items()],
        key=lambda x: x["letra"],
    )
    total = sum(item["cantidad"] for item in items)

    return {
        "capas_analizadas": capas_relevantes,
        "items": items,
        "total_items": total,
        "detalle_bloques": {
            k: v for k, v in sorted(detalle_bloques.items(), key=lambda x: -x[1]["cantidad"])
        },
    }


# ---------------------------------------------------------------------------
# Procesamiento de enchufes (ítems por nombre de bloque)
# ---------------------------------------------------------------------------

def _procesar_enchufes(msp, capas_relevantes: list[str]) -> dict:
    """Analiza capas de enchufes y cuenta ítems por tipo de bloque."""
    conteo_bloques: dict[str, int] = {}

    # Bloques que son enchufes reales (nombres conocidos)
    # Se irán agregando a medida que se entrene con más planos
    _BLOQUES_ENCHUFES_CONOCIDOS = {
        "tomada 2p+t baixa": "Enchufe Bajo (2P+T)",
        "tomada 2p+t media": "Enchufe Media Altura (2P+T)",
        "tomada 2p+t acima do forro": "Enchufe Sobre Cielo (2P+T)",
        "tomada telefone": "Toma Teléfono",
        "ponto de rede": "Punto de Red/Datos",
        "cmr": "CMR",
        "som": "Sonido/Parlante",
        "elec c": "Enchufe Tipo C",
        "elec g": "Enchufe Tipo G",
        "elec e": "Enchufe Tipo E",
    }

    for entity in msp:
        capa = entity.dxf.layer

        # Buscar en capas de enchufes Y en capa "0" (que tiene enchufes sueltos)
        es_capa_enc = _es_capa_enchufes(capa)
        es_capa_cero = (capa == "0")

        if not es_capa_enc and not es_capa_cero:
            continue

        tipo = entity.dxftype()

        if tipo == "INSERT":
            nombre_bloque = entity.dxf.name
            nombre_lower = nombre_bloque.lower()

            # Si está en capa de enchufes, contar todos los bloques conocidos
            # Si está en capa 0, solo contar si es un bloque de enchufe conocido
            if es_capa_enc:
                if nombre_lower in _BLOQUES_ENCHUFES_CONOCIDOS:
                    display_name = _BLOQUES_ENCHUFES_CONOCIDOS[nombre_lower]
                    conteo_bloques[display_name] = conteo_bloques.get(display_name, 0) + 1
            elif es_capa_cero:
                if nombre_lower in _BLOQUES_ENCHUFES_CONOCIDOS:
                    display_name = _BLOQUES_ENCHUFES_CONOCIDOS[nombre_lower]
                    conteo_bloques[display_name] = conteo_bloques.get(display_name, 0) + 1

    items = sorted(
        [{"nombre": nombre, "cantidad": cant} for nombre, cant in conteo_bloques.items()],
        key=lambda x: -x["cantidad"],
    )
    total = sum(item["cantidad"] for item in items)

    return {
        "capas_analizadas": capas_relevantes,
        "items": items,
        "total_items": total,
    }


# ---------------------------------------------------------------------------
# Función principal
# ---------------------------------------------------------------------------

def process_dxf(filepath: str) -> dict:
    """
    Lee un archivo DXF y analiza automáticamente las capas de:
    - Iluminación (ítems por letra: A, B, C...)
    - Enchufes (ítems por tipo de bloque: Enchufe Bajo, Punto de Red...)

    Returns:
        dict con secciones separadas para iluminación y enchufes.
    """
    filepath = Path(filepath)
    doc = ezdxf.readfile(str(filepath))
    msp = doc.modelspace()

    # Identificar capas relevantes
    capas_iluminacion = sorted(set(
        layer.dxf.name for layer in doc.layers
        if _es_capa_iluminacion(layer.dxf.name)
    ))

    capas_enchufes = sorted(set(
        layer.dxf.name for layer in doc.layers
        if _es_capa_enchufes(layer.dxf.name)
    ))

    # Procesar cada sección
    resultado_iluminacion = _procesar_iluminacion(msp, capas_iluminacion)
    resultado_enchufes = _procesar_enchufes(msp, capas_enchufes)

    return {
        "archivo": filepath.name,
        "iluminacion": resultado_iluminacion,
        "enchufes": resultado_enchufes,
    }


def listar_capas(filepath: str) -> list[str]:
    """Utilidad de debug: lista todas las capas de un archivo DXF."""
    doc = ezdxf.readfile(str(filepath))
    return sorted(layer.dxf.name for layer in doc.layers)
