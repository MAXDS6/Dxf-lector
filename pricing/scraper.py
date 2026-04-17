"""
scraper.py
Motor de Precios — Scraping de Sodimac.cl (Homecenter) y Easy.cl
con Playwright (sync en thread), fuzzy matching (RapidFuzz) y caché SQLite.

Usa sync_api de Playwright en un hilo aparte para evitar problemas con
el ProactorEventLoop de Windows dentro de uvicorn/FastAPI.
"""

import asyncio
import logging
import random
import re
import time
import urllib.request
import urllib.parse
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, asdict
from typing import Optional

from playwright.sync_api import sync_playwright, Browser, Page
from playwright.sync_api import TimeoutError as PwTimeout
from rapidfuzz import fuzz, process as rfprocess

from pricing import cache

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logger = logging.getLogger("pricing")
logger.setLevel(logging.DEBUG)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(_h)


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
SIMILARITY_THRESHOLD = 85          # Porcentaje mínimo de similitud RapidFuzz
MAX_RETRIES = 2                    # Reintentos por sitio
BASE_DELAY = 1.5                   # Delay base entre requests (segundos)
PAGE_TIMEOUT = 35_000              # Timeout de navegación (ms)
DEFAULT_REGION = "Santiago"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]

# Thread pool for running sync Playwright off the async event loop
_executor = ThreadPoolExecutor(max_workers=2)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class ProductResult:
    nombre: str = ""
    precio: float = 0.0
    link: str = ""
    fuente: str = ""


@dataclass
class PriceMatch:
    nombre_original: str = ""
    nombre_encontrado: str = ""
    precio: float = 0.0
    link: str = ""
    similitud: float = 0.0
    fuente: str = ""
    desde_cache: bool = False
    region: str = DEFAULT_REGION
    confianza: str = "alta"   # alta (≥threshold), media (≥40%), baja (<40%)
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Utilidades de búsqueda
# ---------------------------------------------------------------------------

def _simplify_query(raw_name: str) -> str:
    """
    Simplifica un nombre largo de item para hacer una búsqueda más efectiva.
    Ej: 'Fuente de poder 12V 120W exterior. IP67 Voltaje de entrada: 220V,'
    ->  'Fuente de poder 12V 120W exterior'
    """
    # Limpiar caracteres especiales al final
    text = raw_name.strip().rstrip(".,;:")

    # Cortar en el primer punto, coma, o paréntesis que indique detalle extra
    for sep in [". ", ", ", " - ", " / ", "(", ";"]:
        idx = text.find(sep)
        if idx > 10:  # Solo si queda algo significativo
            text = text[:idx].strip()
            break

    # Limitar a ~6 palabras significativas para la búsqueda
    words = text.split()
    if len(words) > 6:
        text = " ".join(words[:6])

    return text.strip()


def _random_sleep(base: float = BASE_DELAY):
    """Delay aleatorio para simular comportamiento humano (sync)."""
    time.sleep(base + random.uniform(0.3, 1.2))


# ---------------------------------------------------------------------------
# Scrapers individuales por sitio (SYNC — corren en un thread)
# ---------------------------------------------------------------------------

def _scrape_sodimac_sync(page: Page, query: str) -> list[ProductResult]:
    """
    Scraper para Sodimac.cl (Homecenter).
    Se ha migrado a una especie de 'API' interna, extrayendo el __NEXT_DATA__ 
    de la página hidratada. Es mucho más rápido y resistente a cambios 
    visuales que usar selectores del DOM.
    """
    results: list[ProductResult] = []
    search_query = _simplify_query(query)
    
    # Construcción de la URL segura
    safe_query = urllib.parse.quote(search_query)
    search_url = f"https://www.sodimac.cl/sodimac-cl/search/?Ntt={safe_query}"

    try:
        logger.info(
            f"Sodimac (API): Buscando '{search_query}' "
            f"(original: '{query[:60]}')"
        )
        # Hacemos el request directamente sin usar Playwright
        req = urllib.request.Request(
            search_url,
            headers={"User-Agent": random.choice(USER_AGENTS)}
        )
        html = urllib.request.urlopen(req, timeout=15).read().decode('utf-8')

        # Buscar el JSON con los datos de hidratación
        tags = re.findall(r'<script id="__NEXT_DATA__".*?>(.*?)</script>', html, re.DOTALL)
        if not tags:
            logger.warning(f"Sodimac (API): No se encontró __NEXT_DATA__ para '{search_query}'")
            return results

        data = json.loads(tags[0])
        searchProps = data.get('props', {}).get('pageProps', {}).get('searchProps', {})
        res_list = searchProps.get('searchData', {}).get('results', [])

        for item in res_list:
            nombre = item.get("displayName", "")
            url_part = item.get("url")
            if not url_part:
                prod_id = item.get("productId", "")
                url_part = f"/sodimac-cl/product/{prod_id}" if prod_id else ""
                
            link = url_part if url_part.startswith("http") else f"https://www.sodimac.cl{url_part}"
            
            prices = item.get("prices", [])
            precio = 0.0
            
            # Buscamos el precio 'normalPrice', 'internetPrice'
            for p in prices:
                t = p.get("type")
                if t in ("normalPrice", "internetPrice", "eventPrice"):
                    try:
                        p_val = str(p.get("price", "0")).replace(".", "").replace(",", "")
                        precio = float(p_val)
                        if t == "internetPrice" or t == "eventPrice":
                            break  # Priorizar el precio web
                    except ValueError:
                        pass
            
            # Fallback
            if not precio and prices:
                try:
                    p_val = str(prices[0].get("price", "0")).replace(".", "").replace(",", "")
                    precio = float(p_val)
                except ValueError:
                    pass

            if nombre and precio > 0:
                results.append(ProductResult(
                    nombre=nombre.strip(),
                    precio=precio,
                    link=link,
                    fuente="sodimac.cl"
                ))

            if len(results) >= 15:
                break

        logger.info(
            f"Sodimac (API): {len(results)} productos extraidos para '{search_query}'"
        )

    except Exception as e:
        logger.error(f"Sodimac (API): Error scraping '{search_query}': {e}")

    return results


def _scrape_easy_sync(page: Page, query: str) -> list[ProductResult]:
    """
    Scraper para Easy.cl.
    Easy usa styled-components (clases dinámicas) así que extraemos
    productos via JavaScript buscando links que terminan en /p.
    """
    results: list[ProductResult] = []
    search_query = _simplify_query(query)
    search_url = (
        f"https://www.easy.cl/search/{search_query.replace(' ', '%20')}"
    )

    try:
        logger.info(
            f"Easy: Buscando '{search_query}' (original: '{query[:60]}')"
        )
        page.goto(search_url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
        _random_sleep(3.0)  # Easy tarda un poco más

        # Esperar a que algún link de producto aparezca
        try:
            page.wait_for_selector("a[href$='/p']", timeout=12_000)
        except PwTimeout:
            logger.warning(
                "Easy: No se encontraron links de producto (href ending /p)"
            )
            return results

        # Extraer productos con JavaScript
        raw = page.evaluate(r"""() => {
            const products = [];
            const allLinks = document.querySelectorAll("a[href$='/p']");

            for (const link of allLinks) {
                const href = link.getAttribute('href') || '';
                
                if (href.length < 10 || href.includes('login') || href.includes('cart'))
                    continue;

                const spans = link.querySelectorAll('span');
                let nombre = '';
                for (const sp of spans) {
                    const text = sp.textContent.trim();
                    if (text.length > nombre.length && text.length > 5) {
                        nombre = text;
                    }
                }
                if (!nombre || nombre.length < 5) {
                    nombre = link.textContent.trim();
                }

                let precio = '';
                const linkText = link.innerText || '';
                const priceMatch = linkText.match(/\$\s*([\d.,]+)/);
                if (priceMatch) {
                    precio = priceMatch[0];
                }

                if (nombre && nombre.length > 5 && precio) {
                    products.push({
                        nombre: nombre,
                        precio: precio,
                        href: href
                    });
                }

                if (products.length >= 10) break;
            }
            return products;
        }""")

        for item in raw:
            precio = _parse_price(item.get("precio", ""))
            href = item.get("href", "")
            link = (
                href
                if href.startswith("http")
                else f"https://www.easy.cl{href}"
            )

            if item["nombre"] and precio > 0:
                results.append(ProductResult(
                    nombre=item["nombre"],
                    precio=precio,
                    link=link,
                    fuente="easy.cl",
                ))

        logger.info(
            f"Easy: {len(results)} productos extraidos para '{search_query}'"
        )

    except PwTimeout:
        logger.warning(f"Easy: Timeout navegando a '{search_query}'")
    except Exception as e:
        logger.error(f"Easy: Error scraping '{search_query}': {e}")

    return results


# ---------------------------------------------------------------------------
# Utilidades de parsing y matching
# ---------------------------------------------------------------------------

def _parse_price(text: str) -> float:
    """Extrae un precio numérico de un string como '$4.990' -> 4990.0"""
    if not text:
        return 0.0
    cleaned = re.sub(r"[^\d.,]", "", text)
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 3:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    else:
        if cleaned.count(".") > 1:
            cleaned = cleaned.replace(".", "")
        elif "." in cleaned:
            parts = cleaned.split(".")
            if len(parts[-1]) == 3:
                cleaned = cleaned.replace(".", "")

    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _normalize_for_matching(text: str) -> str:
    """Normaliza texto para mejorar el fuzzy matching."""
    text = text.upper().strip()
    # Cortar en el primer separador de detalle extra
    for sep in [". ", ", ", " - ", " / ", "(", ";"]:
        idx = text.find(sep)
        if idx > 10:
            text = text[:idx].strip()
            break
    noise_words = [
        "PACK", "UNIDAD", "UN", "UND", "SKU", "COD", "CODIGO",
        "CONSTRUCCION", "PROFESIONAL", "HOGAR", "C/U",
        "MARCA", "MODELO", "REF", "TIPO",
    ]
    for w in noise_words:
        text = re.sub(rf"\b{w}\b", "", text)
    # Quitar caracteres especiales que no aportan al matching
    text = re.sub(r"[^\w\s/]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# Palabras genéricas que no son discriminatorias para el matching
_STOPWORDS = {
    "DE", "LA", "EL", "LOS", "LAS", "EN", "CON", "PARA", "POR",
    "DEL", "AL", "UN", "UNA", "SU", "MAS", "Y", "O", "A", "E",
    "QUE", "SE", "NO", "ES",
}


def _extract_keywords(text: str) -> set[str]:
    """
    Extrae palabras clave significativas de un texto normalizado.
    Solo palabras de 3+ chars que no sean stopwords.
    """
    words = text.upper().split()
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS}


def _keyword_overlap_ratio(query_keywords: set[str], candidate_text: str) -> float:
    """
    Calcula qué fracción de las keywords de la query aparecen en el
    texto del candidato (búsqueda por substring para capturar variantes).
    Retorna un valor entre 0.0 y 1.0.
    """
    if not query_keywords:
        return 1.0

    candidate_upper = candidate_text.upper()
    hits = sum(1 for kw in query_keywords if kw in candidate_upper)
    return hits / len(query_keywords)


def _fuzzy_match(
    query: str,
    results: list[ProductResult],
    threshold: int = SIMILARITY_THRESHOLD,
) -> Optional[tuple[ProductResult, float]]:
    """
    Busca el mejor match en los resultados usando RapidFuzz + validación
    de keywords. Combina fuzzy score con overlap de palabras clave para
    evitar matches falsos como "Fuente de agua" para "Fuente de poder".
    Retorna (mejor_producto, score) o None si ninguno supera el umbral.
    """
    if not results:
        return None

    query_norm = _normalize_for_matching(query)
    query_keywords = _extract_keywords(query_norm)
    choices = [_normalize_for_matching(r.nombre) for r in results]

    best_score = 0.0
    best_idx = 0

    for i, choice in enumerate(choices):
        # Utilizar la logica de WRatio
        base_score = fuzz.WRatio(query_norm, choice)

        # Verificar overlap de keywords: penalizar si faltan palabras clave
        kw_overlap = _keyword_overlap_ratio(query_keywords, choice)

        if kw_overlap == 0 and len(query_keywords) > 0:
            penalty = 0.5
        elif kw_overlap < 0.4:
            penalty = 0.85
        else:
            penalty = 1.0

        combined = base_score * penalty

        logger.debug(
            f"    Candidato: '{choice[:50]}' -> "
            f"base={base_score:.0f}%, keywords={kw_overlap:.0%}, "
            f"final={combined:.0f}%"
        )

        if combined > best_score:
            best_score = combined
            best_idx = i

    logger.debug(
        f"  >> Mejor: '{query[:40]}' vs '{results[best_idx].nombre[:40]}' "
        f"-> {best_score:.0f}%"
    )

    return results[best_idx], best_score


# ---------------------------------------------------------------------------
# Scraping síncrono en un thread — lo que llama el PriceEngine
# ---------------------------------------------------------------------------

def _run_scrape_in_thread(
    item_name: str,
    sources: list[str],
) -> list[ProductResult]:
    """
    Ejecuta los scrapers de forma síncrona dentro de un thread.
    Crear y destruir el browser por cada búsqueda para evitar leaks.
    """
    all_results: list[ProductResult] = []

    scrapers = {
        "sodimac.cl": _scrape_sodimac_sync,
        "easy.cl": _scrape_easy_sync,
    }

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )

        for source in sources:
            scraper_fn = scrapers.get(source)
            if not scraper_fn:
                continue

            for attempt in range(1, MAX_RETRIES + 1):
                context = None
                try:
                    context = browser.new_context(
                        user_agent=random.choice(USER_AGENTS),
                        viewport={"width": 1366, "height": 768},
                        locale="es-CL",
                    )
                    page = context.new_page()
                    # Bloquear recursos pesados
                    page.route(
                        "**/*.{png,jpg,jpeg,gif,svg,webp,woff,woff2,ttf,eot}",
                        lambda route: route.abort(),
                    )
                    page.route("**/analytics*", lambda route: route.abort())
                    page.route("**/tracking*", lambda route: route.abort())
                    page.route("**/gtm*", lambda route: route.abort())

                    site_results = scraper_fn(page, item_name)
                    if site_results:
                        all_results.extend(site_results)
                        break
                    else:
                        logger.info(
                            f"{source}: 0 resultados para "
                            f"'{item_name[:40]}' (intento {attempt})"
                        )
                except Exception as e:
                    logger.warning(
                        f"{source}: Error intento {attempt}/{MAX_RETRIES}: {e}"
                    )
                    if attempt < MAX_RETRIES:
                        time.sleep(BASE_DELAY * attempt)
                finally:
                    if context:
                        try:
                            context.close()
                        except Exception:
                            pass

        browser.close()

    return all_results


# ---------------------------------------------------------------------------
# Clase principal: PriceEngine
# ---------------------------------------------------------------------------

class PriceEngine:
    """
    Motor de precios que busca en Sodimac (Homecenter) y Easy.
    Usa Playwright sync (en un thread), RapidFuzz y SQLite cache.
    """

    SOURCES = ["sodimac.cl", "easy.cl"]

    def __init__(self):
        pass

    async def close(self):
        """Cleanup (no-op — browser se crea y destruye por batch)."""
        pass

    async def get_best_price(
        self,
        item_name: str,
        region: str = DEFAULT_REGION,
        sources: list[str] | None = None,
    ) -> PriceMatch:
        """
        Busca el mejor precio para un item en Sodimac y Easy.
        """
        active_sources = sources or self.SOURCES

        # 1. Revisar caché
        cached = await cache.get_cached(item_name, region)
        if cached:
            best = cached[0]
            logger.info(
                f"Cache hit para '{item_name[:40]}' -> "
                f"${best['precio']:,.0f} ({best['fuente']})"
            )
            return PriceMatch(
                nombre_original=item_name,
                nombre_encontrado=best["nombre_encontrado"],
                precio=best["precio"],
                link=best["link"],
                similitud=best["similitud"],
                fuente=best["fuente"],
                desde_cache=True,
                region=region,
                confianza=(
                    "alta"
                    if best["similitud"] >= SIMILARITY_THRESHOLD
                    else "media"
                ),
            )

        # 2. Scraping en thread (sync Playwright)
        loop = asyncio.get_event_loop()
        all_results = await loop.run_in_executor(
            _executor,
            _run_scrape_in_thread,
            item_name,
            active_sources,
        )

        # 3. Fuzzy matching
        if not all_results:
            logger.warning(
                f"Sin resultados para '{item_name[:40]}'"
            )
            return PriceMatch(
                nombre_original=item_name,
                region=region,
                confianza="baja",
                error="No se encontraron resultados en ningun sitio",
            )

        match = _fuzzy_match(item_name, all_results)

        if match is None:
            return PriceMatch(
                nombre_original=item_name,
                region=region,
                confianza="baja",
                error="No se encontraron resultados en ningun sitio",
            )

        best_product, score = match

        if score < SIMILARITY_THRESHOLD:
            logger.info(
                f"  >> Descartado en motor: score {score:.0f}% < umbral {SIMILARITY_THRESHOLD}%"
            )
            return PriceMatch(
                nombre_original=item_name,
                nombre_encontrado=best_product.nombre,
                precio=0.0,
                link=best_product.link,
                similitud=round(score, 1),
                fuente=best_product.fuente,
                desde_cache=False,
                region=region,
                confianza="baja",
                error=f"Similitud baja ({round(score, 1)}% < {SIMILARITY_THRESHOLD}%)",
            )
        confianza = (
            "alta"
            if score >= 80
            else ("media" if score >= SIMILARITY_THRESHOLD else "baja")
        )

        # 4. Guardar en caché
        await cache.set_cached(
            item_name=item_name,
            region=region,
            best_name=best_product.nombre,
            price=best_product.precio,
            link=best_product.link,
            similarity=score,
            source=best_product.fuente,
        )

        logger.info(
            f"Mejor precio para '{item_name[:40]}': "
            f"${best_product.precio:,.0f} "
            f"({best_product.fuente}, similitud={score:.1f}%)"
        )

        return PriceMatch(
            nombre_original=item_name,
            nombre_encontrado=best_product.nombre,
            precio=best_product.precio,
            link=best_product.link,
            similitud=round(score, 1),
            fuente=best_product.fuente,
            desde_cache=False,
            region=region,
            confianza=confianza,
        )

    async def get_serpapi_price(
        self,
        item_name: str,
        api_key: str,
        region: str = DEFAULT_REGION,
    ) -> PriceMatch:
        """
        Busca usando la API de SerpApi (Google Shopping).
        """
        from serpapi import GoogleSearch

        cached = await cache.get_cached(item_name, region)
        if cached:
            best = cached[0]
            if best["similitud"] >= SIMILARITY_THRESHOLD:
                logger.info(f"Cache hit para SerpApi '{item_name[:40]}'")
                return PriceMatch(
                    nombre_original=item_name,
                    nombre_encontrado=best["nombre_encontrado"],
                    precio=best["precio"],
                    link=best["link"],
                    similitud=best["similitud"],
                    fuente=best["fuente"],
                    desde_cache=True,
                    region=region,
                    confianza="alta",
                )

        loop = asyncio.get_event_loop()
        
        def _fetch():
            params = {
                "engine": "google_shopping",
                "q": item_name,
                "google_domain": "google.cl",
                "gl": "cl",
                "hl": "es",
                "api_key": api_key
            }
            try:
                search = GoogleSearch(params)
                return search.get_dict().get("shopping_results", [])
            except Exception as e:
                logger.error(f"Error en SerpApi: {e}")
                return []

        results_dict = await loop.run_in_executor(_executor, _fetch)
        
        all_results = []
        for r in results_dict:
            title = r.get("title", "")
            price = _parse_price(str(r.get("price", "0")))
            if title and price > 0:
                all_results.append(ProductResult(
                    nombre=title,
                    precio=price,
                    link=r.get("product_link", r.get("link", "")),
                    fuente=r.get("source", "SerpApi")
                ))

        if not all_results:
            return PriceMatch(
                nombre_original=item_name,
                error="No se encontraron resultados en SerpApi"
            )

        match = _fuzzy_match(item_name, all_results)
        if match is None:
            return PriceMatch(
                nombre_original=item_name,
                error="Ningun resultado de SerpApi superó el umbral"
            )

        best_product, score = match

        if score < SIMILARITY_THRESHOLD:
            return PriceMatch(
                nombre_original=item_name,
                nombre_encontrado=best_product.nombre,
                link=best_product.link,
                similitud=round(score, 1),
                fuente=best_product.fuente,
                error=f"Similitud baja ({round(score,1)}%)"
            )

        await cache.set_cached(
            item_name=item_name,
            region=region,
            best_name=best_product.nombre,
            price=best_product.precio,
            link=best_product.link,
            similarity=score,
            source=best_product.fuente,
        )

        return PriceMatch(
            nombre_original=item_name,
            nombre_encontrado=best_product.nombre,
            precio=best_product.precio,
            link=best_product.link,
            similitud=round(score, 1),
            fuente=best_product.fuente,
            confianza="alta"
        )


# ---------------------------------------------------------------------------
# CLI para testing
# ---------------------------------------------------------------------------
async def _test_main():
    """Ejecutar un test rapido desde la linea de comandos."""
    engine = PriceEngine()
    try:
        print("=" * 60)
        print("Test del Motor de Precios")
        print("=" * 60)

        test_items = [
            "Downlight LED redondo 3w luz calida",
            "Tuberia EMT 3/4",
            "Fuente de poder 12V 120W exterior",
        ]

        for item in test_items:
            print(f"\nBuscando: '{item}'...")
            result = await engine.get_best_price(item, "Santiago")
            if result.error:
                print(f"  Error: {result.error}")
                if result.nombre_encontrado:
                    print(f"  Referencia: {result.nombre_encontrado}")
                    print(f"  Precio: ${result.precio:,.0f}")
            else:
                print(f"  Encontrado: {result.nombre_encontrado}")
                print(f"  Precio: ${result.precio:,.0f}")
                print(f"  Similitud: {result.similitud}%")
                print(f"  Fuente: {result.fuente}")
                print(f"  Link: {result.link}")

    finally:
        await engine.close()


if __name__ == "__main__":
    asyncio.run(_test_main())
