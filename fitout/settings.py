import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
env = os.environ.get

SECRET_KEY = env("SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env("DEBUG", "1") == "1"
ALLOWED_HOSTS = env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "files",
    "tenders",
    "procurement",
    "finance",
    "execution",
    "closeout",
    "workrequests",
    "reports",
    "snags",
    "planning",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.FirstRunMiddleware",
    "core.middleware.ProviderFenceMiddleware",
    "core.middleware.PermissionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "fitout.urls"
WSGI_APPLICATION = "fitout.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.globals",
            ],
            "builtins": ["core.templatetags.inr", "core.templatetags.ui"],
        },
    },
]

# Empty host/user = libpq defaults (local socket, current OS user).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("PGDATABASE", "fitout"),
        "USER": env("PGUSER", ""),
        "PASSWORD": env("PGPASSWORD", ""),
        "HOST": env("PGHOST", ""),
        "PORT": env("PGPORT", ""),
    }
}

AUTH_USER_MODEL = "core.User"
AUTH_PASSWORD_VALIDATORS = [
    # Deliberately light: the admin chooses passwords and tells people; 6+ characters is all we ask.
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "en"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = False
USE_TZ = True
FORMAT_MODULE_PATH = ["fitout.formats"]

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------- File storage (S3-compatible: MinIO locally, any S3 in production) ----------
S3_ENDPOINT_URL = env("S3_ENDPOINT_URL", "http://127.0.0.1:9000")
# The address browsers use for uploads/downloads. Phones on Wi-Fi need the Mac's LAN IP here.
S3_PUBLIC_ENDPOINT_URL = env("S3_PUBLIC_ENDPOINT_URL", S3_ENDPOINT_URL)
S3_BUCKET = env("S3_BUCKET", "fitout-files")
S3_ACCESS_KEY = env("S3_ACCESS_KEY", "minioadmin")
S3_SECRET_KEY = env("S3_SECRET_KEY", "minioadmin")
S3_REGION = env("S3_REGION", "us-east-1")
FILE_MAX_BYTES = int(env("FILE_MAX_BYTES", 2 * 1024**3))  # 2 GB
FILE_LINK_SECONDS = 15 * 60  # download/preview links expire after 15 minutes
UPLOAD_CHUNK_BYTES = 10 * 1024**2  # S3 needs >= 5 MB per part
SOFFICE_PATH = env("SOFFICE_PATH", "/Applications/LibreOffice.app/Contents/MacOS/soffice")
DWG2DXF_PATH = env("DWG2DXF_PATH", "dwg2dxf")
PREVIEW_TIMEOUT_SECONDS = 180
