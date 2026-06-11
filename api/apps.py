from django.apps import AppConfig
 
class ApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api'
 
    def ready(self):
        # Pre-load fuel stations into memory at startup for fast first request
        from .services.fuel_loader import load_fuel_stations
        load_fuel_stations()