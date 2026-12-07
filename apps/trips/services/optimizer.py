"""Fuel-stop optimization using a shortest-path dynamic program over route stations."""
import math
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings

EARTH_RADIUS_MILES = 3958.7613

class FuelOptimizationError(Exception):
    pass

@dataclass
class RouteNode:
    position_miles: float
    station: object | None = None


def haversine_miles(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(min(1.0, a)))


def _project_station_onto_route(station, coordinates, cumulative, corridor_miles):
    """Return (cross-track distance, along-route miles) using local equirectangular projection."""
    best = (float("inf"), None)
    sx, sy = station.longitude, station.latitude
    for idx in range(len(coordinates) - 1):
        lon1, lat1 = coordinates[idx]
        lon2, lat2 = coordinates[idx + 1]
        mean_lat = math.radians((lat1 + lat2 + sy) / 3)
        scale_x = math.cos(mean_lat) * 69.093
        scale_y = 69.093
        ax, ay = (lon1 - sx) * scale_x, (lat1 - sy) * scale_y
        bx, by = (lon2 - sx) * scale_x, (lat2 - sy) * scale_y
        vx, vy = bx - ax, by - ay
        denom = vx * vx + vy * vy
        t = 0.0 if denom == 0 else max(0.0, min(1.0, -(ax * vx + ay * vy) / denom))
        cross_track = math.hypot(ax + t * vx, ay + t * vy)
        segment_length = cumulative[idx + 1] - cumulative[idx]
        along = cumulative[idx] + t * segment_length
        if cross_track < best[0]:
            best = (cross_track, along)
    if best[1] is None or best[0] > corridor_miles:
        return None
    return best[1]


def optimize_fuel_stops(route_coordinates, route_distance_miles, stations, corridor_miles=None):
    """Find the minimum-cost feasible refueling plan with 1-mile fuel-state granularity.

    Dijkstra states are (route-node index, remaining range in miles). At a station,
    buying one mile of range costs price_per_gallon / MPG / 1 mile. Driving to the
    next station consumes the corresponding range at zero additional cost.
    """
    import heapq

    if route_distance_miles <= 0 or len(route_coordinates) < 2:
        raise FuelOptimizationError("The route geometry is invalid.")
    corridor = corridor_miles or settings.ROUTE_STATION_CORRIDOR_MILES
    cumulative = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(route_coordinates, route_coordinates[1:]):
        cumulative.append(cumulative[-1] + haversine_miles(lon1, lat1, lon2, lat2))
    geometry_length = cumulative[-1]
    if geometry_length <= 0:
        raise FuelOptimizationError("The route geometry has no measurable length.")
    scale = route_distance_miles / geometry_length
    cumulative = [value * scale for value in cumulative]

    candidates = []
    for station in stations:
        position = _project_station_onto_route(station, route_coordinates, cumulative, corridor)
        if position is not None and 0.05 < position < route_distance_miles - 0.05:
            candidates.append(RouteNode(float(round(position)), station))
    candidates.sort(key=lambda node: node.position_miles)

    # Multiple stations mapped to the same whole-mile route position: retain the cheapest.
    deduped = []
    for candidate in candidates:
        if deduped and candidate.position_miles == deduped[-1].position_miles:
            if Decimal(candidate.station.price_per_gallon) < Decimal(deduped[-1].station.price_per_gallon):
                deduped[-1] = candidate
        else:
            deduped.append(candidate)

    destination_mile = int(round(route_distance_miles))
    nodes = [RouteNode(0.0), *deduped, RouteNode(float(destination_mile))]
    # Start and finish are special nodes, not fuel stations.
    node_count = len(nodes)
    max_range = int(settings.ROUTE_MAX_RANGE_MILES)
    mpg = float(settings.VEHICLE_MPG)
    start_state = (0, max_range)
    distances = {start_state: 0.0}
    previous = {}
    queue = [(0.0, 0, max_range)]
    final_state = None

    while queue:
        cost, node_idx, fuel_left = heapq.heappop(queue)
        state = (node_idx, fuel_left)
        if cost > distances.get(state, float("inf")):
            continue
        if node_idx == node_count - 1:
            final_state = state
            break

        node = nodes[node_idx]
        # Buy one mile of range at this station; fractional gallon cost is price / MPG.
        if node.station is not None and fuel_left < max_range:
            next_state = (node_idx, fuel_left + 1)
            purchase_cost = float(node.station.price_per_gallon) / mpg
            next_cost = cost + purchase_cost
            if next_cost < distances.get(next_state, float("inf")):
                distances[next_state] = next_cost
                previous[next_state] = (state, "buy")
                heapq.heappush(queue, (next_cost, node_idx, fuel_left + 1))

        # Drive to the next station (or destination) without making an API call.
        gap = int(nodes[node_idx + 1].position_miles - node.position_miles)
        if gap <= fuel_left:
            next_state = (node_idx + 1, fuel_left - gap)
            if cost < distances.get(next_state, float("inf")):
                distances[next_state] = cost
                previous[next_state] = (state, "drive")
                heapq.heappush(queue, (cost, node_idx + 1, fuel_left - gap))

    if final_state is None:
        raise FuelOptimizationError(
            "No feasible refueling path exists with a 500-mile range. Add fuel stations along this route or widen the corridor."
        )

    # Reconstruct state actions, then aggregate all incremental purchases per station.
    actions = []
    cursor = final_state
    while cursor != start_state:
        prior, action = previous[cursor]
        actions.append((prior, cursor, action))
        cursor = prior
    actions.reverse()

    purchases = {}
    for prior, current, action in actions:
        if action == "buy":
            idx = prior[0]
            purchases[idx] = purchases.get(idx, 0) + 1

    stops = []
    purchased_gallons = 0.0
    for node_idx, miles_bought in sorted(purchases.items()):
        if miles_bought <= 0:
            continue
        station = nodes[node_idx].station
        gallons = miles_bought / mpg
        price = float(station.price_per_gallon)
        amount = gallons * price
        purchased_gallons += gallons
        stops.append({
            "station_id": station.external_id,
            "name": station.name,
            "address": station.address,
            "city": station.city,
            "state": station.state,
            "latitude": station.latitude,
            "longitude": station.longitude,
            "price_per_gallon_usd": round(price, 3),
            "distance_from_start_miles": round(nodes[node_idx].position_miles, 2),
            "gallons_purchased": round(gallons, 2),
            "estimated_purchase_cost_usd": round(amount, 2),
        })

    return {
        "stops": stops,
        "estimated_refueling_cost_usd": round(distances[final_state], 2),
        "fuel_purchased_after_departure_gallons": round(purchased_gallons, 2),
        "total_fuel_consumed_gallons": round(route_distance_miles / mpg, 2),
        "initial_tank_cost_included": False,
        "stations_considered": len(deduped),
        "optimization": "Minimum-cost feasible plan using Dijkstra over station and remaining-range states (1-mile fuel increments).",
        "cost_assumption": "Vehicle starts with a full 50-gallon tank. Fuel already in that tank is treated as sunk cost and excluded; costs include purchases made at recommended stops only.",
        "precision_note": "Fuel purchases are optimized in 1-mile range increments (0.1 gallon at 10 MPG).",
    }
