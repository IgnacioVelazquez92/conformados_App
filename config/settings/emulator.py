"""Demo individual efimera: mismo API, SQLite/storage en memoria y ERP simulado."""
from .test import *  # noqa: F403

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
ROOT_URLCONF = "tools.emulator_urls"
TEMPLATES[0]["DIRS"] = [*TEMPLATES[0]["DIRS"], BASE_DIR / "tools" / "templates"]  # noqa: F405
