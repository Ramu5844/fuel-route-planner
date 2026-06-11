"""
views.py
--------
Single API endpoint: POST /api/route/

Flow:
  1. Validate input (start, end strings)
  2. Geocode both locations  (cached 24h)
  3. Fetch route from OSRM   (cached 24h, 1 API call)
  4. Run fuel optimizer      (fast in-memory)
  5. Return consolidated JSON response

Typical response time:
  - Cold (no cache): 1-3 seconds  (geocoding + OSRM)
  - Warm (cached):   <100ms
"""

import logging
import time
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .serializers import RouteRequestSerializer
from .services.geocoder import geocode
from .services.router import get_route
from .services.fuel_optimizer import find_optimal_fuel_stops

logger = logging.getLogger(__name__)


class RoutePlannerView(APIView):
    """
    POST /api/route/

    Body (JSON):
        {
            "start": "Dallas, TX",
            "end": "Los Angeles, CA"
        }

    Response (JSON):
        {
            "start": "Dallas, TX",
            "end": "Los Angeles, CA",
            "total_distance_miles": 1432.5,
            "total_fuel_cost": 178.34,
            "total_gallons": 47.2,
            "fuel_stops": [ ... ],
            "route": {
                "type": "Feature",
                "geometry": { GeoJSON LineString },
                "properties": { ... }
            },
            "response_time_ms": 245
        }
    """
    def get(self, request):
        return Response({
            "message": "API is running successfully"
        })

    def post(self, request):
        print("REQUEST DATA =", request.data)
        
        t0 = time.perf_counter()

        # ── 1. Validate input ──────────────────────────────────────────────
        ser = RouteRequestSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"error": "Invalid input", "details": ser.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        start_str = ser.validated_data["start"]
        end_str = ser.validated_data["end"]

        # ── 2. Geocode ─────────────────────────────────────────────────────
        try:
            start_coords = geocode(start_str)
            end_coords = geocode(end_str)
        except ValueError as exc:
            return Response(
                {"error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ── 3. Routing (1 OSRM call) ───────────────────────────────────────
        try:
            route_data = get_route(start_coords, end_coords)
        except ValueError as exc:
            return Response(
                {"error": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # ── 4. Fuel optimisation ───────────────────────────────────────────
        fuel_result = find_optimal_fuel_stops(
            waypoints=route_data["waypoints"],
            total_distance_miles=route_data["distance_miles"],
        )

        # ── 5. Build GeoJSON Feature for the route ─────────────────────────
        route_feature = {
            "type": "Feature",
            "geometry": route_data["geojson_geometry"],
            "properties": {
                "start": start_str,
                "end": end_str,
                "distance_miles": route_data["distance_miles"],
                "fuel_stops_count": len(fuel_result["fuel_stops"]),
            },
        }

        # ── 6. Build fuel stop GeoJSON FeatureCollection ───────────────────
        fuel_stop_features = []
        for stop in fuel_result["fuel_stops"]:
            fuel_stop_features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [stop["longitude"], stop["latitude"]],
                },
                "properties": stop,
            })

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        response_body = {
            "start": start_str,
            "end": end_str,
            "start_coordinates": {
                "latitude": start_coords[0],
                "longitude": start_coords[1],
            },
            "end_coordinates": {
                "latitude": end_coords[0],
                "longitude": end_coords[1],
            },
            "total_distance_miles": fuel_result["total_distance_miles"],
            "total_fuel_cost": fuel_result["total_fuel_cost"],
            "total_gallons": fuel_result["total_gallons"],
            "fuel_stops": fuel_result["fuel_stops"],
            "route_geojson": route_feature,
            "fuel_stops_geojson": {
                "type": "FeatureCollection",
                "features": fuel_stop_features,
            },
            "response_time_ms": elapsed_ms,
        }

        if "warning" in fuel_result:
            response_body["warning"] = fuel_result["warning"]

        logger.info(
            "Route %s→%s: %.1f mi, %d stops, $%.2f, %dms",
            start_str, end_str,
            fuel_result["total_distance_miles"],
            len(fuel_result["fuel_stops"]),
            fuel_result["total_fuel_cost"],
            elapsed_ms,
        )

        return Response(response_body, status=status.HTTP_200_OK)