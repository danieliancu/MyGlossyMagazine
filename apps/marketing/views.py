from django.conf import settings
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import sources

DAYS = 180


@require_POST
def consent(request):
    """Accept or reject, as equals. The page the visitor entered by comes with it, so an accepted visit keeps where it came from."""
    wanted = [c for c in ("analytics", "marketing") if request.POST.get(c) == "1"]
    response = JsonResponse({"ok": True, "consent": wanted})
    response.set_cookie(sources.CONSENT, ",".join(wanted) or "none", max_age=DAYS * 86400, samesite="Lax", secure=request.is_secure())
    if "analytics" in wanted and sources.KEPT not in request.session:
        came = sources.read(request.POST.get("query", "")[:2000], request.POST.get("referrer", "")[:500], request.get_host().split(":")[0])
        if came["source"] != "direct":
            request.session[sources.KEPT] = came
    elif "analytics" not in wanted:
        request.session.pop(sources.KEPT, None)
    return response


def context(request):
    """For base.html: whether to ask, and which tags this page may load."""
    match = getattr(request, "resolver_match", None)
    if request.get_host().split(":")[0].startswith("admin.") or not match:
        return {}
    given = sources.consented(request)
    tags = {}
    if match.url_name in sources.PUBLIC and given:
        from .models import MarketingSettings

        row = MarketingSettings.get()
        if "analytics" in given:
            tags |= {"ga4": row.ga4_measurement_id, "clarity": row.clarity_project_id}
        if "marketing" in given:
            tags |= {"ads": row.google_ads_conversion_id, "meta": row.meta_pixel_id, "pinterest": row.pinterest_tag_id, "tiktok": row.tiktok_pixel_id}
        tags = {k: v for k, v in tags.items() if v}
    return {"ask_consent": not sources.chosen(request), "tags": tags, "consent_given": sorted(given), "consent_url": reverse("consent")}
