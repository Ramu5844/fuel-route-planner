"""
fuel_optimizer.py
Greedy cheapest-fuel algorithm for a US driving route.

Algorithm
=========
1. Sample the OSRM route waypoints at ~20-mile intervals with cumulative
   mile markers (absolute distance from start).

2. Simulate driving with a full tank (MAX_RANGE = 500 miles):
   - At each iteration, find all fuel stations within DETOUR_MILES of any
     upcoming waypoint that we can reach before the tank empties.
   - If none found, widen the search radius up to 2× (handles sparse data).
   - Pick the cheapest reachable station; fill to full tank.
   - Repeat until the remaining distance ≤ tank range.

Time complexity: O(iterations × waypoints × stations) — typically < 50ms.
"""

import logging, math
from dataclasses import dataclass
from django.conf import settings
from .fuel_loader import FuelStation, load_fuel_stations

logger = logging.getLogger(__name__)

MAX_RANGE    = settings.VEHICLE_MAX_RANGE_MILES   # 500
MPG          = settings.VEHICLE_MPG               # 10
TANK_GALLONS = settings.VEHICLE_TANK_GALLONS      # 50
BASE_DETOUR  = 55   # primary search radius (miles)
MAX_DETOUR   = 120  # widened radius for sparse coverage areas
SAMPLE_EVERY = 20   # sample interval (miles)


def _hav(lat1, lon1, lat2, lon2):
    """Haversine distance in miles."""
    R = 3958.8
    a = (math.sin(math.radians(lat2-lat1)/2)**2
         + math.cos(math.radians(lat1))*math.cos(math.radians(lat2))
         * math.sin(math.radians(lon2-lon1)/2)**2)
    return R * 2 * math.asin(math.sqrt(min(1.0, a)))


def _sample(wps, step):
    """Reduce [lon,lat] list to one point per ~step miles."""
    if not wps:
        return []
    pts = [{"lat": wps[0][1], "lon": wps[0][0], "dist": 0.0}]
    cum, last = 0.0, 0.0
    for i in range(1, len(wps)):
        p, c = wps[i-1], wps[i]
        cum += _hav(p[1], p[0], c[1], c[0])
        if cum - last >= step:
            pts.append({"lat": c[1], "lon": c[0], "dist": cum})
            last = cum
    lw = wps[-1]
    if (lw[1], lw[0]) != (pts[-1]["lat"], pts[-1]["lon"]):
        pts.append({"lat": lw[1], "lon": lw[0], "dist": cum})
    return pts


def _find_candidates(pts, pos, tank, stations, detour):
    """
    Return dict: id(station) → (effective_offset_miles, station)
    for all stations reachable from `pos` given `tank` miles of fuel.
    Searches waypoints pts with cumulative distances ≥ pos.
    """
    deg_r = detour / 69.0
    cands = {}
    for wp in pts:
        offset = wp["dist"] - pos   # miles from current position to this WP
        if offset < 0:
            continue                # already passed
        if offset > tank:
            break                   # can't reach and everything beyond is further
        for s in stations:
            if abs(s.lat - wp["lat"]) > deg_r or abs(s.lon - wp["lon"]) > deg_r:
                continue
            d = _hav(wp["lat"], wp["lon"], s.lat, s.lon)
            if d > detour:
                continue
            eff = offset + d        # total detour-inclusive offset from pos
            sid = id(s)
            if sid not in cands or eff < cands[sid][0]:
                cands[sid] = (eff, s)
    return {k: v for k, v in cands.items() if v[0] <= tank}


@dataclass
class FuelStop:
    station: FuelStation
    miles_from_start: float
    gallons_pumped: float
    cost: float

    def to_dict(self):
        d = self.station.to_dict()
        d.update({
            "miles_from_start": round(self.miles_from_start, 1),
            "gallons_pumped":   round(self.gallons_pumped, 2),
            "stop_cost":        round(self.cost, 2),
        })
        return d


def find_optimal_fuel_stops(waypoints, total_distance_miles):
    """
    Args:
        waypoints:            list of [lon, lat] from OSRM
        total_distance_miles: total route distance

    Returns:
        { fuel_stops, total_fuel_cost, total_gallons, total_distance_miles }
    """
    stations = load_fuel_stations()
    if not stations:
        return _empty(total_distance_miles)

    pts        = _sample(waypoints, SAMPLE_EVERY)
    stops      = []
    tank       = MAX_RANGE   # full at start
    pos        = 0.0
    total_cost = 0.0
    total_gal  = 0.0

    for iteration in range(60):
        to_dest = total_distance_miles - pos
        if tank >= to_dest:
            break  # can reach destination — done

        # Try base detour; widen if sparse coverage
        cands = _find_candidates(pts, pos, tank, stations, BASE_DETOUR)
        if not cands:
            cands = _find_candidates(pts, pos, tank, stations, MAX_DETOUR)
        if not cands:
            # Truly no stations reachable — advance a safe distance and retry
            advance = min(MAX_RANGE * 0.4, to_dest - 1, tank * 0.9)
            advance = max(advance, 10.0)
            pos  += advance
            tank -= advance
            logger.warning("No stations at %.0f mi (range %.0f); advancing %.0f mi",
                           pos - advance, tank + advance, advance)
            continue

        # Cheapest, tie-break closest
        eff, best = min(cands.values(), key=lambda x: (x[1].price_per_gallon, x[0]))

        # Fill maths
        gal_left    = max(0.0, tank - eff) / MPG
        gal_fill    = TANK_GALLONS - gal_left
        cost        = gal_fill * best.price_per_gallon
        total_cost += cost
        total_gal  += gal_fill
        pos        += eff
        tank        = MAX_RANGE   # full after fill-up

        stops.append(FuelStop(
            station=best,
            miles_from_start=pos,
            gallons_pumped=gal_fill,
            cost=cost,
        ))

        logger.debug("Stop %d: %s,%s %.0f mi from start, %.2f gal, $%.2f, tank reset",
                     len(stops), best.city, best.state, pos, gal_fill, cost)

    return {
        "fuel_stops":           [s.to_dict() for s in stops],
        "total_fuel_cost":      round(total_cost, 2),
        "total_gallons":        round(total_gal, 2),
        "total_distance_miles": round(total_distance_miles, 2),
    }


def _empty(d):
    return {"fuel_stops": [], "total_fuel_cost": 0.0, "total_gallons": 0.0,
            "total_distance_miles": round(d, 2), "warning": "No fuel data."}