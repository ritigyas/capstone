import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("PRECISION_RELIEF_SECRET_KEY", "dev-key-change-in-production")

DEBUG = os.environ.get("PRECISION_RELIEF_DEBUG", "1") == "1"

ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "dispatch",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "precision_relief.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "precision_relief.wsgi.application"
ASGI_APPLICATION = "precision_relief.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("PRECISION_RELIEF_DB", BASE_DIR / "db.sqlite3"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
}

PRECISION_RELIEF = {
    "GOLDEN_HOUR_SECONDS": 48 * 3600,
    "SUBMERGED_OVERLAP_THRESHOLD": 0.30,
    "EDGE_BUFFER_TOLERANCE_M": 6.0,
    "PRIORITY_WEIGHTS": {
        "population": 0.35,
        "flood_depth": 0.20,
        "rate_of_rise": 0.15,
        "isolation": 0.30,
    },
    "VRP_TIME_LIMIT_SECONDS": 20,
    "DEFAULT_VEHICLE_SPEED_KMPH": {
        "boat": 12.0,
        "truck": 30.0,
        "amphibious": 18.0,
    },
}
PRECISION_RELIEF_RESEARCH_RELEASE = os.environ.get(
    "PRECISION_RELIEF_RESEARCH_RELEASE", BASE_DIR / "outputs/research/punjab-v3",
)

PRECISION_RELIEF_REFERENCE_ASSESSMENT = os.environ.get(
    "PRECISION_RELIEF_REFERENCE_ASSESSMENT", BASE_DIR / "outputs/assessments/reference-v4",
)
PRECISION_RELIEF_DEMO_ASSESSMENT = os.environ.get(
    "PRECISION_RELIEF_DEMO_ASSESSMENT", BASE_DIR / "outputs/assessments/demo-v2",
)

if os.environ.get("VERCEL") == "1":
    DEBUG = False
    SECRET_KEY = os.environ["PRECISION_RELIEF_SECRET_KEY"]
    ALLOWED_HOSTS = [
        host.strip()
        for host in (
            os.environ.get("VERCEL_URL", ""),
            os.environ.get("VERCEL_PROJECT_PRODUCTION_URL", ""),
            *os.environ.get("PRECISION_RELIEF_ALLOWED_HOSTS", "").split(","),
        )
        if host.strip()
    ]
    CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    if not os.environ.get("DATABASE_URL"):
        raise ImproperlyConfigured("Set DATABASE_URL to the PostgreSQL connection URL on Vercel.")
    REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] = [
        "rest_framework.permissions.IsAuthenticatedOrReadOnly",
    ]

if database_url := os.environ.get("DATABASE_URL"):
    import dj_database_url

    DATABASES["default"] = dj_database_url.parse(
        database_url, conn_max_age=0, ssl_require=True,
    )

