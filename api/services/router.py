"""
router.py
---------
Fetches a driving route between two coordinate pairs using the FREE OSRM
(Open Source Routing Machine) public server — no API key required.

We make EXACTLY ONE API call:
  GET /route/v1/driving/{lon1},{lat1};{lon2},{lat2}
      ?overview=full&geometries=geojson&steps=false&annotations=false

The response includes:
  - GeoJSON LineString geometry (full route polyline)
  - Total distance in metres → converted to miles
  - A list of (lat, lon) waypoints sampled every ~25 miles for fuel-stop matching

Caching: route results are cached for 24 hours keyed by rounded coords.
"""

import hashlib
import logging
import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

CACHE_TIMEOUT = 86400  # 24 hours
KM_PER_MILE = 1.60934


def _cache_key(start: tuple, end: tuple) -> str:
    # Round to 3 decimal places (~100m precision) for cache stability
    key = f"{round(start[0],3)},{round(start[1],3)};{round(end[0],3)},{round(end[1],3)}"
    return "route_" + hashlib.md5(key.encode()).hexdigest()


def get_route(start: tuple[float, float], end: tuple[float, float]) -> dict:
    """
    Fetch route from OSRM.

    Args:
        start: (lat, lon) of origin
        end:   (lat, lon) of destination

    Returns dict with:
        distance_miles: float
        geojson_geometry: dict (GeoJSON LineString)
        waypoints: list of [lon, lat] coordinates sampled along the route
    """
    ck = _cache_key(start, end)
    cached = cache.get(ck)
    if cached:
        logger.debug("Route cache hit")
        return cached

    # OSRM uses lon,lat order
    coords = f"{start[1]},{start[0]};{end[1]},{end[0]}"
    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coords}"
    params = {
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
        "annotations": "false",
    }

    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        raise ValueError(f"Routing service unavailable: {exc}") from exc

    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError(
            "Could not calculate a driving route between these locations. "
            "Please ensure both locations are reachable by road in the USA."
        )

    route = data["routes"][0]
    distance_m = route["distance"]
    distance_miles = distance_m / 1000 / KM_PER_MILE
    geojson_geometry = route["geometry"]          # GeoJSON LineString
    all_coords = geojson_geometry["coordinates"]  # list of [lon, lat]

    result = {
        "distance_miles": round(distance_miles, 2),
        "geojson_geometry": geojson_geometry,
        "waypoints": all_coords,  # full list of [lon, lat] points
    }

    cache.set(ck, result, CACHE_TIMEOUT)
    logger.info("Route fetched: %.1f miles, %d waypoints", distance_miles, len(all_coords))
    return result