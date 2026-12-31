from datetime import timedelta

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django.views.decorators.http import require_POST
from unfold.admin import ModelAdmin, TabularInline

from apps.access import show
from apps.access.models import AICost
from apps.access.money import exact, with_costs
from apps.newsroom import team

from .models import Job
from .runner import cancel


class Costs:
    """Columns with what the AI cost, for jobs and for magazines."""

    def get_queryset(self, request):
        return with_costs(super().get_queryset(request))

    def get_fieldsets(self, request, obj=None):         # the costs first, above the long list of fields
        costs, names = self.readonly_fields if obj else (), self.get_fields(request, obj)
        rest = (None, {"fields": [n for n in names if n not in self.readonly_fields]})
        return [("AI cost", {"fields": costs}), rest] if costs else [rest]

    @admin.display(description="AI cost", ordering="ai_all")
    def cost(self, row):
        from apps.access import budget, show
        shown = exact(row.ai_all, row.ai_estimated)
        return show.chip(show.WARN, f"{shown} !") if budget.over_target(row.ai_all) else shown     # above the newsroom's target

    @admin.display(description="Looking at photos", ordering="ai_photo")
    def for_photos(self, row):
        return exact(row.ai_photo)

    @admin.display(description="Writing", ordering="ai_text")
    def for_words(self, row):
        return exact(row.ai_text)

    @admin.display(description="AI requests", ordering="ai_requests")
    def requests(self, row):
        return row.ai_requests


class ReadOnly(TabularInline):
    extra, can_delete, show_change_link = 0, False, True

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class CostInline(ReadOnly):
    """Every AI request of this job."""
    model = AICost
    fields = ("created_at", "purpose", "model", "state", "cost", "input_tokens", "output_tokens")
    readonly_fields = fields

    @admin.display(description="Cost")
    def cost(self, row):
        return exact(0 if row.state == AICost.RELEASED else row.micro_usd)


class JobInline(Costs, ReadOnly):
    """Every time this magazine was made, with what that cost."""
    model = Job
    fields = ("created_at", "kind", "status", "cost", "for_photos", "for_words", "requests")
    readonly_fields = fields

    def get_fieldsets(self, request, obj=None):
        return [(None, {"fields": self.fields})]


KINDS = {"build": "Make the magazine", "export": "Make the print PDF", "prepare_order": "Make the files of a printed order", "send_order": "Send an order to the printer",
         "sync_order": "Ask the printer about an order", "send_email": "Send an email about an order", "ask_printer": "Ask the printer about papers and prices",
         "validate_sample": "Show a sample to the printer"}
WRITING, READING = team.PLANNING, team.READING
# what happens, in its order; of the other jobs, also where it begins on the progress bar, as in handlers.py
STEPS = {"build": [(name, None) for name in team.STAGES],
         "export": [("Checking the pages", 0), ("Making the print PDF", .1), ("Checking the PDF", .85)]}
ICONS = {"done": "check_circle", "now": "autorenew", "stopped": "cancel", "waiting": "radio_button_unchecked"}


def steps(job):
    issue = job.issue
    rows = [s for s in STEPS.get(job.kind, []) if not (s[0] == WRITING and issue and not issue.story or s[0] == READING and issue and issue.origin != "folder")]
    if job.kind == "build":         # its parts are as long as this magazine makes them (team.shares): the stage says which one
        now = next((i for i, s in enumerate(rows) if s[0] == team.PARTS.get(job.stage, job.stage)), 0)
    else:
        now = max((i for i, s in enumerate(rows) if job.progress >= s[1]), default=0)
    shown = []
    for i, (name, _) in enumerate(rows):
        state = ("done" if job.status == Job.DONE or i < now else "waiting" if i > now or not job.heartbeat else "now" if job.active else "stopped")
        shown.append({"name": name, "state": state, "icon": ICONS[state], "note": job.message if state in ("now", "stopped") else ""})
    return {"type": "steps", "title": "Progress", "sub": f"{job.percent}%", "percent": job.percent, "rows": shown, "wide": True, "tone": show.STATES[job.status][0]}


def instructions(job):
    """`params` in words."""
    said = {"again": lambda v: "Write the story again, from the beginning" if v else "", "revision": lambda v: f"Use version {v} of the magazine",
            "signature": lambda v: "Started by itself, because the photos in the folder changed"}
    rows = [said[k](v) if k in said else f"{show.words(k)}: {v}" for k, v in job.params.items()]
    return show.chips("Special instructions", [r for r in rows if r], "None: an ordinary run.")


@admin.register(Job)
class JobAdmin(Costs, show.OnlyShown, ModelAdmin):
    list_display = ("created_at", "what", "issue", "state", "how_far", "cost", "for_photos", "for_words", "requests", "finished_at")
    list_filter = ("kind", "status")
    list_select_related = ("issue",)
    readonly_fields = ("cost", "for_photos", "for_words", "requests")
    inlines = [CostInline]

    def get_fieldsets(self, request, obj=None):
        return []               # everything stands in the dashboard

    @admin.display(description="Job", ordering="kind")
    def what(self, job):
        return KINDS.get(job.kind, job.kind)

    @admin.display(description="Status", ordering="status")
    def state(self, job):
        return show.state_chip(job.status)

    @admin.display(description="Progress", ordering="progress")
    def how_far(self, job):
        left = job.left             # "About 2 min left", while it runs
        return format_html('<div class="mgs-far" title="{}"><div class="mgs-track"><span class="is-{}" style="width:{}%"></span></div>{}%{}</div>',
                           job.stage, show.STATES[job.status][0], job.percent, job.percent,
                           format_html(' <span style="color:var(--color-base-500);white-space:nowrap">· {}</span>', left) if left else "")

    def panels(self, job):
        issue, result = job.issue, job.result or {}
        cover, seen = issue.units.first() if issue else None, result.get("analysed")
        made = issue.exports.filter(pk=result["export"]).first() if issue and result.get("export") else None
        quiet = job.status == Job.RUNNING and job.heartbeat and job.heartbeat < timezone.now() - timedelta(seconds=settings.JOB_STALE_SECONDS)
        last = show.day(job.heartbeat, "%d %b, %H:%M:%S") + (f" ({show.ago(job.heartbeat)})" if job.active else "") if job.heartbeat else "Not started yet"
        return [
            show.head(issue.title if issue else KINDS.get(job.kind) if job.kind not in ("build", "export") else "Magazine deleted", f"{KINDS.get(job.kind, job.kind)} · {show.day(job.created_at)}",
                      show.state_pill(job.status), show.page_picture(cover, small=True) if cover else None, show.link(issue) if issue else None),
            show.note(show.BAD, "Why it failed", job.error) if job.error else None,
            show.note(show.WARN, "The magazine could not be made", result["problem"]) if result.get("problem") else None,
            show.tiles(
                show.tile("Pages made", result["pages"], "menu_book") if "pages" in result else None,
                show.tile("PDF pages", made.report.get("facts", {}).get("pages", "-"), "picture_as_pdf", "Open the print file", show.link(made)) if made else None,
                show.tile("Photos looked at", seen.get("done", 0), "image_search", f"{seen.get('failed', 0)} failed", alert=bool(seen.get("failed"))) if seen else None,
                show.tile("AI cost", exact(job.ai_all), "payments", f"{job.ai_requests} requests" + (", partly estimated" if job.ai_estimated else "")),
                show.tile("Time", show.span(((job.finished_at or timezone.now()) - job.created_at).total_seconds()), "timer",
                          "with the wait in the queue" if job.finished_at else "so far")),
            steps(job),
            show.beside([show.parts("What the AI did with the photos", [
                ("Looked at", seen.get("done", 0), show.OK), ("Failed", seen.get("failed", 0), show.BAD),
                ("Left out: done elsewhere or failed too often", seen.get("skipped", 0), show.PLAIN), ("Not sent: the AI budget was used up", seen.get("budget", 0), show.WARN),
                ("Refused by the AI service", seen.get("refused", 0), show.NEW)], "Nothing new to look at.") if seen else None, instructions(job)], [
            show.facts("Signs of life", ("Added to the queue", show.day(job.created_at, "%d %b, %H:%M:%S")), ("Last sign", last),
                       ("Finished", show.day(job.finished_at, "%d %b, %H:%M:%S") or "Not yet"), ("Times started", job.attempts),
                       ("Health", "No sign for too long: it will be started again" if quiet else "Working" if job.status == Job.RUNNING else "")),
            show.facts("AI cost", ("Looking at photos", exact(job.ai_photo)), ("Writing", exact(job.ai_text)), ("In all", exact(job.ai_all, job.ai_estimated)),
                       ("Requests", job.ai_requests))], even=True),
        ]

    def panel_context(self, request, job):
        may = job.active and request.user.has_perm("jobs.change_job")
        return {"cancel_url": reverse("admin:jobs_job_cancel", args=[job.pk]) if may else None, "reload": job.active}

    def get_urls(self):
        return [path("<uuid:pk>/cancel/", self.admin_site.admin_view(require_POST(self.cancel_view)), name="jobs_job_cancel"), *super().get_urls()]

    def cancel_view(self, request, pk):
        """A waiting job is taken off the queue, one in progress stops at its next step: the pages are never left half made."""
        if not request.user.has_perm("jobs.change_job"):
            raise PermissionDenied
        job = get_object_or_404(Job, pk=pk)
        cancel(job)
        job.refresh_from_db()
        if job.status == Job.CANCELLED:
            messages.success(request, "The job was cancelled.")
        elif job.active:
            messages.success(request, "The job stops at its next step.")
        else:
            messages.warning(request, "The job had already finished, so there was nothing to stop.")
        return redirect("admin:jobs_job_change", pk)
