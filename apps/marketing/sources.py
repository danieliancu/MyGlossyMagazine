"""Where a visitor came from. Read from the address of the page they entered by and from the site that sent them, kept in the session
and copied onto the magazine they make: our own figures, for everybody, told to nobody. What the visitor accepted goes with it
("shared"), and only that may be told to Google and the others (conversions.py). The click id of an ad is kept only when advertising
was accepted. Nothing about the person."""
import time
from urllib.parse import parse_qs, urlsplit

from django.db.models import F
from django.utils import timezone

CONSENT = "consent"                         # "analytics,marketing", "analytics", "marketing" or "none": remembering the choice needs no consent
KEPT = "came_from"
CHOSE = "chose"                             # the page is loaded again after a choice: the same visit, not a new one
CLICKS = {"gclid": ("google", "cpc"), "fbclid": ("facebook", "paid_social"), "ttclid": ("tiktok", "paid_social"), "epik": ("pinterest", "paid_social")}
PUBLIC = {"home", "all_magazines", "collection", "someone", "editions", "help", "example", "privacy", "terms", "returns", "contact", "company"}


def consented(request):
    """{"analytics", "marketing"} as chosen in this browser; nothing until a choice."""
    said = request.COOKIES.get(CONSENT, "")
    return {c for c in said.split(",") if c in ("analytics", "marketing")}


def chosen(request):
    return CONSENT in request.COOKIES


def _clean(value, length):
    return "".join(c for c in (value or "").strip().lower() if c.isalnum() or c in "-_.:")[:length]


def read(query, referrer, own_host):
    """{source, medium, campaign, clicks} of one entry, from the query string and the Referer."""
    asked = {k: v[0] for k, v in parse_qs(query).items() if v}
    host = (urlsplit(referrer).hostname or "").removeprefix("www.") if referrer else ""
    host = "" if host == own_host.removeprefix("www.") else host
    clicks = {k: asked[k][:200] for k in CLICKS if asked.get(k)}
    source, medium = _clean(asked.get("utm_source"), 60), _clean(asked.get("utm_medium"), 40)
    if clicks:                                  # an ad's own click says what it was, where the link does not
        network, paid = CLICKS[next(iter(clicks))]
        source, medium = source or network, medium or paid
    if not source and host:
        source, medium = _clean(host, 60), medium or ("organic" if any(s in host for s in ("google.", "bing.", "duckduckgo.", "yahoo.")) else "referral")
    return {"source": source or "direct", "medium": medium or "none", "campaign": _clean(asked.get("utm_campaign"), 80), "clicks": clicks}


def entered(request):
    """Whether this request is a first page of a visit: from another site or with a campaign, or with no cookie of ours at all."""
    return request.method == "GET" and not request.headers.get("HX-Request") and (
        not request.COOKIES or any(k in request.GET for k in ("utm_source", "utm_campaign", *CLICKS)) or
        bool(read("", request.META.get("HTTP_REFERER", ""), request.get_host().split(":")[0])["source"] != "direct"))


def shared(came):
    """What of a magazine may be told outside: "analytics", "marketing", both or nothing. Those from before it was written down were
    kept only with consent."""
    if not came:
        return []
    return came["shared"] if "shared" in came else ["analytics", *(["marketing"] if came.get("clicks") else [])]


def allowed(came, given):
    """The same source with only what was accepted now."""
    return came | {"clicks": (came.get("clicks") or {}) if "marketing" in given else {}, "shared": sorted(given)}


class Attribution:
    """Counts entries to public pages, and keeps the first one in the visitor's session."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, "resolver_match", None)
        if not (match and match.url_name in PUBLIC and response.status_code == 200 and request.method == "GET"):
            return response
        given, host = consented(request), request.get_host().split(":")[0]
        came = read(request.META.get("QUERY_STRING", ""), request.META.get("HTTP_REFERER", ""), host)
        chose = request.session.pop(CHOSE, None) if CHOSE in request.session else None
        if chose and time.time() - chose["at"] < 20:                # loaded again after a choice: counted already, now seen by those accepted
            inside = urlsplit(request.META.get("HTTP_REFERER", "")).hostname == host
            if not inside:
                count(came, request.path, given - set(chose["before"]), again=True)
        elif entered(request):
            if came["source"] != "direct" or not request.COOKIES:
                count(came, request.path, given)
            if KEPT not in request.session and came["source"] != "direct":
                request.session[KEPT] = came | {"clicks": came["clicks"] if "marketing" in given else {}}
        return response


def count(came, path, given=(), again=False):
    """One more visit; and one more seen by the measuring or the advertising services, when they are set up and were accepted."""
    from .models import MarketingSettings, Visit

    where = {"day": timezone.localdate(), "source": came["source"], "medium": came["medium"], "campaign": came["campaign"], "landing": path[:120]}
    this = Visit.objects.filter(**where)
    if not again:
        Visit.objects.get_or_create(**where)
        this.update(count=F("count") + 1)
    if given:
        there = MarketingSettings.get().services()
        for kind in given:
            if there[kind]:
                this.filter(**{f"{kind}__lt": F("count")}).update(**{kind: F(kind) + 1})


def of(request):
    """What a new magazine keeps: where it came from, for us, and what may be told of it."""
    return allowed(request.session.get(KEPT) or {"source": "direct", "medium": "none", "campaign": ""}, consented(request))
