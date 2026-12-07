from rest_framework import serializers

class LocationInputSerializer(serializers.Serializer):
    address = serializers.CharField(max_length=300, allow_blank=False, trim_whitespace=True)

class OptimizeTripRequestSerializer(serializers.Serializer):
    start = LocationInputSerializer()
    finish = LocationInputSerializer()
    corridor_miles = serializers.FloatField(required=False, min_value=1, max_value=50)
