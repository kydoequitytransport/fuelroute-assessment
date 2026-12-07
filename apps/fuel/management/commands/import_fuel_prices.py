import csv
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.fuel.models import FuelStation


PRICE_QUANTUM = Decimal("0.000001")
READ_PROGRESS_EVERY = 1000
CREATE_BATCH_SIZE = 500
UPDATE_BATCH_SIZE = 200


ALIASES = {
    "external_id": (
        "external_id",
        "station_id",
        "id",
        "opis_id",
        "opis_truckstop_id",
    ),
    "name": ("name", "station_name", "brand", "company", "truckstop_name"),
    "address": ("address", "street", "street_address"),
    "city": ("city", "town"),
    "state": ("state", "state_code", "province"),
    "price_per_gallon": (
        "price_per_gallon",
        "price",
        "regular_price",
        "fuel_price",
        "price_usd",
        "retail_price",
    ),
    "fuel_type": ("fuel_type", "grade", "product"),
}


# Price/identity fields only. Never overwrite latitude/longitude/geocode_error on re-import.
IMPORT_FIELDS = [
    "name",
    "address",
    "city",
    "state",
    "price_per_gallon",
    "fuel_type",
    "source_price_values",
    "source_record_count",
]


def normalize_header(value):
    """Normalize CSV headers so OPIS and generic CSV names both work."""
    return re.sub(r"[^a-z0-9]+", "_", (value or "").strip().lower()).strip("_")


def parse_price(value):
    """Parse a positive USD-per-gallon value and fit the model's 6 decimals."""
    cleaned = str(value or "").replace("$", "").replace(",", "").strip()
    price = Decimal(cleaned)
    if not price.is_finite() or price <= 0:
        raise ValueError("price must be a positive number")
    return price


class Command(BaseCommand):
    help = (
        "Import the assessment OPIS fuel-price CSV efficiently. "
        "Repeated OPIS IDs are grouped and their source prices are preserved."
    )

    def add_arguments(self, parser):
        parser.add_argument("csv_path", type=str)
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Delete all existing fuel stations before importing.",
        )

    def handle(self, *args, **options):
        path = Path(options["csv_path"]).expanduser()
        if not path.is_file():
            raise CommandError(f"CSV file not found: {path}")

        grouped = defaultdict(list)
        invalid_rows = 0
        total_rows = 0

        self.stdout.write(f"Reading CSV: {path}")

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
                reader = csv.DictReader(csv_file)
                if not reader.fieldnames:
                    raise CommandError("CSV has no header row.")

                columns = {
                    normalize_header(field): field for field in reader.fieldnames
                }
                mapping = {}
                for target, aliases in ALIASES.items():
                    for alias in aliases:
                        if alias in columns:
                            mapping[target] = columns[alias]
                            break

                required = {
                    "external_id",
                    "name",
                    "address",
                    "city",
                    "state",
                    "price_per_gallon",
                }
                missing = required.difference(mapping)
                if missing:
                    raise CommandError(
                        "CSV is missing required columns: "
                        + ", ".join(sorted(missing))
                        + f". Found: {', '.join(reader.fieldnames)}"
                    )

                for row_number, row in enumerate(reader, start=2):
                    total_rows += 1
                    try:
                        external_id = str(row.get(mapping["external_id"]) or "").strip()
                        if not external_id:
                            raise ValueError("missing OPIS station ID")

                        price = parse_price(row.get(mapping["price_per_gallon"]))

                        grouped[external_id].append(
                            {
                                "name": (row.get(mapping["name"]) or "").strip(),
                                "address": (row.get(mapping["address"]) or "").strip(),
                                "city": (row.get(mapping["city"]) or "").strip(),
                                "state": (row.get(mapping["state"]) or "").strip().upper(),
                                "price": price,
                            }
                        )
                    except (InvalidOperation, TypeError, ValueError, KeyError):
                        invalid_rows += 1

                    if total_rows % READ_PROGRESS_EVERY == 0:
                        self.stdout.write(
                            f"Read {total_rows:,} rows; "
                            f"{len(grouped):,} unique station IDs found..."
                        )

        except UnicodeDecodeError as exc:
            raise CommandError(
                "Could not decode CSV as UTF-8. Save the file as UTF-8 and retry."
            ) from exc

        if not grouped:
            raise CommandError(
                f"No valid station rows found in {path}. "
                f"Rows read: {total_rows:,}; invalid rows: {invalid_rows:,}."
            )

        self.stdout.write(
            f"CSV parsed: {total_rows:,} rows, {len(grouped):,} unique stations, "
            f"{invalid_rows:,} invalid rows. Preparing database batches..."
        )

        station_objects = []
        for external_id, observations in grouped.items():
            # The assessment CSV has no timestamp or fuel-grade column. We therefore
            # use the lowest listed price per OPIS ID as an explicit assumption,
            # while retaining all distinct original prices for transparency.
            distinct_prices = sorted({item["price"] for item in observations})
            selected_price = min(distinct_prices).quantize(
                PRICE_QUANTUM, rounding=ROUND_HALF_UP
            )
            chosen = observations[0]

            station_objects.append(
                FuelStation(
                    external_id=external_id,
                    name=chosen["name"],
                    address=chosen["address"],
                    city=chosen["city"],
                    state=chosen["state"],
                    price_per_gallon=selected_price,
                    fuel_type="unspecified",
                    source_price_values=[format(price, "f") for price in distinct_prices],
                    source_record_count=len(observations),
                )
            )

        with transaction.atomic():
            if options["replace"]:
                deleted_count, _ = FuelStation.objects.all().delete()
                self.stdout.write(
                    self.style.WARNING(
                        f"--replace enabled: deleted {deleted_count:,} existing records."
                    )
                )
                existing_by_external_id = {}
            else:
                # bulk_update requires primary keys. Load existing rows once and
                # mutate those instances instead of unsaved FuelStation copies.
                existing_by_external_id = {
                    station.external_id: station
                    for station in FuelStation.objects.all().only(
                        "id", "external_id", *IMPORT_FIELDS
                    )
                }

            to_create = []
            to_update = []
            for station in station_objects:
                existing = existing_by_external_id.get(station.external_id)
                if existing is None:
                    to_create.append(station)
                    continue
                for field in IMPORT_FIELDS:
                    setattr(existing, field, getattr(station, field))
                to_update.append(existing)

            created_count = 0
            updated_count = 0

            for start in range(0, len(to_create), CREATE_BATCH_SIZE):
                batch = to_create[start : start + CREATE_BATCH_SIZE]
                FuelStation.objects.bulk_create(batch, batch_size=CREATE_BATCH_SIZE)
                created_count += len(batch)
                self.stdout.write(
                    f"Inserted {created_count:,}/{len(to_create):,} new stations..."
                )

            for start in range(0, len(to_update), UPDATE_BATCH_SIZE):
                batch = to_update[start : start + UPDATE_BATCH_SIZE]
                FuelStation.objects.bulk_update(
                    batch,
                    fields=IMPORT_FIELDS,
                    batch_size=UPDATE_BATCH_SIZE,
                )
                updated_count += len(batch)
                self.stdout.write(
                    f"Updated {updated_count:,}/{len(to_update):,} existing stations..."
                )

        self.stdout.write(
            self.style.SUCCESS(
                "Fuel CSV import completed successfully. "
                f"Rows read: {total_rows:,}; valid unique stations: {len(station_objects):,}; "
                f"created: {created_count:,}; updated: {updated_count:,}; "
                f"invalid rows skipped: {invalid_rows:,}."
            )
        )
        self.stdout.write(
            self.style.WARNING(
                "Pricing assumption: lowest listed Retail Price per OPIS ID is selected. "
                "The CSV contains no price timestamp or fuel-grade column; "
                "all distinct source prices are retained in source_price_values."
            )
        )
        self.stdout.write(
            "Coordinates are not included in the CSV. After import, geocode stations "
            "in small batches, for example: python manage.py geocode_fuel_stations "
            "--states NY,NJ,PA,DE,MD,VA --limit 50"
        )
