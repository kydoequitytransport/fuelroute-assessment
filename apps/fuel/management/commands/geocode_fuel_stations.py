import time
from collections import defaultdict

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.fuel.models import FuelStation


class Command(BaseCommand):
    help = (
        "Geocode imported OPIS stations with Photon and persist coordinates. "
        "By default, unique city/state pairs are geocoded once and applied to "
        "every station in that city (much faster than one request per station)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=50,
            help="Maximum city/state groups (or stations with --per-station) to attempt (default: 50).",
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=1.1,
            help="Seconds between public Photon requests (default: 1.1).",
        )
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Retry stations with a previous geocoding error.",
        )
        parser.add_argument(
            "--states",
            type=str,
            default="",
            help="Optional comma-separated US state codes, e.g. CA or NY,NJ,PA,DE,MD,VA.",
        )
        parser.add_argument(
            "--per-station",
            action="store_true",
            help="Geocode each station address individually instead of city/state groups.",
        )

    def handle(self, *args, **options):
        qs = FuelStation.objects.filter(
            latitude__isnull=True, longitude__isnull=True
        ).order_by("state", "city", "external_id")
        if not options["retry_failed"]:
            qs = qs.filter(geocode_error="")
        states = [
            value.strip().upper()
            for value in options["states"].split(",")
            if value.strip()
        ]
        if states:
            qs = qs.filter(state__in=states)

        if options["per_station"]:
            self._geocode_per_station(list(qs[: max(0, options["limit"])]), options)
        else:
            self._geocode_by_city(qs, options)

        remaining = FuelStation.objects.filter(
            latitude__isnull=True, longitude__isnull=True
        ).count()
        self.stdout.write(f"Stations still without coordinates: {remaining}")
        self.stdout.write(
            "Photon results are approximate; city-level matches are intended for "
            "corridor filtering. Review before treating recommendations as exact."
        )

    def _session(self):
        session = requests.Session()
        session.headers.update(
            {"User-Agent": "FuelRouteAssessment/1.0 (educational coding assessment)"}
        )
        return session

    def _lookup(self, session, query):
        response = session.get(
            f"{settings.PHOTON_BASE_URL}/api/",
            params={"q": query, "limit": 5, "lang": "en"},
            timeout=(3, 10),
        )
        response.raise_for_status()
        features = response.json().get("features", [])
        match = next(
            (
                feature
                for feature in features
                if (feature.get("properties", {}).get("countrycode") or "").upper()
                == "US"
            ),
            None,
        )
        if not match:
            raise ValueError("No US geocoding match returned")
        lon, lat = match["geometry"]["coordinates"]
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Geocoder returned invalid coordinates")
        return lat, lon

    def _geocode_by_city(self, qs, options):
        grouped = defaultdict(list)
        for station in qs.iterator(chunk_size=1000):
            city = (station.city or "").strip()
            state = (station.state or "").strip().upper()
            if not city or not state:
                station.geocode_error = "Missing city/state for city-level geocode"
                station.save(update_fields=["geocode_error", "updated_at"])
                continue
            grouped[(city, state)].append(station.id)

        groups = list(grouped.items())[: max(0, options["limit"])]
        if not groups:
            self.stdout.write("No ungeocoded stations matched the filter.")
            return

        session = self._session()
        success = failed = stations_updated = 0

        for index, ((city, state), station_ids) in enumerate(groups):
            query = f"{city}, {state}, USA"
            try:
                lat, lon = self._lookup(session, query)
                with transaction.atomic():
                    updated = FuelStation.objects.filter(id__in=station_ids).update(
                        latitude=lat,
                        longitude=lon,
                        geocode_error="",
                    )
                success += 1
                stations_updated += updated
                self.stdout.write(
                    f"[{index + 1}/{len(groups)}] OK {city}, {state} "
                    f"-> {updated} station(s)"
                )
            except (requests.RequestException, ValueError, KeyError) as exc:
                error = str(exc)[:500]
                FuelStation.objects.filter(id__in=station_ids).update(
                    geocode_error=error
                )
                failed += 1
                self.stderr.write(
                    f"[{index + 1}/{len(groups)}] FAILED {city}, {state}: {exc}"
                )
            if index < len(groups) - 1:
                time.sleep(max(0.0, options["delay"]))

        self.stdout.write(
            self.style.SUCCESS(
                "Geocoding batch complete: "
                f"{success} cities succeeded, {failed} failed, "
                f"{stations_updated} stations updated, {len(groups)} cities attempted."
            )
        )

    def _geocode_per_station(self, stations, options):
        success = failed = 0
        session = self._session()
        for index, station in enumerate(stations):
            query = ", ".join(
                part
                for part in [station.address, station.city, station.state, "USA"]
                if part
            )
            try:
                lat, lon = self._lookup(session, query)
                station.latitude = lat
                station.longitude = lon
                station.geocode_error = ""
                station.save(
                    update_fields=["latitude", "longitude", "geocode_error", "updated_at"]
                )
                success += 1
                self.stdout.write(
                    f"[{index + 1}/{len(stations)}] OK {station.external_id}: "
                    f"{station.city}, {station.state}"
                )
            except (requests.RequestException, ValueError, KeyError) as exc:
                station.geocode_error = str(exc)[:500]
                station.save(update_fields=["geocode_error", "updated_at"])
                failed += 1
                self.stderr.write(
                    f"[{index + 1}/{len(stations)}] FAILED {station.external_id}: {exc}"
                )
            if index < len(stations) - 1:
                time.sleep(max(0.0, options["delay"]))

        self.stdout.write(
            self.style.SUCCESS(
                f"Geocoding batch complete: {success} succeeded, {failed} failed, "
                f"{len(stations)} attempted."
            )
        )
