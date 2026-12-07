import hashlib
import requests
from django.core.cache import cache
from django.conf import settings

class RoutingError(Exception):
    pass

class OsrmRouter:
    """One OSRM route request returns distance, duration and full GeoJSON geometry."""
    def get_route(self, start, finish):
        coordinates = (
            f"{start['longitude']},{start['latitude']};"
            f"{finish['longitude']},{finish['latitude']}"
        )
        cache_key = "route:v1:" + hashlib.sha256(coordinates.encode("utf-8")).hexdigest()
        cached = cache.get(cache_key)
        if cached:
            return {**cached, "cache_hit": True}
        url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coordinates}"
        try:
            response = requests.get(
                url,
                params={"overview": "full", "geometries": "geojson", "steps": "false"},
                headers={"User-Agent": "FuelRouteAssessment/1.0"},
                timeout=(3, 12),
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise RoutingError("The routing provider is temporarily unavailable.") from exc
        if payload.get("code") != "Ok" or not payload.get("routes"):
            raise RoutingError("No drivable route could be found between these locations.")
        route = payload["routes"][0]
        result = {
            "distance_miles": route["distance"] / 1609.344,
            "duration_seconds": route["duration"],
            "coordinates": route["geometry"]["coordinates"],
        }
        cache.set(cache_key, result, 60 * 60 * 6)
        return {**result, "cache_hit": False}
