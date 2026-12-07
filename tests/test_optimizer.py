from types import SimpleNamespace
from django.test import SimpleTestCase, override_settings

from apps.trips.services.optimizer import FuelOptimizationError, optimize_fuel_stops

@override_settings(ROUTE_STATION_CORRIDOR_MILES=20, ROUTE_MAX_RANGE_MILES=500, VEHICLE_MPG=10)
class FuelOptimizerTests(SimpleTestCase):
    def setUp(self):
        # Straight east-west route; station coordinates sit directly on its geometry.
        self.route = [[-100.0, 40.0], [-90.0, 40.0]]

    def station(self, station_id, longitude, price):
        return SimpleNamespace(
            external_id=station_id, name=station_id, address="", city="", state="",
            latitude=40.0, longitude=longitude, price_per_gallon=price,
        )

    def test_short_trip_needs_no_stop_and_has_zero_post_departure_spend(self):
        result = optimize_fuel_stops(self.route, 300, [], corridor_miles=20)
        self.assertEqual(result["stops"], [])
        self.assertEqual(result["estimated_refueling_cost_usd"], 0)
        self.assertEqual(result["total_fuel_consumed_gallons"], 30)

    def test_long_trip_finds_feasible_stops_and_calculates_cost(self):
        stations = [self.station("mid", -95.5556, 3.00), self.station("late", -92.2222, 2.00)]
        result = optimize_fuel_stops(self.route, 900, stations, corridor_miles=20)
        self.assertEqual([stop["station_id"] for stop in result["stops"]], ["mid", "late"])
        self.assertAlmostEqual(result["estimated_refueling_cost_usd"], 100.0, delta=1.0)
        self.assertEqual(result["total_fuel_consumed_gallons"], 90)

    def test_no_station_path_fails_when_trip_exceeds_full_tank_range(self):
        with self.assertRaises(FuelOptimizationError):
            optimize_fuel_stops(self.route, 700, [], corridor_miles=20)
