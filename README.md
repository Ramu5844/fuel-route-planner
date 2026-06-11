# Fuel Route Planner API

A high-performance Django REST API that calculates optimal fuel stops along a US driving route, minimising total fuel cost while ensuring the vehicle (500-mile range, 10 MPG) never runs out of fuel.

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Place your fuel_prices.csv in the project root (same folder as manage.py)

# 3. Run the server
python manage.py runserver

# 4. Call the API
curl -X POST http://127.0.0.1:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "Dallas, TX", "end": "Los Angeles, CA"}'
```

---

## API Reference

### `POST /api/route/`

**Request body:**
```json
{
  "start": "Dallas, TX",
  "end": "Los Angeles, CA"
}
```

**Response:**
```json
{
  "start": "Dallas, TX",
  "end": "Los Angeles, CA",
  "start_coordinates": { "latitude": 32.77, "longitude": -96.79 },
  "end_coordinates":   { "latitude": 34.05, "longitude": -118.24 },
  "total_distance_miles": 1432.5,
  "total_fuel_cost": 178.34,
  "total_gallons": 47.2,
  "fuel_stops": [
    {
      "name": "Pilot Travel Centers",
      "city": "El Paso",
      "state": "TX",
      "price_per_gallon": 3.55,
      "latitude": 31.76,
      "longitude": -106.48,
      "miles_from_start": 612.3,
      "gallons_pumped": 24.5,
      "stop_cost": 86.98
    }
  ],
  "route_geojson": { "type": "Feature", "geometry": { ... }, "properties": { ... } },
  "fuel_stops_geojson": { "type": "FeatureCollection", "features": [ ... ] },
  "response_time_ms": 245
}
```

**Error responses:**
- `400` – Invalid/unrecognised locations
- `502` – Routing service unavailable

---

## Architecture

```
POST /api/route/
       │
       ▼
 RouteRequestSerializer     ← validates start/end strings
       │
       ▼
 geocoder.geocode()         ← Nominatim (OpenStreetMap) — 1 call per unique location
       │                       24-hour cache
       ▼
 router.get_route()         ← OSRM public server — EXACTLY 1 call per unique route pair
       │                       Returns GeoJSON geometry + waypoints + distance
       │                       24-hour cache
       ▼
 fuel_optimizer             ← Pure Python, no external calls
   find_optimal_fuel_stops()
       │   • Loads fuel stations from CSV (cached in memory at startup)
       │   • Samples route every ~25 miles
       │   • Greedy algorithm: always pick cheapest reachable station
       │                       that still leaves enough range to continue
       ▼
 JSON Response               ← route GeoJSON + fuel stops + costs
```

## External APIs Used

| Service | Purpose | Cost | Calls |
|---------|---------|------|-------|
| OSRM (`router.project-osrm.org`) | Driving directions + route geometry | Free, no key | **1 per route** |
| Nominatim (`nominatim.openstreetmap.org`) | Location → coordinates | Free, no key | 1-2 per request (cached) |

## Performance

| Scenario | Latency |
|----------|---------|
| Cold (no cache) | 1–3 seconds |
| Warm (24h cache) | < 100 ms |

## Fuel Stop Algorithm

The greedy algorithm works as follows:

1. Start with a full tank (50 gallons = 500-mile range)
2. Sample the route into positions every ~25 miles
3. At each position, find all fuel stations within ~50 miles
4. Among stations reachable before the tank runs empty, choose the **cheapest**
5. Fill to full tank at that station
6. Repeat until the destination is reachable without another stop

This is optimal for single-commodity greedy selection and runs in O(waypoints × stations) time — typically under 50ms.

## Vehicle Assumptions

- Maximum range: **500 miles** (full tank)
- Fuel efficiency: **10 MPG**
- Tank size: **50 gallons**
- Starts with a full tank

## CSV Format

The `fuel_prices.csv` must have these columns:
```
OPIS Truckstop Index,State,City,Retail Price
Pilot Travel Centers,TX,Dallas,3.45
```

Cities are matched to coordinates via a built-in lookup table covering ~150 US cities.