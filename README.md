# Fuel Route Optimizer API

A Django REST API for US road-trip routing and cost-aware fuel-stop planning.

## What it does

- Accepts US start and finish addresses.
- Geocodes both addresses with Photon and requests one driving route from OSRM.
- Returns route distance, duration, GeoJSON LineString geometry, and an OpenStreetMap directions link.
- Projects imported fuel stations onto the route corridor and recommends a feasible, low-cost refueling plan.
- Enforces a 500-mile maximum range and 10 MPG (50-gallon full tank).
- Returns fuel consumed and estimated spend at recommended stops.
- Uses Django ORM with SQLite locally or PostgreSQL/Supabase via `DATABASE_URL`.

## Supplied assessment fuel-price file

The included `data/fuel_prices.csv` is the supplied OPIS dataset (8,151 rows; 6,738 unique OPIS Truckstop IDs). Its columns are `OPIS Truckstop ID`, `Truckstop Name`, `Address`, `City`, `State`, `Rack ID`, and `Retail Price`. It does not contain latitude/longitude, ZIP code, fuel grade, or a price timestamp.

The importer groups rows by OPIS ID, preserves the distinct source prices in `source_price_values`, and uses the lowest listed price per station as an explicit optimization assumption. This is not proof that the value is the latest price or a particular fuel grade.

After importing, geocode stations in controlled batches with Photon. Coordinates are saved in the database, so successful stations are not geocoded again. Photon matches for highway exits/intersections can be approximate and should be reviewed. Do not send thousands of requests rapidly to a public geocoder.

## Requirements

- Python 3.12+
- macOS/Linux shell (or run the equivalent commands manually on Windows)
- Internet access for Photon and OSRM

Django is pinned to 6.1.4, the latest stable release verified on 6 December 2026. Django REST Framework is pinned to 3.18.1, which lists Django 6.1 compatibility.

## One-command local setup

```bash
chmod +x run.sh
./run.sh
```

The script creates `.venv`, installs dependencies, checks Django, applies migrations, imports the included OPIS CSV, and starts the server at `http://127.0.0.1:8000`. It does not automatically geocode thousands of stations.

The included `.env` defaults to SQLite. It is ignored by Git. Change `DJANGO_SECRET_KEY` before deploying anywhere public.

## Import and geocode the supplied dataset

The supplied CSV is already included at `data/fuel_prices.csv`. `./run.sh` imports it automatically. To re-import manually:

```bash
source .venv/bin/activate
python manage.py import_fuel_prices data/fuel_prices.csv
```

The importer groups by `OPIS Truckstop ID`; it retains distinct listed prices and chooses the lowest listed price for optimization because no timestamp or fuel grade is provided.

The source CSV has no coordinates. Geocode in small, rate-limited batches. By default the command geocodes unique **city/state** pairs once and applies those coordinates to every station in that city (default 50 cities, 1.1 seconds between requests):

```bash
python manage.py geocode_fuel_stations --states CA --limit 50
python manage.py geocode_fuel_stations --states NY,NJ,PA,DE,MD,VA --limit 80
```

Use `--states NY,NJ,PA,DE,MD,VA` for a New York-to-Washington demo, or `--states CA` for a California demo. Repeat until enough stations are geocoded for your demo. Successful coordinates persist in the database and are not requested again. Failed matches are recorded; retry them with `--retry-failed`. Use `--per-station` only if you need address-level lookups (much slower). Public Photon is not a guaranteed bulk geocoding service; city-level matches are approximate and intended for corridor filtering.

## API

### Health

`GET /api/v1/health/`

### Optimize a trip

`POST /api/v1/trips/optimize/`

Header: `Content-Type: application/json`

Request:

```json
{
  "start": { "address": "New York, NY, USA" },
  "finish": { "address": "Washington, DC, USA" }
}
```

Optional `corridor_miles` (1–50, default 20) changes how far from the route a station can be and still be considered.

The endpoint returns `route.geometry` as GeoJSON. A frontend can render it with Leaflet, MapLibre, or another map renderer. `route.map_url` opens an OpenStreetMap directions page.

## Optimization approach

The optimizer maps each station to its closest point on the route and discards stations outside the configured corridor. It treats qualifying stations as on-route stops; station access detour mileage is not added. It then runs Dijkstra's shortest-path algorithm over `(route node, remaining range)` states. Driving to the next station consumes range; buying one mile of range at a station incurs `price_per_gallon / MPG`. This considers both station price and whether the next stop is reachable, rather than greedily selecting the cheapest nearby station.

Fuel state is discretized in 1-mile range increments (0.1 gallon at 10 MPG). This keeps the search bounded and deterministic while making the estimate sufficiently fine-grained for this assessment. For larger datasets, add a spatial index/PostGIS and query only stations inside a route corridor before optimization.

### Explicit accounting assumption

The vehicle starts with a full 50-gallon tank (500-mile range). Fuel already in that starting tank is treated as sunk cost and is excluded from `estimated_refueling_cost_usd`; the returned cost is the amount purchased at recommended stops after departure. The API separately reports total trip fuel consumption. If the assessment expects the initial tank purchase to be included, the dataset must contain a usable starting-area station and the business rule must be changed to charge that initial fill.

## External API call budget

- Up to 2 Photon geocoding calls (one per address); successful address results are cached in-process for 24 hours.
- 1 OSRM route call, requesting full GeoJSON geometry in the same response; identical origin/destination pairs are cached in-process for 6 hours.
- 0 additional map/routing calls for station selection or optimization.
- Supplying a cached address can reduce geocoding calls; no geocoding is done during the optimization step itself.

Photon and the OSRM public demo are community services, not production SLAs. OSRM's public demo guidance says to keep usage at or below 1 request/second; the API therefore defaults to a 1/second anonymous-client throttle. Photon asks users to keep public-demo usage reasonable. Respect attribution requirements and fair-use limits. For a public production service, self-host OSRM/Photon or use a provider with an explicit service agreement. The OSRM demo server can be withdrawn and has no quality guarantee.

## Supabase / PostgreSQL setup

The app does not need Supabase Auth or the Supabase REST API. It uses Django ORM directly against Supabase Postgres.

1. Create a Supabase project.
2. In the Supabase Dashboard choose **Connect** and copy a PostgreSQL connection string. For a persistent Django process, use the direct connection when your network supports it, or the session pooler where needed.
3. Put it in `.env` as `DATABASE_URL`. URL-encode special characters in the database password.
4. Keep SSL enabled; the settings enforce `ssl_require=True` for a configured database URL.
5. Run `python manage.py migrate`.

Example (replace all placeholders; do not commit credentials):

```dotenv
DATABASE_URL=postgresql://postgres.[project-ref]:[YOUR-PASSWORD]@aws-0-[region].pooler.supabase.com:5432/postgres
```

Leave `DATABASE_URL` blank for local SQLite. The `.env` file is excluded from Git.

## Error behavior

- `400`: invalid request body.
- `422`: address not found/outside USA, or no feasible refueling path with the available station dataset.
- `502`: geocoding or routing provider unavailable.
- `500`: unexpected server error (details are logged server-side, not exposed to clients).

## Tests

```bash
source .venv/bin/activate
python manage.py test
```

## Suggested Postman demo (under 5 minutes)

1. `GET http://127.0.0.1:8000/api/v1/health/`
2. `POST http://127.0.0.1:8000/api/v1/trips/optimize/` with the sample JSON.
3. Show `route.geometry`, `fuel.stops`, total miles/gallons, and estimated refueling cost.
4. Briefly explain the service separation: geocoder, router, route projection, Dijkstra optimizer, CSV importer.
5. Show `.env` has optional `DATABASE_URL` and explain local SQLite vs Supabase Postgres.

For a meaningful demo, import the real fuel-price dataset first. Only stations with saved coordinates can participate in route optimization. Geocode a representative batch before the demo; routes may fail to find a feasible refueling plan if there are too few geocoded stations.

## GitHub handoff checklist

- Do not commit `.env`, database files, virtualenv, or secrets.
- Include the actual fuel-price CSV only if the assessment permits redistribution.
- Include the Loom URL in the GitHub README or submission message.
- State that the supplied attachment was empty and ask the recruiter for the correct fuel-price dataset if they intended a different file.
