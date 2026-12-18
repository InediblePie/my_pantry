"""Tests against an isolated PostgreSQL database, without collected static assets."""
from .settings import *  # noqa: F403

# Fast hashing is confined to isolated tests, never household authentication.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Each worker thread must release its test connection so Django can remove the test database.
DATABASES["default"]["CONN_MAX_AGE"] = 0  # noqa: F405
# Test responses can render static URLs without running collectstatic first.
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
