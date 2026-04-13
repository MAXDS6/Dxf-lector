"""
cache.py
Módulo de caché SQLite con expiración de 24 horas para precios de materiales.
"""

import aiosqlite
import json
import time
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent / "price_cache.db"
CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 horas


async def _get_db() -> aiosqlite.Connection:
    """Abre (o crea) la base de datos y asegura que la tabla exista."""
    db = await aiosqlite.connect(str(DB_PATH))
    await db.execute("""
        CREATE TABLE IF NOT EXISTS price_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_name TEXT NOT NULL,
            region TEXT NOT NULL,
            best_name TEXT,
            price REAL,
            link TEXT,
            similarity REAL,
            source TEXT DEFAULT 'sodimac.cl',
            raw_results TEXT,
            created_at REAL NOT NULL,
            UNIQUE(item_name, region, source)
        )
    """)
    await db.commit()
    return db


async def get_cached(item_name: str, region: str, source: str = None) -> Optional[list[dict]]:
    """
    Busca resultados en caché para un ítem+región.
    Si se especifica source, filtra por fuente.
    Retorna lista de resultados válidos (no expirados) o None.
    """
    db = await _get_db()
    try:
        cutoff = time.time() - CACHE_TTL_SECONDS
        query_key = item_name.strip().upper()

        if source:
            cursor = await db.execute(
                """SELECT best_name, price, link, similarity, source, created_at
                   FROM price_cache
                   WHERE UPPER(item_name) = ? AND region = ? AND source = ? AND created_at > ?
                   ORDER BY price ASC""",
                (query_key, region, source, cutoff),
            )
        else:
            cursor = await db.execute(
                """SELECT best_name, price, link, similarity, source, created_at
                   FROM price_cache
                   WHERE UPPER(item_name) = ? AND region = ? AND created_at > ?
                   ORDER BY price ASC""",
                (query_key, region, cutoff),
            )

        rows = await cursor.fetchall()
        if not rows:
            return None

        results = []
        for row in rows:
            results.append({
                "nombre_encontrado": row[0],
                "precio": row[1],
                "link": row[2],
                "similitud": row[3],
                "fuente": row[4],
                "desde_cache": True,
                "cache_age_hours": round((time.time() - row[5]) / 3600, 1),
            })
        return results

    finally:
        await db.close()


async def set_cached(
    item_name: str,
    region: str,
    best_name: str,
    price: float,
    link: str,
    similarity: float,
    source: str,
) -> None:
    """Guarda o actualiza un resultado en caché."""
    db = await _get_db()
    try:
        query_key = item_name.strip().upper()
        await db.execute(
            """INSERT INTO price_cache (item_name, region, best_name, price, link, similarity, source, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(item_name, region, source)
               DO UPDATE SET best_name=excluded.best_name, price=excluded.price,
                             link=excluded.link, similarity=excluded.similarity,
                             created_at=excluded.created_at""",
            (query_key, region, best_name, price, link, similarity, source, time.time()),
        )
        await db.commit()
    finally:
        await db.close()


async def clear_expired() -> int:
    """Elimina entradas expiradas. Retorna la cantidad eliminada."""
    db = await _get_db()
    try:
        cutoff = time.time() - CACHE_TTL_SECONDS
        cursor = await db.execute(
            "DELETE FROM price_cache WHERE created_at < ?", (cutoff,)
        )
        await db.commit()
        return cursor.rowcount
    finally:
        await db.close()


async def clear_all() -> int:
    """Elimina toda la caché. Retorna la cantidad eliminada."""
    db = await _get_db()
    try:
        cursor = await db.execute("DELETE FROM price_cache")
        await db.commit()
        return cursor.rowcount
    finally:
        await db.close()


async def get_stats() -> dict:
    """Retorna estadísticas de la caché."""
    db = await _get_db()
    try:
        cutoff = time.time() - CACHE_TTL_SECONDS

        cursor = await db.execute("SELECT COUNT(*) FROM price_cache")
        total = (await cursor.fetchone())[0]

        cursor = await db.execute(
            "SELECT COUNT(*) FROM price_cache WHERE created_at > ?", (cutoff,)
        )
        valid = (await cursor.fetchone())[0]

        cursor = await db.execute(
            "SELECT source, COUNT(*) FROM price_cache WHERE created_at > ? GROUP BY source",
            (cutoff,),
        )
        by_source = {row[0]: row[1] for row in await cursor.fetchall()}

        return {
            "total_entries": total,
            "valid_entries": valid,
            "expired_entries": total - valid,
            "by_source": by_source,
        }
    finally:
        await db.close()
