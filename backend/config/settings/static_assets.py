"""Collect public Django assets during image build without runtime credentials."""

from .base import *  # noqa: F403

SECRET_KEY = "synthetic-static-assets-build-only-never-a-runtime-secret-000000"
STATIC_ROOT = "/app/staticfiles"
