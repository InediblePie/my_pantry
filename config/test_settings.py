"""Local SQLite tests; use config.postgres_test_settings for PostgreSQL locking checks."""
import os
os.environ.setdefault("DJANGO_DEBUG", "true")
os.environ["PANTRY_SQLITE"] = "true"
from .settings import *  # noqa: E402,F403
# Fast hashing is confined to isolated tests, never household authentication.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Test responses can render static URLs without running collectstatic first.
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
