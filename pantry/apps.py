"""Register the pantry application and its default primary-key type with Django."""
from django.apps import AppConfig


class PantryConfig(AppConfig):
    """Tell Django the application package name and automatic primary-key type."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'pantry'
