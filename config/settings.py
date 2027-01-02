import os
import secrets
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured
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
ORDERS_DIR = env_path("ORDERS_DIR", "data/orders")            # the two print files of every printed order
for _folder in (IMPORT_ROOT, WORKING_DIR, OUTPUT_DIR, UPLOAD_ROOT, ORDERS_DIR):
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
# Seconds the parts of the first page that are the same for everyone are kept ready made; 0 while developing: a change shows at once.
KEPT_PAGE_SECONDS = int(os.environ.get("KEPT_PAGE_SECONDS", "0" if DEBUG else "60"))
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "admin.localhost"]
# In development the site can be shown to someone else through an ngrok tunnel.
TUNNELS = [".ngrok-free.app", ".ngrok-free.dev", ".ngrok.app", ".ngrok.dev"] if DEBUG else []
ALLOWED_HOSTS += TUNNELS
# Where the site stands online, e.g. https://www.example.com: the address given to search engines and shared links.
PUBLIC_SITE_URL = os.environ.get("PUBLIC_SITE_URL", "").rstrip("/")
PASSWORD_RESET_TIMEOUT = 3 * 3600          # a link for a new password works for three hours
CSRF_TRUSTED_ORIGINS = [f"https://*{domain}" for domain in TUNNELS]
# The administration answers only on a host of its own, e.g. admin.localhost:8010 here and admin.<domain> online.
ADMIN_HOST_PREFIX = os.environ.get("ADMIN_HOST_PREFIX", "admin.")
_public = urlparse(PUBLIC_SITE_URL)
if PUBLIC_SITE_URL and not (_public.scheme in ("http", "https") and _public.hostname):
    raise ImproperlyConfigured("PUBLIC_SITE_URL must be a whole address, e.g. https://www.example.com")
if PUBLIC_SITE_URL:
    for _host in (_public.hostname, ADMIN_HOST_PREFIX + _public.hostname.removeprefix("www.")):
        ALLOWED_HOSTS.append(_host)
        CSRF_TRUSTED_ORIGINS.append(f"{_public.scheme}://{_host}{f':{_public.port}' if _public.port else ''}")

INSTALLED_APPS = [
    "unfold",                                        # the admin's look, as on the Target Zero staff admin
    "unfold.contrib.filters",
    "unfold.contrib.forms",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django.forms",                                  # its own field templates, for FORM_RENDERER
    "apps.access",
    "apps.analysis",
    "apps.library",
    "apps.jobs",
    "apps.magazines",
    "apps.orders",
    "apps.marketing",
    "apps.newsroom",
]
MIDDLEWARE = [
    "apps.access.middleware.BodyLimit",
    "apps.access.middleware.AdminHost",
    "apps.access.assets.Assets",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.marketing.sources.Attribution",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
# Online the site stands behind the proxy of Coolify, which ends HTTPS and passes the visitor on: it says which address and
# that it was HTTPS. Turn on only there, as anyone could send these headers to a site that is reached directly.
BEHIND_PROXY = os.environ.get("BEHIND_PROXY", "0") == "1"
if BEHIND_PROXY:
    MIDDLEWARE.insert(0, "apps.access.middleware.ClientAddress")
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if not DEBUG:       # errors in the log of the server, which Coolify shows; here Django writes them on the console itself
    LOGGING = {"version": 1, "disable_existing_loggers": False,
               "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
               "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
               "root": {"handlers": ["console"], "level": "WARNING"}}
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"      # here too (runserver) the first page is asked for before anyone else does
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,                                # the admin brings its own templates
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "apps.magazines.sources.site",
        "apps.marketing.views.context",
        "apps.access.views.account_context",
    ]},
}]
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"      # so templates/unfold/widgets can replace a field of the admin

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
        "TEST": {"NAME": str(WORKING_DIR / f"{os.environ.get('TEST_DB', 'test')}.sqlite3")},    # a file, so that tests can use real threads; TEST_DB: another name for each run at once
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
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "apps.access.assets.VersionedStorage"}}
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000

LOGIN_URL = "sign_in"
AUTH_PASSWORD_VALIDATORS = [{"NAME": f"django.contrib.auth.password_validation.{n}"}
                            for n in ("MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")]
# Cookies on 127.0.0.1 are shared by every port, so another Django app there would sign visitors out.
SESSION_COOKIE_NAME = os.environ.get("COOKIE_PREFIX", "glossy") + "_session"
CSRF_COOKIE_NAME = os.environ.get("COOKIE_PREFIX", "glossy") + "_csrf"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30          # for accounts, set when signing in
SESSION_EXPIRE_AT_BROWSER_CLOSE = True          # for everyone else
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG

PPI_TARGET = env_float("PPI_TARGET", 200)      # recommended for print: no visible difference from 300 at reading distance
PPI_SERIOUS = env_float("PPI_SERIOUS", 150)    # visibly soft below this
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
    "model": os.environ.get("AI_MODEL") or "gpt-6-luna",
    "reasoning": os.environ.get("AI_REASONING", "none"),              # for looking at photographs
    "reasoning_text": os.environ.get("AI_REASONING_TEXT", "low"),     # for writing: "medium" missed fewer texts but wrote colder, like an inventory (Christmas Vibes3)
    "price_input": env_float("AI_PRICE_INPUT", 0.10),     # USD per million tokens, for the model above
    "price_output": env_float("AI_PRICE_OUTPUT", 0.50),
    "price_cached": env_float("AI_PRICE_CACHED", 0.01),   # input the service kept from an earlier request (prompt caching)
    "image_px": int(env_float("AI_IMAGE_PX", 640)),               # longest side of the copy the AI sees
    "image_px_retry": int(env_float("AI_IMAGE_PX_RETRY", 1024)),  # once more, for small faces and groups
    "attempts": 2,
    "workers": int(env_float("AI_WORKERS", 4)),
    # ways of writing better with the same model, each on or off: compared on one magazine, examples and the shorter rules
    # cost little; the Line Editor doubles the cost of the writing for a small gain
    "native_examples": os.environ.get("AI_NATIVE_EXAMPLES", "1") == "1",   # flat-and-better examples in the magazine's language
    "lean": os.environ.get("AI_LEAN_PROMPT", "0") == "1",                  # the editor's rules, shorter
    "one_author": os.environ.get("AI_ONE_AUTHOR", "0") == "1",             # every magazine by one author and one reader (magazines/author.py); off: only those marked
    "line_edit": os.environ.get("AI_LINE_EDIT", "0") == "1",               # one more small call: the flat sentences rewritten
}
# Only for the comparison in `manage.py compare_ai`; never the default.
QWEN = {
    "api_key": os.environ.get("QWEN_API_KEY", ""),
    "base_url": os.environ.get("QWEN_BASE_URL") or "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    "model": os.environ.get("QWEN_MODEL") or "qwen3.7-flash",
}
AI_BUDGET = {   # USD
    "free_daily": env_float("AI_BUDGET_FREE_DAILY", 2),
    "paid_daily": env_float("AI_BUDGET_PAID_DAILY", 5),
    "per_magazine": env_float("AI_BUDGET_PER_MAGAZINE", 1),
    "newsroom_target": env_float("AI_NEWSROOM_TARGET", 0.0267),  # dollars (£0.020 at USD_TO_GBP 0.75): a magazine above it is shown in admin; nothing is stopped
}

# --- Abuse. Requests per hour: (one session, one network address)
RATE_LIMITS = {"create": (10, 40), "upload": (400, 1600), "build": (60, 240), "rewrite": (60, 240),
               "account": (20, 60)}
MISSED_SEARCHES_PER_HOUR = 30      # from one address; more are not written down
MISSED_SEARCH_DAYS = 180           # a search without an answer is forgotten when nobody repeats it
CHALLENGE_AT = 0.5        # share of a limit above which a human check is asked for
CHALLENGE_BITS = 14
# --- How long magazines are kept that were uploaded and never unlocked. Unlocked ones and folders are never deleted.
GUEST_PROJECT_HOURS = env_float("GUEST_PROJECT_HOURS", 24)          # without an account: since it was last used
ACCOUNT_PROJECT_MONTHS = env_float("ACCOUNT_PROJECT_MONTHS", 6)     # with an account: since it was last changed
DELETE_WARNING_DAYS = 30                                            # the email goes out this long before
FREE_PROJECT_DAYS = env_float("FREE_PROJECT_DAYS", 14)              # page previews, and guests' magazines from before December 2026

# --- Email: the warning above and the news about an order. Until it is set up, nothing is sent and no magazine of an account is
# deleted. With a key for Resend it goes through Resend, otherwise through the SMTP server.
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
if RESEND_API_KEY:
    EMAIL_BACKEND = "apps.orders.resend.Backend"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "").strip()
EMAIL_PORT = int(env_float("EMAIL_PORT", 587))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_SSL = EMAIL_PORT == 465
EMAIL_USE_TLS = not EMAIL_USE_SSL and os.environ.get("EMAIL_USE_TLS", "1") == "1"
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = os.environ.get("EMAIL_FROM", "").strip() or EMAIL_HOST_USER
EMAIL_READY = bool((EMAIL_HOST or RESEND_API_KEY) and DEFAULT_FROM_EMAIL and PUBLIC_SITE_URL)      # the email links to the site

SIMULATED_PAYMENTS = os.environ.get("SIMULATED_PAYMENTS", "1" if DEBUG else "0") == "1"

# --- Paying and printing. What is missing stops only what needs it; the admin lists it under Printing, Set-up.


def env_int(name):
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else None


PRINT_LIVE = os.environ.get("PRINT_LIVE", "0") == "1"      # without it live Stripe keys are refused and no order reaches the printer
STRIPE = {
    "key": os.environ.get("STRIPE_SECRET_KEY", "").strip(),
    "webhook_secret": os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip(),
    "fee_percent": os.environ.get("STRIPE_FEE_PERCENT", "").strip(),          # of your own contract, only to reckon the margin before paying
    "fee_fixed_pence": env_int("STRIPE_FEE_FIXED_PENCE"),
}
BOOKVAULT = {
    "key": os.environ.get("BOOKVAULT_API_KEY", "").strip(),
    "url": os.environ.get("BOOKVAULT_API_URL", "").strip().rstrip("/") or "https://api.bookvault.app",
    "webhook_secrets": [s.strip() for s in os.environ.get("BOOKVAULT_WEBHOOK_SECRETS", "").split(",") if s.strip()],      # one for each kind of message
    "timeout": env_float("BOOKVAULT_TIMEOUT", 30),
}
BOOKVAULT["provider"] = "bookvault" if BOOKVAULT["key"] else "simulated" if DEBUG and SIMULATED_PAYMENTS else "off"
PRINT_VAT_PERCENT = os.environ.get("PRINT_VAT_PERCENT", "").strip()               # VAT inside our own price; 0 when there is none
PRINT_COST_VAT_PERCENT = os.environ.get("PRINT_COST_VAT_PERCENT", "").strip()     # VAT on the printer's bill that we cannot claim back
PRINT_MIN_MARGIN_PENCE = env_int("PRINT_MIN_MARGIN_PENCE")                        # no order below it
PRINT_COUNTRIES = {"GB"}                                                          # the Channel Islands and the Isle of Man are not part of it
PRINT_QUOTE_MINUTES = env_float("PRINT_QUOTE_MINUTES", 30)                        # an older offer of the printer is asked for again
PRINT_POLL_MINUTES = env_float("PRINT_POLL_MINUTES", 60)                          # how often we look ourselves, besides the printer's messages
PRINT_LINK_DAYS = env_float("PRINT_LINK_DAYS", 14)                                # how long the printer can fetch the files
PRINT_FILE_DAYS = env_float("PRINT_FILE_DAYS", 90)                                # after shipping they are kept this long, for a reprint

JOB_STALE_SECONDS = 60


# The AI is billed in dollars; the admin shows pounds at this rate.
USD_TO_GBP = env_float("USD_TO_GBP", 0.75)

# --- Admin theme (django-unfold): the same look as the Target Zero staff admin -----------------------------------------
from django.templatetags.static import static as _static  # noqa: E402
from django.urls import reverse_lazy as _url  # noqa: E402

UNFOLD = {
    "SITE_TITLE": "Chique Magazine admin",
    "SITE_HEADER": "Chique Magazine",
    "SITE_SUBHEADER": "Admin",
    "SITE_URL": os.environ.get("PUBLIC_SITE_URL", "http://127.0.0.1:8010/"),
    "SITE_SYMBOL": "auto_stories",
    "SHOW_HISTORY": True,
    "BORDER_RADIUS": "4px",
    "STYLES": [lambda request: _static("css/admin/theme.css"), lambda request: _static("css/admin/dashboard.css"),
               lambda request: _static("css/admin/show.css")],
    "ENVIRONMENT": "apps.access.admin_theme.environment",
    "DASHBOARD_CALLBACK": "apps.access.dashboard.dashboard_callback",
    "COLORS": {
        "base": {
            "50": "#f5f7fb", "100": "#eef1f6", "200": "#dee2e6", "300": "#ced4da", "400": "#adb5bd",
            "500": "#6c757d", "600": "#495057", "700": "#343a40", "800": "#262b31", "900": "#212529", "950": "#15181c",
        },
        "primary": {
            "50": "#eef4fc", "100": "#dbe7f8", "200": "#c0d5f3", "300": "#93b8ea", "400": "#5f95e1",
            "500": "#3f7fdc", "600": "#2d6fd9", "700": "#2559b3", "800": "#22498f", "900": "#213f73", "950": "#182847",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {"items": [{"title": "Dashboard", "icon": "space_dashboard", "link": _url("admin:index")}]},
            {"title": "Magazines", "icon": "auto_stories", "separator": True, "collapsible": True, "items": [
                {"title": "Magazines", "icon": "menu_book", "link": _url("admin:magazines_issue_changelist"),
                 "active": lambda request: request.path.startswith("/magazines/issue/") and not request.path.startswith("/magazines/issue/styles/")},
                {"title": "Pages", "icon": "description", "link": _url("admin:magazines_unit_changelist")},
                {"title": "Photos", "icon": "photo_library", "link": _url("admin:library_photo_changelist")},
                {"title": "Versions", "icon": "history", "link": _url("admin:magazines_revision_changelist")},
                {"title": "Styles", "icon": "text_fields", "link": _url("admin:magazines_styles")},
                {"title": "Searches without an answer", "icon": "search_off", "link": _url("admin:magazines_missedsearch_changelist")},
            ]},
            {"title": "Printing", "icon": "print", "separator": True, "collapsible": True, "items": [
                {"title": "Set-up", "icon": "checklist", "link": _url("admin:orders_printrates_changelist")},
                {"title": "Printed orders", "icon": "orders", "link": _url("admin:orders_order_changelist")},
                {"title": "Customer reports", "icon": "report", "link": _url("admin:orders_report_changelist")},
                {"title": "Invoices", "icon": "description", "link": _url("admin:orders_invoice_changelist")},
                {"title": "Editions for print", "icon": "tune", "link": _url("admin:orders_printsetup_changelist")},
                {"title": "Countries for print", "icon": "public", "link": _url("admin:magazines_country_changelist")},
                {"title": "PDFs for customers", "icon": "picture_as_pdf", "link": _url("admin:magazines_export_changelist")},
                {"title": "Emails to customers", "icon": "mail", "link": _url("admin:orders_mail_changelist")},
                {"title": "Messages received", "icon": "webhook", "link": _url("admin:orders_hook_changelist")},
            ]},
            {"title": "Marketing", "icon": "campaign", "separator": True, "collapsible": True, "items": [
                {"title": "Sources", "icon": "insights", "link": _url("admin:marketing_visit_changelist")},
                {"title": "Campaigns", "icon": "flag", "link": _url("admin:marketing_campaign_changelist")},
                {"title": "Discount codes", "icon": "sell", "link": _url("admin:marketing_discount_changelist")},
                {"title": "Services & keys", "icon": "key", "link": _url("admin:marketing_marketingsettings_changelist")},
            ]},
            {"title": "AI", "icon": "psychology", "separator": True, "collapsible": True, "items": [
                {"title": "Newsroom", "icon": "groups", "link": _url("admin:newsroom_checkpoint_changelist")},
                {"title": "AI costs", "icon": "payments", "link": _url("admin:access_aicost_changelist")},
                {"title": "Photo analyses", "icon": "image_search", "link": _url("admin:analysis_photoanalysis_changelist")},
                {"title": "Jobs", "icon": "pending_actions", "link": _url("admin:jobs_job_changelist")},
            ]},
            {"title": "Access", "icon": "lock", "separator": True, "collapsible": True, "items": [
                {"title": "Payments", "icon": "credit_card", "link": _url("admin:access_payment_changelist")},
                {"title": "Request limits", "icon": "speed", "link": _url("admin:access_ratehit_changelist")},
                {"title": "Users", "icon": "person", "link": _url("admin:auth_user_changelist"),
                 "permission": lambda request: request.user.is_superuser},
                {"title": "Groups", "icon": "group", "link": _url("admin:auth_group_changelist"),
                 "permission": lambda request: request.user.is_superuser},
            ]},
        ],
    },
}
