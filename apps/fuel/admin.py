from django.contrib import admin
from .models import FuelStation

@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "state", "price_per_gallon", "fuel_type", "updated_at")
    search_fields = ("name", "city", "state", "address", "external_id")
    list_filter = ("state", "fuel_type")
