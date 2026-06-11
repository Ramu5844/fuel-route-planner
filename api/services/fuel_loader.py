"""
fuel_loader.py
--------------
Loads fuel price data from the real OPIS CSV and enriches each station with
lat/lon coordinates by joining against a US cities database.

CSV columns expected:
    OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price

Coordinate lookup strategy
---------------------------
The CSV has no lat/lon columns, so we join City + State against a bundled
US cities database (us_cities.csv, ~30k cities) that ships with this project.
This avoids calling a geocoding API for each of the 7,900 stations and runs
entirely offline in < 200ms.

Stations whose City+State doesn't match the cities database (~0.2%) are dropped.
Canadian stations (AB, BC, MB, NB, NS, ON, QC, SK, YT) are excluded.

Result is cached in module memory after first load.
"""

import csv
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from django.conf import settings

logger = logging.getLogger(__name__)

CANADIAN_PROVINCES = {'AB', 'BC', 'MB', 'NB', 'NS', 'ON', 'QC', 'SK', 'YT'}


@dataclass
class FuelStation:
    name: str
    city: str
    state: str
    price_per_gallon: float
    lat: float
    lon: float

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "city": self.city,
            "state": self.state,
            "price_per_gallon": round(self.price_per_gallon, 3),
            "latitude": self.lat,
            "longitude": self.lon,
        }


# ── module-level cache ────────────────────────────────────────────────────────
_stations: Optional[list[FuelStation]] = None


def _load_city_coords(cities_csv: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """
    Build a (CITY_UPPER, STATE_CODE) → (lat, lon) lookup from the bundled
    US cities database.
    """
    coords: dict[tuple[str, str], tuple[float, float]] = {}
    try:
        with open(cities_csv, newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                city  = row.get('CITY', '').strip().upper()
                state = row.get('STATE_CODE', '').strip().upper()
                try:
                    lat = float(row['LATITUDE'])
                    lon = float(row['LONGITUDE'])
                except (ValueError, KeyError):
                    continue
                key = (city, state)
                if key not in coords:          # keep first (usually largest city)
                    coords[key] = (lat, lon)
    except FileNotFoundError:
        logger.error("us_cities.csv not found at %s", cities_csv)
    logger.info("Loaded %d city coordinate entries", len(coords))
    return coords


def load_fuel_stations() -> list[FuelStation]:
    """
    Load all US fuel stations from the OPIS CSV, enriched with coordinates.
    Cached in memory after first call — subsequent calls return instantly.
    """
    global _stations
    if _stations is not None:
        return _stations

    fuel_csv  = settings.FUEL_PRICES_CSV
    cities_csv = Path(fuel_csv).parent / 'us_cities.csv'

    city_coords = _load_city_coords(cities_csv)
    stations: list[FuelStation] = []
    skipped = 0

    try:
        with open(fuel_csv, newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                state = row.get('State', '').strip().upper()
                if state in CANADIAN_PROVINCES:
                    continue

                city = row.get('City', '').strip()
                try:
                    price = float(row.get('Retail Price', 0))
                except (ValueError, TypeError):
                    skipped += 1
                    continue

                key = (city.upper(), state)
                coords = city_coords.get(key)
                if coords is None:
                    skipped += 1
                    continue

                stations.append(FuelStation(
                    name=row.get('Truckstop Name', '').strip(),
                    city=city,
                    state=state,
                    price_per_gallon=price,
                    lat=coords[0],
                    lon=coords[1],
                ))

    except FileNotFoundError:
        logger.error("fuel_prices.csv not found at %s", fuel_csv)

    logger.info("Loaded %d fuel stations (%d skipped/unmatched)", len(stations), skipped)
    _stations = stations
    return _stations