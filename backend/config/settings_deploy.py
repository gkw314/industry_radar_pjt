"""Render HTTPS deployment; development settings and local .env remain unchanged."""

from .settings import *  # noqa: F403


DEBUG = False
host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
if not host or any(value in host for value in ("/", "*", ":")):
    raise ImproperlyConfigured("Set RENDER_EXTERNAL_HOSTNAME to the HTTPS hostname")
ALLOWED_HOSTS = [host]
CSRF_TRUSTED_ORIGINS = [f"https://{host}"]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
JWT_REFRESH_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_HSTS_SECONDS = 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

DATABASES["default"]["OPTIONS"]["sslmode"] = "require"
ROOT_URLCONF = "config.urls_deploy"
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
WHITENOISE_ROOT = BASE_DIR.parent / "frontend" / "dist"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR.parent / "staticfiles"

# Enable limits by default in a public demo; API usage may still consume GMS quota.
AI_DAILY_LIMITS_ENABLED = True
