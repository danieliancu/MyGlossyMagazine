import os
import secrets
from pathlib import Path
from urllib.parse import unquote, urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_float(name, default=None):
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else default


def env_path(name, default):
    raw = os.environ.get(name, "").strip()
    return (BASE_DIR / raw).resolve() if raw else BASE_DIR / default


IMPORT_ROOT = env_path("IMPORT_ROOT", "data/input")
WORKING_DIR = env_path("WORKING_DIR", "data/working")
OUTPUT_DIR = env_path("OUTPUT_DIR", "data/output")
UPLOAD_ROOT = env_path("UPLOAD_ROOT", "data/uploads")
PRODUCTS_FILE = BASE_DIR / "config" / "products.json"
SOURCES_FILE = BASE_DIR / "config" / "sources.json"
LANGUAGES_FILE = BASE_DIR / "config" / "languages.json"
TEMPLATE_LIBRARY = BASE_DIR / "editorial_templates"
FONT_DIR = BASE_DIR / "static" / "fonts"
for _folder in (IMPORT_ROOT, WORKING_DIR, OUTPUT_DIR, UPLOAD_ROOT):
    _folder.mkdir(parents=True, exist_ok=True)


def _secret_key():
    if os.environ.get("DJANGO_SECRET_KEY"):
        return os.environ["DJANGO_SECRET_KEY"]
    path = WORKING_DIR / "secret_key"
    try:
        with open(path, "x", encoding="ascii") as handle:
            handle.write(secrets.token_urlsafe(50))
    except FileExistsError:
        pass
    return path.read_text("ascii")


SECRET_KEY = _secret_key()
DEBUG = os.environ.get("DEBUG", "1") == "1"
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "apps.access",
    "apps.analysis",
    "apps.library",
    "apps.jobs",
    "apps.magazines",
]
MIDDLEWARE = [
    "apps.access.middleware.BodyLimit",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "apps.magazines.sources.site",
    ]},
}]

_db = urlparse(os.environ.get("DATABASE_URL", ""))
if _db.scheme.startswith("postgres"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _db.path.lstrip("/"), "USER": unquote(_db.username or ""),
        "PASSWORD": unquote(_db.password or ""), "HOST": _db.hostname or "", "PORT": _db.port or "",
    }}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": WORKING_DIR / "studio.sqlite3",
        "TEST": {"NAME": str(WORKING_DIR / "test.sqlite3")},    # a file, so that tests can use real threads
        "OPTIONS": {
            "timeout": 20,
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        },
    }}

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
USE_TZ = True
TIME_ZONE = "Europe/Bucharest"
LANGUAGE_CODE = "en-gb"
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000

LOGIN_URL = "sign_in"
AUTH_PASSWORD_VALIDATORS = [{"NAME": f"django.contrib.auth.password_validation.{n}"}
                            for n in ("MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")]
# Cookies on 127.0.0.1 are shared by every port, so another Django app there would sign visitors out.
SESSION_COOKIE_NAME = os.environ.get("COOKIE_PREFIX", "glossy") + "_session"
CSRF_COOKIE_NAME = os.environ.get("COOKIE_PREFIX", "glossy") + "_csrf"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG

PPI_TARGET = env_float("PPI_TARGET", 300)      # recommended for print
PPI_SERIOUS = env_float("PPI_SERIOUS", 200)    # visibly soft below this
PPI_EMBED_MAX = env_float("PPI_EMBED_MAX", 450)

# --- Photographs
MAX_PHOTO_BYTES = int(env_float("MAX_PHOTO_MB", 25) * 2**20)
MAX_PHOTO_PIXELS = int(env_float("MAX_PHOTO_MEGAPIXELS", 120) * 1_000_000)
MIN_PHOTO_PIXELS = 400                          # shortest side
LOCAL_FOLDERS = os.environ.get("LOCAL_FOLDERS", "1") == "1"   # turn off when others can reach the application

# --- AI. Without a key everything works from local measurements, and the pages say so.
AI = {
    "provider": os.environ.get("AI_PROVIDER", "openai" if os.environ.get("OPENAI_API_KEY") else "off"),
    "api_key": os.environ.get("OPENAI_API_KEY", ""),
    "model": os.environ.get("AI_MODEL") or "gpt-5.4-nano",
    "reasoning": os.environ.get("AI_REASONING", "none"),              # for looking at photographs
    "reasoning_text": os.environ.get("AI_REASONING_TEXT", "low"),     # for writing: more coherent, and no dearer
    "price_input": env_float("AI_PRICE_INPUT", 0.20),     # USD per million tokens, for the model above
    "price_output": env_float("AI_PRICE_OUTPUT", 1.25),
    "image_px": 1024,
    "attempts": 2,
    "workers": int(env_float("AI_WORKERS", 4)),
}
AI_BUDGET = {   # USD
    "free_daily": env_float("AI_BUDGET_FREE_DAILY", 2),
    "paid_daily": env_float("AI_BUDGET_PAID_DAILY", 5),
    "total": env_float("AI_BUDGET_TOTAL", 20),
    "per_magazine": env_float("AI_BUDGET_PER_MAGAZINE", 1),
}

# --- Abuse. Requests per hour: (one session, one network address)
RATE_LIMITS = {"create": (10, 40), "upload": (400, 1600), "build": (60, 240), "rewrite": (60, 240),
               "account": (20, 60)}
CHALLENGE_AT = 0.5        # share of a limit above which a human check is asked for
CHALLENGE_BITS = 14
FREE_PROJECT_DAYS = env_float("FREE_PROJECT_DAYS", 14)
SIMULATED_PAYMENTS = os.environ.get("SIMULATED_PAYMENTS", "1" if DEBUG else "0") == "1"

JOB_STALE_SECONDS = 60
