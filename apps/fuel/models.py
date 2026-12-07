from django.db import models


class FuelStation(models.Model):
    external_id = models.CharField(max_length=128, unique=True)
    name = models.CharField(max_length=255, blank=True)
    address = models.CharField(max_length=500, blank=True)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=80, blank=True)
    # The recruiter CSV has no coordinates; these are populated by the geocoding command.
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    price_per_gallon = models.DecimalField(max_digits=10, decimal_places=6)
    fuel_type = models.CharField(max_length=40, default="unspecified")
    # Preserve duplicate source observations instead of silently discarding them.
    source_price_values = models.JSONField(default=list, blank=True)
    source_record_count = models.PositiveIntegerField(default=1)
    geocode_error = models.CharField(max_length=500, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["latitude", "longitude"]),
            models.Index(fields=["price_per_gallon"]),
            models.Index(fields=["state", "city"]),
        ]
        ordering = ["price_per_gallon"]

    def __str__(self):
        return f"{self.name or self.external_id} (${self.price_per_gallon}/gal)"
