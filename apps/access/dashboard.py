"""The admin's home page (settings.UNFOLD["DASHBOARD_CALLBACK"], drawn by templates/admin/index.html).

Read only, counted from this site's own tables: nothing is sent anywhere.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

from apps.access.models import AICost, Payment
from apps.orders.models import Order
from apps.access.money import exact, pounds, with_costs as priced
from apps.jobs.models import Job
from apps.library.models import Photo
from apps.magazines.models import Issue

CHART_DAYS = 30
LATEST = 6


def _admin(name, *args, query=""):
    return reverse(f"admin:{name}", args=args) + query     # under /admin/ when seen through a tunnel




def _spent(rows):
    """What was paid or is still held: a released reservation cost nothing."""
    return rows.exclude(state=AICost.RELEASED).aggregate(s=Sum("micro_usd"))["s"] or 0


def _trend(now, before):
    if not before:
        return None
    pct = (now - before) / before * 100
    return {"text": f"{pct:+.0f}%", "up": pct >= 0}


def dashboard_callback(request, context):
    now = timezone.now()
    week, fortnight, month = now - timedelta(days=7), now - timedelta(days=14), now - timedelta(days=CHART_DAYS)
    issues, costs = Issue.objects.all(), AICost.objects.all()

    made_week = issues.filter(created_at__gte=week).count()
    made_before = issues.filter(created_at__gte=fortnight, created_at__lt=week).count()
    spent_month = _spent(costs.filter(created_at__gte=month))
    spent_all = _spent(costs)
    known = costs.exclude(issue=None, magazine="")          # of a magazine that is here, or was deleted with its costs noted
    counted = known.exclude(state=AICost.RELEASED)
    with_costs = counted.exclude(issue=None).values("issue").distinct().count() + \
        counted.filter(issue=None).values("magazine").distinct().count()
    spent_made = _spent(known)
    failed = Job.objects.filter(status=Job.FAILED, created_at__gte=week).count()
    running = Job.objects.filter(status__in=(Job.QUEUED, Job.RUNNING)).count()
    paid = Payment.objects.filter(state=Payment.PAID)
    paid_pence = paid.aggregate(s=Sum("amount_pence"))["s"] or 0

    kpis = [
        {"title": "Magazines", "icon": "menu_book", "value": issues.count(),
         "note": f"{made_week} new this week", "trend": _trend(made_week, made_before),
         "href": _admin("magazines_issue_changelist")},
        {"title": "Photos", "icon": "photo_library", "value": f"{Photo.objects.count():,}",
         "note": "uploaded and from folders", "href": _admin("library_photo_changelist")},
        {"title": f"AI spend, {CHART_DAYS} days", "icon": "payments", "value": pounds(spent_month),
         "note": f"{pounds(spent_all)} since the start", "href": _admin("access_aicost_changelist")},
        {"title": "AI per magazine", "icon": "calculate",
         "value": pounds(spent_made / with_costs if with_costs else 0),
         "note": f"average over {with_costs} magazines", "href": _admin("access_aicost_changelist")},
        {"title": "Jobs", "icon": "pending_actions" if not failed else "error",
         "value": running, "unit": "running", "alert": bool(failed),
         "note": f"{failed} failed this week" if failed else "none failed this week",
         "href": _admin("jobs_job_changelist", query="?status__exact=failed" if failed else "")},
        {"title": "Paid", "icon": "credit_card", "value": paid.count(),
         "note": f"£{paid_pence / 100:,.3f} in all{'' if paid.filter(simulated=False).exists() else ' (simulated)'}", "href": _admin("access_payment_changelist")},
    ]

    by_day = dict(costs.filter(created_at__gte=month).exclude(state=AICost.RELEASED)
                  .annotate(day=TruncDate("created_at")).values("day")
                  .annotate(s=Sum("micro_usd")).values_list("day", "s"))
    today = timezone.localdate()
    days = [today - timedelta(days=n) for n in range(CHART_DAYS - 1, -1, -1)]
    top = max(by_day.values(), default=0) or 1
    bars = [{"day": d, "cost": pounds(by_day.get(d, 0)), "pct": round(by_day.get(d, 0) / top * 100, 1),
             "empty": not by_day.get(d)} for d in days]

    todo = []
    waiting = Order.objects.exclude(received_at=None).exclude(production=Order.CANCELLED)
    review, ready = waiting.exclude(review="").count(), waiting.filter(production=Order.READY, review="").count()
    if review:
        todo.append({"icon": "rule", "count": review, "text": "printed order needs manual review" if review == 1 else "printed orders need manual review",
                     "href": _admin("orders_order_changelist", query="?review=1")})
    if ready:
        todo.append({"icon": "print", "count": ready, "text": "printed order ready to be sent" if ready == 1 else "printed orders ready to be sent",
                     "href": _admin("orders_order_changelist", query="?production__exact=ready")})
    from apps.orders.models import Report

    if told := Report.objects.filter(state=Report.OPEN).count():
        todo.append({"icon": "report", "count": told, "text": "customer report of something wrong" if told == 1 else "customer reports of something wrong",
                     "href": _admin("orders_report_changelist", query="?state__exact=open")})
    from apps.orders.delays import at_risk

    if late := len(at_risk()):
        todo.append({"icon": "schedule", "count": late, "text": "printed order at risk of arriving late" if late == 1 else "printed orders at risk of arriving late",
                     "href": _admin("orders_order_changelist", query="?late=1")})
    uncertain = costs.filter(state=AICost.UNCERTAIN).count()
    stuck = costs.filter(state=AICost.RESERVED, created_at__lt=now - timedelta(hours=1)).count()
    problems = issues.exclude(problem="").count()
    if failed:
        todo.append({"icon": "error", "count": failed, "text": "job failed this week" if failed == 1 else "jobs failed this week",
                     "href": _admin("jobs_job_changelist", query="?status__exact=failed")})
    if uncertain:
        todo.append({"icon": "help", "count": uncertain, "text": "AI request with an unknown cost" if uncertain == 1 else "AI requests with an unknown cost",
                     "href": _admin("access_aicost_changelist", query="?state__exact=uncertain")})
    if stuck:
        todo.append({"icon": "hourglass_top", "count": stuck, "text": "AI reservation held over an hour" if stuck == 1 else "AI reservations held over an hour",
                     "href": _admin("access_aicost_changelist", query="?state__exact=reserved")})
    from apps.access import budget

    for what, share in budget.near():
        todo.append({"icon": "savings", "count": f"{min(share, 1):.0%}", "text": f"of today's AI limit used for {what}: once it is reached, nothing is described or written",
                     "href": _admin("access_aicost_changelist")})
    if problems:
        todo.append({"icon": "report", "count": problems, "text": "magazine that could not be made" if problems == 1 else "magazines that could not be made",
                     "href": _admin("magazines_issue_changelist")})

    tunnel = getattr(request, "urlconf", None) == "config.tunnel_urls"
    site = "" if tunnel else settings.UNFOLD.get("SITE_URL", "/").rstrip("/")
    latest = [{"title": i.title, "href": _admin("magazines_issue_change", i.pk),
               "site": site + reverse("magazine", urlconf="config.urls", args=[i.pk]),
               "design": i.style_id.replace("_", " "), "look": i.look, "pages": i.page_count,
               "when": i.updated_at, "problem": i.problem, "cost": exact(i.ai_all, i.ai_estimated).partition(", ")}
              for i in priced(issues).order_by("-updated_at")[:LATEST]]
    jobs = [{"kind": j.kind, "href": _admin("jobs_job_change", j.pk), "status": j.status,
             "stage": j.stage or j.message, "when": j.created_at, "cost": exact(j.ai_all, j.ai_estimated).partition(", ")}
            for j in priced(Job.objects).order_by("-created_at")[:LATEST]]

    hour = timezone.localtime(now).hour
    context.update({
        "greeting": "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening",
        "today": today, "kpis": kpis, "bars": bars, "chart_days": CHART_DAYS,
        "chart_total": pounds(spent_month), "todo": todo, "latest": latest, "jobs": jobs,
        "issues_url": _admin("magazines_issue_changelist"), "jobs_url": _admin("jobs_job_changelist"),
        "costs_url": _admin("access_aicost_changelist"),
        "quick_links": [
            {"title": "View site", "icon": "open_in_new", "href": site + "/"},
            {"title": "Magazines", "icon": "menu_book", "href": _admin("magazines_issue_changelist")},
            {"title": "AI costs", "icon": "payments", "href": _admin("access_aicost_changelist")},
        ],
    })
    return context
