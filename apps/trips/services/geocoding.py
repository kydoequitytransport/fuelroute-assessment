import requests
from django.conf import settings
from django.core.cache import cache

class GeocodingError(Exception):
    pass

class PhotonGeocoder:
    """Resolve US addresses via Photon; cache successful address lookups for 24h."""
    def resolve(self, location):
        if "latitude" in location and "longitude" in location:
            # Coordinates are accepted as caller-asserted US coordinates to avoid reverse-geocoding calls.
            return {"latitude": location["latitude"], "longitude": location["longitude"], "label": "Provided coordinates", "cache_hit": True}

        address = location["address"].strip()
        cache_key = "geocode:v1:" + address.casefold()
        cached = cache.get(cache_key)
        if cached:
            return {**cached, "cache_hit": True}
        try:
            response = requests.get(
                f"{settings.PHOTON_BASE_URL}/api/",
                params={"q": address, "limit": 1, "lang": "en"},
                headers={"User-Agent": "FuelRouteAssessment/1.0 (educational coding assessment)"},
                timeout=(2, 5),
            )
            response.raise_for_status()
            features = response.json().get("features", [])
        except (requests.RequestException, ValueError) as exc:
            raise GeocodingError("The address lookup provider is temporarily unavailable.") from exc
        if not features:
            raise GeocodingError(f"No location found for: {address}")

        feature = features[0]
        props = feature.get("properties", {})
        if (props.get("countrycode") or "").upper() != "US":
            raise GeocodingError(f"Location must be within the USA: {address}")
        lon, lat = feature["geometry"]["coordinates"]
        result = {"latitude": lat, "longitude": lon, "label": props.get("name") or address}
        cache.set(cache_key, result, 60 * 60 * 24)
        return {**result, "cache_hit": False}
