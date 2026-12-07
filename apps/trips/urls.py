from django.urls import path
from .views import HealthView, OptimizeTripView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("trips/optimize/", OptimizeTripView.as_view(), name="optimize-trip"),
]
