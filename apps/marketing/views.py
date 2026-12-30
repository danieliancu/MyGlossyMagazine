import time

from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.access.owners import own_issues

from . import sources

DAYS = 180


@require_POST
def consent(request):
    """Accept or reject, as equals. It says what may be told to the services outside, from now on and for the visitor's magazines too;
    our own figures stay ours either way. The page the visitor entered by comes with it, for the click of an ad accepted now."""
    wanted = [c for c in ("analytics", "marketing") if request.POST.get(c) == "1"]
    response = JsonResponse({"ok": True, "consent": wanted})
    response.set_cookie(sources.CONSENT, ",".join(wanted) or "none", max_age=DAYS * 86400, samesite="Lax", secure=request.is_secure())
    before = sources.consented(request)
    came = sources.read(request.POST.get("query", "")[:2000], request.POST.get("referrer", "")[:500], request.get_host().split(":")[0])
    kept = request.session.get(sources.KEPT)
    if "marketing" not in wanted:
        if kept and kept.get("clicks"):
            request.session[sources.KEPT] = kept | {"clicks": {}}
    elif came["source"] != "direct" and (not kept or kept["source"] == came["source"] and came["clicks"]):
        request.session[sources.KEPT] = came
    if wanted or before:
        request.session[sources.CHOSE] = {"at": time.time(), "before": sorted(before)}
    if request.user.is_authenticated or "owner" in request.session:
        for issue in own_issues(request).exclude(came_from={}).only("pk", "came_from"):
            type(issue).objects.filter(pk=issue.pk).update(came_from=sources.allowed(issue.came_from, wanted))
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
