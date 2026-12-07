#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required. Install Python 3.12 or newer." >&2
  exit 1
fi
PYTHON_VERSION="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,12) else 1)'; then
  echo "ERROR: Python 3.12+ is required (found $PYTHON_VERSION)." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example. Review it before deployment."
fi

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python manage.py check
python manage.py migrate

if [[ -f data/fuel_prices.csv ]]; then
  python manage.py import_fuel_prices data/fuel_prices.csv
else
  echo "No data/fuel_prices.csv found; fuel-station table is empty."
  echo "Place the recruiter OPIS CSV at data/fuel_prices.csv and run the importer manually."
fi

echo
echo "If stations have not been geocoded, run: python manage.py geocode_fuel_stations --limit 50"
echo "Starting API at http://127.0.0.1:8000"
exec python manage.py runserver 127.0.0.1:8000
