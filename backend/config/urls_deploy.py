"""Serve Vue navigation and API from one origin, preserving JSON API errors."""

from django.http import FileResponse, HttpResponseNotFound, JsonResponse
from django.conf import settings
from django.urls import path, re_path
from django.views.decorators.http import require_safe

from .urls import urlpatterns as api_patterns


@require_safe
def health(request):
    return JsonResponse({"status": "ok"})


@require_safe
def frontend(request, route=""):
    index = settings.WHITENOISE_ROOT / "index.html"
    if not index.is_file():
        return HttpResponseNotFound("Frontend build unavailable")
    response = FileResponse(index.open("rb"), content_type="text/html")
    response["Cache-Control"] = "no-cache"
    return response


urlpatterns = [
    *api_patterns,
    path("healthz", health),
    path("", frontend),
    # API/static typos must remain 404 instead of returning the SPA HTML.
    re_path(r"^(?P<route>(?:companies|login|signup|mypage|insights)(?:/.*)?)$", frontend),
]
