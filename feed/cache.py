"""Lenta postlari uchun kesh. Kesh ishlamasa (Redis o'chgan), sayt bazadan o'qiydi."""
import logging
from uuid import uuid4

from django.core.cache import cache

logger = logging.getLogger(__name__)

VERSION_KEY = "feed:version"
TTL = 60 * 5  # eng ko'pi bilan 5 daqiqa


def get_or_build(user_id, page, build):
    try:
        version = cache.get_or_set(VERSION_KEY, lambda: uuid4().hex, None)
        key = f"feed:{version}:{user_id}:{page}"
        data = cache.get(key)
    except Exception:
        logger.warning("Feed keshini o'qib bo'lmadi", exc_info=True)
        return build()

    if data is None:
        data = build()
        try:
            cache.set(key, data, TTL)
        except Exception:
            logger.warning("Feed keshiga yozib bo'lmadi", exc_info=True)
    return data


def invalidate():
    """Versiyani almashtiradi: barcha eski kalitlar ishlatilmay qoladi."""
    try:
        cache.set(VERSION_KEY, uuid4().hex, None)
    except Exception:
        logger.warning("Feed keshini yangilab bo'lmadi", exc_info=True)
