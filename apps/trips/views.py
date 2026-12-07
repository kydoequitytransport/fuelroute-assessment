import logging
import math

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.fuel.models import FuelStation
from .serializers import OptimizeTripRequestSerializer
from .services.geocoding import GeocodingError, PhotonGeocoder
from .services.routing import RoutingError, OsrmRouter
from .services.optimizer import FuelOptimizationError, optimize_fuel_stops

logger = logging.getLogger(__name__)

class HealthView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        return Response({"status": "ok", "service": "fuel-route-api"})

class OptimizeTripView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = OptimizeTripRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            geocoder = PhotonGeocoder()
            start = geocoder.resolve(data["start"])
            finish = geocoder.resolve(data["finish"])
            route = OsrmRouter().get_route(start, finish)

            # Coarse bounding-box prefilter keeps station projection work proportional
            # to stations near this route instead of scanning the entire national dataset.
            lons = [point[0] for point in route["coordinates"]]
            lats = [point[1] for point in route["coordinates"]]
            corridor = data.get("corridor_miles") or 20.0
            lat_margin = corridor / 69.093
            max_abs_lat = max(abs(min(lats)), abs(max(lats)))
            lon_margin = corridor / (69.093 * max(0.2, math.cos(math.radians(max_abs_lat))))
            stations_qs = FuelStation.objects.filter(
                latitude__isnull=False,
                longitude__isnull=False,
                latitude__gte=min(lats) - lat_margin,
                latitude__lte=max(lats) + lat_margin,
                longitude__gte=min(lons) - lon_margin,
                longitude__lte=max(lons) + lon_margin,
            ).only(
                "external_id", "name", "address", "city", "state", "latitude", "longitude", "price_per_gallon", "source_record_count"
            )
            stations = list(stations_qs)
            result = optimize_fuel_stops(
                route_coordinates=route["coordinates"],
                route_distance_miles=route["distance_miles"],
                stations=stations,
                corridor_miles=data.get("corridor_miles"),
            )
        except GeocodingError as exc:
            return Response({"error": "geocoding_failed", "detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except RoutingError as exc:
            return Response({"error": "routing_failed", "detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        except FuelOptimizationError as exc:
            return Response({"error": "fuel_optimization_failed", "detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except Exception:
            logger.exception("Unexpected trip optimization error")
            return Response({"error": "internal_error", "detail": "Unexpected server error."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response({
            "route": {
                "distance_miles": round(route["distance_miles"], 2),
                "duration_minutes": round(route["duration_seconds"] / 60, 1),
                "geometry": {"type": "LineString", "coordinates": route["coordinates"]},
                "map_url": self._map_url(start, finish),
            },
            "vehicle": {"max_range_miles": 500, "fuel_economy_mpg": 10, "starting_state": "full_tank"},
            "fuel": result,
            "data_quality": {
                "fuel_stations_available": len(stations),
                "stations_missing_coordinates": FuelStation.objects.filter(latitude__isnull=True).count(),
                "stations_considered": result["stations_considered"],
                "note": "Results depend on the imported fuel-price dataset and its freshness. Station access detours are not added to route mileage."
            },
            "external_api_calls": {
                "geocoding": int(not start.get("cache_hit")) + int(not finish.get("cache_hit")),
                "routing": int(not route.get("cache_hit")),
            },
        })

    @staticmethod
    def _map_url(start, finish):
        return f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route={start['latitude']}%2C{start['longitude']}%3B{finish['latitude']}%2C{finish['longitude']}"
