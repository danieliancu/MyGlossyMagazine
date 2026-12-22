from django.conf import settings
from django.http import JsonResponse


class ClientAddress:
    """Behind the proxy of the server every request comes from the proxy. The visitor's own address is the last one it adds
    to X-Forwarded-For, so the limits per address count each visitor and not everyone together. Only with BEHIND_PROXY."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if forwarded:
            request.META["REMOTE_ADDR"] = forwarded
        return self.get_response(request)


class BodyLimit:
    """Refuse oversized requests before anything reads them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            size = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            size = 0
        if size > settings.MAX_PHOTO_BYTES + 100_000:
            return JsonResponse({"error": f"A photo can have at most {settings.MAX_PHOTO_BYTES // 2**20} MB."}, status=413)
        return self.get_response(request)


class AdminHost:
    """The administration has a subdomain of its own (admin.localhost, admin.<domain>); the site itself has no /admin/."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(":")[0]
        if host.startswith(settings.ADMIN_HOST_PREFIX):
            request.urlconf = "config.admin_urls"
        elif host.endswith(tuple(settings.TUNNELS)) and request.path.startswith("/admin/"):
            request.urlconf = "config.tunnel_urls"      # development through ngrok: one address, the admin at /admin/
        return self.get_response(request)
