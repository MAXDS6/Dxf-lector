"""
scraper.py
Motor de Precios — Scraping de Sodimac.cl, Easy.cl y Construmart.cl
con Playwright headless, fuzzy matching (RapidFuzz) y caché SQLite.
"""

import asyncio
import logging
import random
import re
from dataclasses import dataclass, field, asdict
from typing import Optional

from playwright.async_api import async_playwright, Browser, Page, TimeoutError as PwTimeout
from rapidfuzz import fuzz, process as rfprocess

from pricing import cache

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logger = logging.getLogger("pricing")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(_h)


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
SIMILARITY_THRESHOLD = 80          # Porcentaje mínimo de similitud RapidFuzz
MAX_RETRIES = 3                    # Reintentos por sitio
BASE_DELAY = 1.5                   # Delay base entre requests (segundos)
PAGE_TIMEOUT = 30_000              # Timeout de navegación (ms)
DEFAULT_REGION = "Santiago"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
]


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
    confianza: str = "alta"   # alta (≥80%), media (≥60%), baja (<60%)
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Scrapers individuales por sitio
# ---------------------------------------------------------------------------

async def _random_delay(base: float = BASE_DELAY):
    """Delay aleatorio para simular comportamiento humano."""
    await asyncio.sleep(base + random.uniform(0.3, 1.5))


async def _scrape_sodimac(page: Page, query: str) -> list[ProductResult]:
    """Scraper para Sodimac.cl — busca productos y extrae nombre, precio y link."""
    results: list[ProductResult] = []
    search_url = f"https://www.sodimac.cl/sodimac-cl/search/?Ntt={query.replace(' ', '+')}"

    try:
        await page.goto(search_url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
        await _random_delay(1.0)

        # Esperar a que aparezcan resultados de búsqueda
        # Intentamos multiples selectores ya que Sodimac cambia su DOM frecuentemente
        product_selectors = [
            "[data-testid='product-card']",
            ".product-wrapper",
            ".jsx-product-card",
            "article[class*='product']",
            "div[class*='ProductCard']",
            "div[class*='product-card']",
            ".search-results-item",
        ]

        product_container = None
        for sel in product_selectors:
            try:
                await page.wait_for_selector(sel, timeout=8000)
                product_container = sel
                break
            except PwTimeout:
                continue

        if not product_container:
            # Fallback: intentar extraer de la API XHR interceptada
            logger.warning("Sodimac: No se encontraron tarjetas de producto con selectores conocidos. Intentando XHR fallback.")
            return await _scrape_sodimac_xhr(page, query)

        cards = await page.query_selector_all(product_container)
        for card in cards[:10]:  # Limitar a 10 resultados
            try:
                # Intentar múltiples selectores para nombre
                nombre = ""
                for name_sel in ["a[class*='product-title']", "h2", "h3", "[class*='title']", "[class*='name']", "a"]:
                    el = await card.query_selector(name_sel)
                    if el:
                        nombre = (await el.inner_text()).strip()
                        if len(nombre) > 5:
                            break

                # Intentar múltiples selectores para precio
                precio_text = ""
                for price_sel in [
                    "[class*='price-0']", "[class*='price']",
                    "[data-testid*='price']", "[class*='Price']",
                    "span[class*='price']", "div[class*='price']",
                ]:
                    el = await card.query_selector(price_sel)
                    if el:
                        precio_text = (await el.inner_text()).strip()
                        if precio_text and any(c.isdigit() for c in precio_text):
                            break

                # Extraer link
                link = ""
                link_el = await card.query_selector("a[href*='/product/']")
                if not link_el:
                    link_el = await card.query_selector("a[href]")
                if link_el:
                    href = await link_el.get_attribute("href")
                    if href:
                        link = href if href.startswith("http") else f"https://www.sodimac.cl{href}"

                # Parsear precio
                precio = _parse_price(precio_text)

                if nombre and precio > 0:
                    results.append(ProductResult(
                        nombre=nombre,
                        precio=precio,
                        link=link,
                        fuente="sodimac.cl",
                    ))
            except Exception as e:
                logger.debug(f"Sodimac: Error procesando tarjeta: {e}")
                continue

    except PwTimeout:
        logger.warning(f"Sodimac: Timeout navegando a búsqueda de '{query}'")
    except Exception as e:
        logger.error(f"Sodimac: Error general scraping '{query}': {e}")

    return results


async def _scrape_sodimac_xhr(page: Page, query: str) -> list[ProductResult]:
    """Fallback: interceptar la API interna de Sodimac para extraer datos."""
    results: list[ProductResult] = []
    try:
        # Sodimac usa una API REST interna para cargar productos
        api_url = f"https://www.sodimac.cl/s/search/v1/sod/cl/search?q={query.replace(' ', '+')}&page=1&sort=recommended"

        response = await page.evaluate("""async (url) => {
            try {
                const r = await fetch(url, {
                    headers: { 'Accept': 'application/json' }
                });
                return await r.text();
            } catch(e) {
                return null;
            }
        }""", api_url)

        if response:
            import json
            data = json.loads(response)
            products = data.get("results", data.get("products", []))
            for p in products[:10]:
                nombre = p.get("title", p.get("name", p.get("productName", "")))
                precio = p.get("price", p.get("prices", {}).get("formattedPrice", 0))
                if isinstance(precio, str):
                    precio = _parse_price(precio)
                url = p.get("url", p.get("link", ""))
                if url and not url.startswith("http"):
                    url = f"https://www.sodimac.cl{url}"

                if nombre and precio > 0:
                    results.append(ProductResult(
                        nombre=nombre, precio=precio, link=url, fuente="sodimac.cl"
                    ))

    except Exception as e:
        logger.debug(f"Sodimac XHR fallback error: {e}")

    return results


async def _scrape_easy(page: Page, query: str) -> list[ProductResult]:
    """Scraper para Easy.cl — busca productos y extrae nombre, precio y link."""
    results: list[ProductResult] = []
    search_url = f"https://www.easy.cl/search?q={query.replace(' ', '+')}"

    try:
        await page.goto(search_url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
        await _random_delay(1.0)

        product_selectors = [
            "[data-testid='product-card']",
            "article[class*='product']",
            "div[class*='ProductCard']",
            "div[class*='product-card']",
            ".product-item",
            ".vtex-search-result-3-x-galleryItem",
        ]

        product_container = None
        for sel in product_selectors:
            try:
                await page.wait_for_selector(sel, timeout=8000)
                product_container = sel
                break
            except PwTimeout:
                continue

        if not product_container:
            logger.warning(f"Easy: No se encontraron tarjetas de producto para '{query}'")
            return results

        cards = await page.query_selector_all(product_container)
        for card in cards[:10]:
            try:
                nombre = ""
                for name_sel in ["[class*='productName']", "[class*='product-name']", "h2", "h3", "[class*='title']", "a"]:
                    el = await card.query_selector(name_sel)
                    if el:
                        nombre = (await el.inner_text()).strip()
                        if len(nombre) > 5:
                            break

                precio_text = ""
                for price_sel in [
                    "[class*='sellingPrice']", "[class*='price']",
                    "[class*='Price']", "span[class*='price']",
                ]:
                    el = await card.query_selector(price_sel)
                    if el:
                        precio_text = (await el.inner_text()).strip()
                        if precio_text and any(c.isdigit() for c in precio_text):
                            break

                link = ""
                link_el = await card.query_selector("a[href*='/product/']")
                if not link_el:
                    link_el = await card.query_selector("a[href]")
                if link_el:
                    href = await link_el.get_attribute("href")
                    if href:
                        link = href if href.startswith("http") else f"https://www.easy.cl{href}"

                precio = _parse_price(precio_text)

                if nombre and precio > 0:
                    results.append(ProductResult(
                        nombre=nombre, precio=precio, link=link, fuente="easy.cl"
                    ))
            except Exception as e:
                logger.debug(f"Easy: Error procesando tarjeta: {e}")
                continue

    except PwTimeout:
        logger.warning(f"Easy: Timeout navegando a búsqueda de '{query}'")
    except Exception as e:
        logger.error(f"Easy: Error general scraping '{query}': {e}")

    return results


async def _scrape_construmart(page: Page, query: str) -> list[ProductResult]:
    """Scraper para Construmart.cl — busca productos y extrae nombre, precio y link."""
    results: list[ProductResult] = []
    search_url = f"https://www.construmart.cl/search?q={query.replace(' ', '+')}"

    try:
        await page.goto(search_url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
        await _random_delay(1.0)

        product_selectors = [
            "[data-testid='product-card']",
            "article[class*='product']",
            "div[class*='ProductCard']",
            "div[class*='product-card']",
            ".product-item",
            ".vtex-search-result-3-x-galleryItem",
            "div[class*='gallery'] article",
        ]

        product_container = None
        for sel in product_selectors:
            try:
                await page.wait_for_selector(sel, timeout=8000)
                product_container = sel
                break
            except PwTimeout:
                continue

        if not product_container:
            logger.warning(f"Construmart: No se encontraron tarjetas de producto para '{query}'")
            return results

        cards = await page.query_selector_all(product_container)
        for card in cards[:10]:
            try:
                nombre = ""
                for name_sel in ["[class*='productName']", "[class*='product-name']", "h2", "h3", "[class*='title']", "a"]:
                    el = await card.query_selector(name_sel)
                    if el:
                        nombre = (await el.inner_text()).strip()
                        if len(nombre) > 5:
                            break

                precio_text = ""
                for price_sel in [
                    "[class*='sellingPrice']", "[class*='price']",
                    "[class*='Price']", "span[class*='price']",
                ]:
                    el = await card.query_selector(price_sel)
                    if el:
                        precio_text = (await el.inner_text()).strip()
                        if precio_text and any(c.isdigit() for c in precio_text):
                            break

                link = ""
                link_el = await card.query_selector("a[href*='/product/']")
                if not link_el:
                    link_el = await card.query_selector("a[href]")
                if link_el:
                    href = await link_el.get_attribute("href")
                    if href:
                        link = href if href.startswith("http") else f"https://www.construmart.cl{href}"

                precio = _parse_price(precio_text)

                if nombre and precio > 0:
                    results.append(ProductResult(
                        nombre=nombre, precio=precio, link=link, fuente="construmart.cl"
                    ))
            except Exception as e:
                logger.debug(f"Construmart: Error procesando tarjeta: {e}")
                continue

    except PwTimeout:
        logger.warning(f"Construmart: Timeout navegando a búsqueda de '{query}'")
    except Exception as e:
        logger.error(f"Construmart: Error general scraping '{query}': {e}")

    return results


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def _parse_price(text: str) -> float:
    """Extrae un precio numérico de un string como '$4.990' → 4990.0"""
    if not text:
        return 0.0
    # Eliminar todo excepto dígitos y separadores
    cleaned = re.sub(r"[^\d.,]", "", text)
    # En Chile: punto es separador de miles, coma es decimal
    # Pero muchos sitios usan solo punto como separador de miles sin decimal
    if "," in cleaned and "." in cleaned:
        # Formato: 1.234,56
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        # Podría ser 1,234 (miles) o 1,5 (decimal)
        parts = cleaned.split(",")
        if len(parts[-1]) == 3:
            # Es separador de miles: 1,234
            cleaned = cleaned.replace(",", "")
        else:
            # Es decimal: 1,5
            cleaned = cleaned.replace(",", ".")
    else:
        # Solo puntos: 1.234 (miles en Chile)
        # Si tiene más de un punto, son separadores de miles
        if cleaned.count(".") > 1:
            cleaned = cleaned.replace(".", "")
        elif "." in cleaned:
            parts = cleaned.split(".")
            if len(parts[-1]) == 3:
                cleaned = cleaned.replace(".", "")
            # else: es decimal normal

    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _normalize_for_matching(text: str) -> str:
    """Normaliza texto para mejorar el fuzzy matching."""
    text = text.upper().strip()
    # Eliminar palabras genéricas que no aportan al matching
    noise_words = [
        "PACK", "UNIDAD", "UN", "UND", "SKU", "COD", "CODIGO",
        "CONSTRUCCION", "PROFESIONAL", "HOGAR",
    ]
    for w in noise_words:
        text = re.sub(rf"\b{w}\b", "", text)
    # Normalizar espacios
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _fuzzy_match(
    query: str,
    results: list[ProductResult],
    threshold: int = SIMILARITY_THRESHOLD,
) -> Optional[tuple[ProductResult, float]]:
    """
    Busca el mejor match en los resultados usando RapidFuzz.
    Retorna (mejor_producto, score) o None si ninguno supera el umbral.
    """
    if not results:
        return None

    query_norm = _normalize_for_matching(query)
    choices = [_normalize_for_matching(r.nombre) for r in results]

    # Usar token_sort_ratio que es más robusto para nombres de productos
    # donde el orden de las palabras puede variar
    best = rfprocess.extractOne(
        query_norm,
        choices,
        scorer=fuzz.token_sort_ratio,
        score_cutoff=0,  # No cortar, evaluamos nosotros
    )

    if best is None:
        return None

    matched_text, score, idx = best

    if score >= threshold:
        confianza = "alta"
    elif score >= 60:
        confianza = "media"
    else:
        confianza = "baja"

    return results[idx], score


# ---------------------------------------------------------------------------
# Clase principal: PriceEngine
# ---------------------------------------------------------------------------

class PriceEngine:
    """
    Motor de precios que busca en múltiples sitios de construcción chilenos.
    Usa Playwright headless, RapidFuzz para matching y SQLite para caché.
    """

    SCRAPERS = {
        "sodimac.cl": _scrape_sodimac,
        "easy.cl": _scrape_easy,
        "construmart.cl": _scrape_construmart,
    }

    def __init__(self):
        self._browser: Optional[Browser] = None
        self._playwright = None

    async def _ensure_browser(self):
        """Inicializa el navegador Playwright si no está activo."""
        if self._browser is None or not self._browser.is_connected():
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ],
            )
            logger.info("Browser Playwright iniciado (headless)")

    async def close(self):
        """Cierra el navegador."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    async def _new_page(self) -> Page:
        """Crea una nueva pestaña con User-Agent aleatorio."""
        await self._ensure_browser()
        context = await self._browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            viewport={"width": 1366, "height": 768},
            locale="es-CL",
        )
        page = await context.new_page()
        # Bloquear recursos pesados para acelerar
        await page.route("**/*.{png,jpg,jpeg,gif,svg,webp,woff,woff2,ttf,eot}", lambda route: route.abort())
        await page.route("**/analytics*", lambda route: route.abort())
        await page.route("**/tracking*", lambda route: route.abort())
        await page.route("**/gtm*", lambda route: route.abort())
        return page

    async def get_best_price(
        self,
        item_name: str,
        region: str = DEFAULT_REGION,
        sources: list[str] | None = None,
    ) -> PriceMatch:
        """
        Busca el mejor precio para un ítem en todos los sitios configurados.

        Args:
            item_name: Nombre del material (ej: "Pino 2x4")
            region: Región/comuna (default: Santiago)
            sources: Lista de fuentes a consultar (None = todas)

        Returns:
            PriceMatch con el mejor resultado encontrado.
        """
        active_sources = sources or list(self.SCRAPERS.keys())

        # 1. Revisar caché
        cached = await cache.get_cached(item_name, region)
        if cached:
            best = cached[0]  # Ya ordenado por precio ASC
            logger.info(f"Cache hit para '{item_name}' → ${best['precio']:,.0f} ({best['fuente']})")
            return PriceMatch(
                nombre_original=item_name,
                nombre_encontrado=best["nombre_encontrado"],
                precio=best["precio"],
                link=best["link"],
                similitud=best["similitud"],
                fuente=best["fuente"],
                desde_cache=True,
                region=region,
                confianza="alta" if best["similitud"] >= SIMILARITY_THRESHOLD else "media",
            )

        # 2. Scraping en paralelo de todos los sitios
        all_results: list[ProductResult] = []
        errors: list[str] = []

        async def _scrape_with_retries(source_name: str):
            scraper_fn = self.SCRAPERS[source_name]
            for attempt in range(1, MAX_RETRIES + 1):
                page = None
                try:
                    page = await self._new_page()
                    results = await scraper_fn(page, item_name)
                    if results:
                        all_results.extend(results)
                        logger.info(f"{source_name}: {len(results)} resultados para '{item_name}'")
                        return
                    else:
                        logger.info(f"{source_name}: 0 resultados para '{item_name}' (intento {attempt})")
                except Exception as e:
                    logger.warning(f"{source_name}: Error intento {attempt}/{MAX_RETRIES}: {e}")
                    if attempt < MAX_RETRIES:
                        await asyncio.sleep(BASE_DELAY * attempt)
                finally:
                    if page:
                        try:
                            await page.context.close()
                        except Exception:
                            pass

            errors.append(f"{source_name}: Sin resultados tras {MAX_RETRIES} intentos")

        # Ejecutar scrapers en paralelo
        tasks = [_scrape_with_retries(s) for s in active_sources if s in self.SCRAPERS]
        await asyncio.gather(*tasks)

        # 3. Fuzzy matching
        if not all_results:
            error_msg = "; ".join(errors) if errors else "No se encontraron resultados en ningún sitio"
            logger.warning(f"Sin resultados totales para '{item_name}': {error_msg}")
            return PriceMatch(
                nombre_original=item_name,
                region=region,
                confianza="baja",
                error=error_msg,
            )

        match = _fuzzy_match(item_name, all_results)

        if match is None:
            # No hubo match suficiente — devolver el más barato como referencia
            cheapest = min(all_results, key=lambda r: r.precio)
            return PriceMatch(
                nombre_original=item_name,
                nombre_encontrado=cheapest.nombre,
                precio=cheapest.precio,
                link=cheapest.link,
                similitud=0.0,
                fuente=cheapest.fuente,
                region=region,
                confianza="baja",
                error=f"Ningún resultado superó el umbral de similitud ({SIMILARITY_THRESHOLD}%)",
            )

        best_product, score = match
        confianza = "alta" if score >= SIMILARITY_THRESHOLD else ("media" if score >= 60 else "baja")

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
            f"Mejor precio para '{item_name}': ${best_product.precio:,.0f} "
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

    async def get_prices_batch(
        self,
        items: list[str],
        region: str = DEFAULT_REGION,
    ) -> list[PriceMatch]:
        """Busca precios para múltiples ítems."""
        results = []
        for item_name in items:
            result = await self.get_best_price(item_name, region)
            results.append(result)
            await _random_delay(0.5)
        return results

    async def export_quotation(
        self,
        dxf_items: list[dict],
        region: str = DEFAULT_REGION,
    ) -> dict:
        """
        Combina ítems extraídos del DXF con precios encontrados.

        Args:
            dxf_items: Lista de dicts con claves 'nombre' y 'cantidad'
            region: Región para precios

        Returns:
            Cotización completa con totales.
        """
        quotation_items = []
        total = 0.0
        items_sin_precio = []

        for dxf_item in dxf_items:
            nombre = dxf_item.get("nombre", "")
            cantidad = dxf_item.get("cantidad", 1)

            match = await self.get_best_price(nombre, region)

            if match.precio > 0 and match.confianza != "baja":
                precio_total = match.precio * cantidad
                total += precio_total
                quotation_items.append({
                    "nombre_dxf": nombre,
                    "cantidad": cantidad,
                    "nombre_encontrado": match.nombre_encontrado,
                    "precio_unitario": match.precio,
                    "precio_total": precio_total,
                    "link": match.link,
                    "similitud": match.similitud,
                    "fuente": match.fuente,
                    "confianza": match.confianza,
                    "desde_cache": match.desde_cache,
                })
            else:
                items_sin_precio.append({
                    "nombre_dxf": nombre,
                    "cantidad": cantidad,
                    "error": match.error or "Precio no encontrado",
                })

            await _random_delay(0.5)

        return {
            "region": region,
            "items": quotation_items,
            "total_cotizacion": round(total),
            "items_con_precio": len(quotation_items),
            "items_sin_precio": items_sin_precio,
            "total_items_sin_precio": len(items_sin_precio),
        }


# ---------------------------------------------------------------------------
# CLI para testing
# ---------------------------------------------------------------------------
async def _test_main():
    """Ejecutar un test rápido desde la línea de comandos."""
    engine = PriceEngine()
    try:
        print("=" * 60)
        print("🔍 Test del Motor de Precios")
        print("=" * 60)

        test_items = [
            "Pino 2x4",
            "Cemento Polpaico",
            "Fierro estriado 8mm",
        ]

        for item in test_items:
            print(f"\n🔎 Buscando: '{item}' en Santiago...")
            result = await engine.get_best_price(item, "Santiago")
            if result.error:
                print(f"   ⚠️  Error: {result.error}")
            else:
                print(f"   ✅ Encontrado: {result.nombre_encontrado}")
                print(f"   💰 Precio: ${result.precio:,.0f}")
                print(f"   📊 Similitud: {result.similitud}%")
                print(f"   🌐 Fuente: {result.fuente}")
                print(f"   🔗 Link: {result.link}")
                print(f"   📦 Cache: {'Sí' if result.desde_cache else 'No'}")

        # Stats de caché
        stats = await cache.get_stats()
        print(f"\n📊 Caché: {stats}")

    finally:
        await engine.close()


if __name__ == "__main__":
    asyncio.run(_test_main())
