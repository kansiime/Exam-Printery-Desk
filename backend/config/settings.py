"""Django settings for Exam Printery Desk.

Every deployment-specific value comes from an environment variable so the same
code runs locally, in CI and in production (see ../.env.example).
"""
import os
from pathlib import Path

from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env("DJANGO_SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("Set DJANGO_SECRET_KEY (or DJANGO_DEBUG=1 for local development).")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:3000")
if env("RENDER_EXTERNAL_HOSTNAME"):  # set automatically by Render
    ALLOWED_HOSTS.append(env("RENDER_EXTERNAL_HOSTNAME"))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "simple_history",
    "accounts",
    "printery",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.sessions.SessionGuardMiddleware",
    "printery.branching.BranchMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

def database_from_url(url):
    """postgresql://user:pass@host:port/name?sslmode=require (Neon, Render and most hosts).

    Query options such as sslmode and channel_binding are passed to the driver.
    Neon's pooled address ("-pooler" in the host) runs PgBouncer in transaction
    mode, which can't keep server-side cursors open between queries.
    """
    from urllib.parse import parse_qsl, unquote, urlparse
    u = urlparse(url)
    db = {"NAME": unquote(u.path.lstrip("/")), "USER": unquote(u.username or ""), "PASSWORD": unquote(u.password or ""),
          "HOST": u.hostname or "", "PORT": str(u.port or 5432)}
    options = dict(parse_qsl(u.query))
    if options:
        db["OPTIONS"] = options
    if "-pooler" in db["HOST"]:
        db["DISABLE_SERVER_SIDE_CURSORS"] = True
    return db


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "printery"),
        "USER": env("POSTGRES_USER", "printery"),
        "PASSWORD": env("POSTGRES_PASSWORD", "printery"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,  # reconnect cleanly after Neon pauses an idle database
    }
}
if env("DATABASE_URL"):
    DATABASES["default"].update(database_from_url(env("DATABASE_URL")))

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Kampala"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
# Photos go in the database so they survive deploys (a Render service's own disk is wiped on every deploy).
# Photos saved on disk before this change are still served from MEDIA_ROOT while they exist.
STORAGES = {
    "default": {"BACKEND": "printery.db_storage.DatabaseStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Sessions work like the AWS console: they end after a period with no activity, and after a
# maximum length even while active. The app warns 2 minutes before and offers "Stay signed in".
SESSION_IDLE_MINUTES = int(env("SESSION_IDLE_MINUTES", "60"))
SESSION_MAX_HOURS = int(env("SESSION_MAX_HOURS", "12"))
SESSION_COOKIE_AGE = SESSION_MAX_HOURS * 3600
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", not DEBUG)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_RATES": {"login": "10/min", "password_reset": "10/hour", "verify": "60/min"},
    # The clickable API browser is for development only.
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
}

# ---- Background jobs (SMS, daily summary) ----
CELERY_BROKER_URL = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_EAGER", True)
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "daily-summary": {
        "task": "printery.tasks.send_daily_summary",
        "schedule": crontab(hour=int(env("SUMMARY_HOUR", "20")), minute=int(env("SUMMARY_MINUTE", "37"))),
    },
}

# ---- Integrations ----
BUSINESS_NAME = env("BUSINESS_NAME", "Exam Printery")
BUSINESS_PHONE = env("BUSINESS_PHONE", "")  # shown on receipts
BUSINESS_ADDRESS = env("BUSINESS_ADDRESS", "")
BUSINESS_PAY_TO = env("BUSINESS_PAY_TO", "")  # on invoices: how schools pay, e.g. "MTN MoMo merchant code 123456"
SMS_PROVIDER = env("SMS_PROVIDER", "console")  # "console" or "africastalking"
AT_USERNAME = env("AT_USERNAME", "sandbox")
AT_API_KEY = env("AT_API_KEY", "")
AT_SENDER_ID = env("AT_SENDER_ID", "")
OWNER_PHONE = env("OWNER_PHONE", "")
# Urgent alerts also go to the super admin by SMS (their phone on Team, else OWNER_PHONE). Set to 0 to stop.
ADMIN_URGENT_SMS = env("ADMIN_URGENT_SMS", "1") not in ("0", "false", "False", "")
SMS_WEBHOOK_TOKEN = env("SMS_WEBHOOK_TOKEN", "")

# Weekly reports: every Monday (day 0) from 7am Kampala time, each person's report for last week is made, kept and sent.
WEEKLY_REPORTS = env("WEEKLY_REPORTS", "1") not in ("0", "false", "False", "")
WEEKLY_REPORT_DAY = int(env("WEEKLY_REPORT_DAY", "0"))  # 0 Monday … 6 Sunday
WEEKLY_REPORT_HOUR = int(env("WEEKLY_REPORT_HOUR", "7"))
# Email (optional): set EMAIL_HOST and the reports are also emailed as a PDF to everyone with an email address on Team.
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env("EMAIL_USE_TLS", "1") not in ("0", "false", "False", "")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "reports@localhost")
EMAIL_TIMEOUT = 30
MOMO_WEBHOOK_TOKEN = env("MOMO_WEBHOOK_TOKEN", "")

# WhatsApp Business Cloud API for automatic debt reminders (optional; see printery/whatsapp.py)
WHATSAPP_TOKEN = env("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_ID = env("WHATSAPP_PHONE_ID", "")
WHATSAPP_TEMPLATE = env("WHATSAPP_TEMPLATE", "")
WHATSAPP_TEMPLATE_LANG = env("WHATSAPP_TEMPLATE_LANG", "en")
WHATSAPP_API_VERSION = env("WHATSAPP_API_VERSION", "v21.0")

# Phone alerts when the app is closed (Web Push). Make keys with: python manage.py generate_vapid_keys
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = env("VAPID_SUBJECT", "mailto:admin@example.com")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
