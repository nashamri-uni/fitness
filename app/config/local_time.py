"""Make browser-local training dates available to Django queries and templates."""
import re
from urllib.parse import unquote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone
from django.utils.cache import patch_vary_headers


def browser_timezone(get_response):
    def middleware(request):
        name = unquote(request.COOKIES.get("fitness_timezone", "")[:120])
        if name and re.fullmatch(r"[A-Za-z0-9_+/-]{1,100}", name):
            try:
                zone = ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                pass
            else:
                with timezone.override(zone):
                    response = get_response(request)
                patch_vary_headers(response, ("Cookie",))
                return response
        return get_response(request)
    return middleware
