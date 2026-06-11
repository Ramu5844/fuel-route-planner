"""
geocoder.py
-----------
Converts a US city/address string into (lat, lon) using the free Nominatim API
(OpenStreetMap).  Results are cached for 24 hours so repeated queries are instant.

Design decisions:
  - Single Nominatim call per unique location string
  - Cache key is a normalised lowercase version of the query
  - 5-second timeout with a clear error message on failure
"""

import hashlib
import logging
import requests
from django.core.cache import cache

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "FuelRoutePlanner/1.0 (assignment project)"}
CACHE_TIMEOUT = 86400  # 24 hours


def geocode(location: str) -> tuple[float, float]:
    """
    Convert a location string (e.g. "Dallas, TX") to (latitude, longitude).
    Raises ValueError if the location cannot be found.
    """
    normalised = location.strip().lower()
    cache_key = "geo_" + hashlib.md5(normalised.encode()).hexdigest()

    cached = cache.get(cache_key)
    if cached:
        logger.debug("Geocode cache hit: %s", location)
        return cached

    params = {
        "q": f"{location}, USA",
        "format": "json",
        "limit": 1,
        "countrycodes": "us",
    }

    try:
        resp = requests.get(NOMINATIM_URL, params=params, headers=HEADERS, timeout=5)
        resp.raise_for_status()
        results = resp.json()
    except requests.RequestException as exc:
        raise ValueError(f"Geocoding service unavailable: {exc}") from exc

    if not results:
        raise ValueError(
            f"Location not found: '{location}'. "
            "Please use a format like 'Dallas, TX' or 'Chicago, Illinois'."
        )

    lat = float(results[0]["lat"])
    lon = float(results[0]["lon"])

    # Rough bounds check — continental US + AK/HI
    if not (-180 <= lon <= -60 and 18 <= lat <= 72):
        raise ValueError(
            f"Location '{location}' appears to be outside the USA. "
            "This API only supports US locations."
        )

    coords = (lat, lon)
    cache.set(cache_key, coords, CACHE_TIMEOUT)
    logger.debug("Geocoded '%s' → %s", location, coords)
    return coords