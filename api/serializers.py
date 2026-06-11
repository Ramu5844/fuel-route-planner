"""
serializers.py
--------------
Input validation for the /api/route/ endpoint.
"""

from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(
        max_length=200,
        help_text="Starting location, e.g. 'Dallas, TX'",
    )
    end = serializers.CharField(
        max_length=200,
        help_text="Destination location, e.g. 'Los Angeles, CA'",
    )

    def validate_start(self, value):
        if len(value.strip()) < 3:
            raise serializers.ValidationError("Start location is too short.")
        return value.strip()

    def validate_end(self, value):
        if len(value.strip()) < 3:
            raise serializers.ValidationError("End location is too short.")
        return value.strip()

    def validate(self, data):
        if data['start'].lower() == data['end'].lower():
            raise serializers.ValidationError(
                "Start and end locations must be different."
            )
        return data