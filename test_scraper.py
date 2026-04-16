"""
test_scraper.py - Test rapido del scraper reescrito
"""
import asyncio
import sys
import os

os.environ["PYTHONIOENCODING"] = "utf-8"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, ".")

from app import _parse_excel
from pricing.scraper import PriceEngine, _simplify_query


async def main():
    # 1. Verificar parsing del Excel
    print("=" * 60)
    print("1. PARSING DEL EXCEL")
    print("=" * 60)
    items = _parse_excel("uploads/Prueba cotizador.xlsx")
    print(f"Total items encontrados: {len(items)}")
    for it in items:
        simplified = _simplify_query(it["nombre"])
        print(f"  [{it['cantidad']}x] {it['nombre'][:70]}")
        print(f"       → búsqueda: '{simplified}'")
    print()

    # 2. Probar scraping con UN item
    print("=" * 60)
    print("2. TEST DE SCRAPING (1 item)")
    print("=" * 60)

    engine = PriceEngine()
    try:
        test_item = items[2]["nombre"] if len(items) > 2 else "Tuberia EMT 3/4"
        print(f"Buscando: '{test_item}'")
        result = await engine.get_best_price(test_item, "Santiago")

        if result.error:
            print(f"  ⚠  Error: {result.error}")
        if result.nombre_encontrado:
            print(f"  Encontrado: {result.nombre_encontrado}")
        if result.precio > 0:
            print(f"  Precio: ${result.precio:,.0f}")
        print(f"  Similitud: {result.similitud}%")
        print(f"  Fuente: {result.fuente}")
        print(f"  Link: {result.link}")
        print(f"  Confianza: {result.confianza}")

    finally:
        await engine.close()


if __name__ == "__main__":
    asyncio.run(main())
