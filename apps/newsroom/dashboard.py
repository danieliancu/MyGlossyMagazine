"""The Newsroom Dashboard: for every magazine, who in the newsroom did their part well (green), left something to look at
(amber) or had nothing to do (grey), what the magazine is doing now, and what its AI cost against the newsroom's target.
Read from what is kept anyway: the last checkpoint of the writing, the pages, the versions and the AI costs."""
from django.conf import settings

from .models import Checkpoint
from .saver import DjangoSaver

GOOD, LOOK, IDLE, OVER = "good", "look", "idle", "over"
ROLES = ["Photo Editor", "Layout Designer", "Editor-in-Chief", "Writer", "Copy Editor", "Art Director", "Proofreader", "Budget Manager"]
# each name on two lines, under its silhouette: those of one word take the title a magazine gives them
HEADS = {"Photo Editor": ("Photo", "Editor"), "Layout Designer": ("Layout", "Designer"), "Editor-in-Chief": ("Editor-in-", "Chief"),
         "Writer": ("Staff", "Writer"), "Copy Editor": ("Copy", "Editor"), "Art Director": ("Art", "Director"),
         "Proofreader": ("Senior", "Proofreader"), "Budget Manager": ("Budget", "Manager")}
from apps.access.money import exact as money       # in pounds, as everywhere in admin: the AI is billed in dollars
STATUS = {"queued": "Waiting", "running": "Making", "done": "Ready", "failed": "Stopped", "cancelled": "Cancelled"}


def written(issue):
    """The last state of the writing of this magazine's latest job that wrote: {} if none is kept."""
    jobs = {f"write:{pk}": at for pk, at in issue.jobs.values_list("pk", "created_at")}
    threads = sorted(set(Checkpoint.objects.filter(thread__in=jobs).values_list("thread", flat=True)), key=lambda t: jobs[t])
    if not threads:
        return {}
    found = DjangoSaver().get_tuple({"configurable": {"thread_id": threads[-1], "checkpoint_ns": ""}})
    return dict(found.checkpoint.get("channel_values", {})) if found else {}


def _pages(issue):
    from apps.layouts.schema import Content, Instance
    from apps.magazines import binding
    found = []
    for unit in issue.units.order_by("first_page"):
        content = Content.model_validate(unit.content)
        try:
            instance = Instance.model_validate(unit.instance) if unit.instance else None
        except ValueError:                          # a page drawn before these fields: nothing to tell
            instance = None
        review = binding.to_review(content)
        crowded = list(instance.crowded) + list(instance.over_face) if instance else []
        found.append({"unit": unit, "label": unit.label, "span": unit.span, "review": len(review), "crowded": len(crowded),
                      "sources": bool(content.sources), "ours": sum(t.origin == "ours" for t in content.sources.values()), "state": LOOK if review or crowded else GOOD})
    return found


def roles(issue, cost=None, state=None, pages=None):
    """[{"role", "state", "said"}] for one magazine, in the order the newsroom works."""
    state = written(issue) if state is None else state
    pages = _pages(issue) if pages is None else pages
    plan, failures = state.get("plan") or {}, issue.writing_failures or []
    target = settings.AI_BUDGET["newsroom_target"] * 1_000_000
    renewed = issue.revisions.filter(label__startswith="We updated").count()
    to_review, crowded = sum(p["review"] for p in pages), sum(p["crowded"] for p in pages)
    ours = sum(p["ours"] for p in pages)
    wrote = bool(state)
    from apps.magazines.services import issue_photos
    photos = issue_photos(issue).count()

    def one(role, kind, said):
        first, second = HEADS[role]
        return {"role": role, "state": kind, "said": said, "head": HEADS[role],
                "name": f"{first}{'' if first.endswith('-') else ' '}{second}"}
    notes = state.get("desk", [])
    by = lambda who: sum(n[0] == who for n in notes)
    poor = len(state.get("poor", []))
    found = [
        one("Photo Editor", GOOD if photos else IDLE, f"{photos} photos looked at" if photos else "No photos yet"),
        one("Layout Designer", GOOD if pages else IDLE, f"{sum(p['span'] for p in pages)} pages laid out" if pages else "Not laid out yet"),
        one("Editor-in-Chief", GOOD if plan else IDLE,
            f"A thread, {len(plan.get('angles', {}))} page angles, {len(state.get('fresh', []))} texts given out" if plan
            else f"{len(state.get('fresh', []))} texts given out, without a plan" if wrote else "Nothing given out"),
        one("Writer", (LOOK if failures else GOOD) if wrote or renewed or ours else IDLE,
            ", ".join(filter(None, [f"{len(failures)} places not written well" if failures else f"{len(state.get('known', {}))} texts written" if wrote
                                    else f"{ours} texts of ours in the pages" if ours else "",
                                    f"{renewed} spreads written again for a new photo" if renewed else ""])) or "Nothing written"),
        one("Copy Editor", (LOOK if poor else GOOD) if wrote else IDLE,
            (f"{poor} texts do not take their room" if poor else "Every text fits") + (f", {by('Copy Editor')} sent back for repeats" if by("Copy Editor") else "")
            if wrote else "Nothing to read"),
        one("Art Director", (LOOK if crowded else GOOD) if pages else IDLE,
            (f"{crowded} texts too close or over a face" if crowded else "Every page clear") + (f", {by('Art Director')} sent back shorter" if by("Art Director") else "")),
        one("Proofreader", LOOK if to_review else GOOD if pages else IDLE,
            (f"{to_review} texts to check" if to_review else "Nothing to check") + (", every text knows its photos" if any(p["sources"] for p in pages) else "")),
        one("Budget Manager", OVER if cost is not None and cost > target else GOOD if cost else IDLE,
            f"{money(cost)} of {money(target)}" if cost else "No AI cost yet"),
    ]
    return found


def row(issue):
    """One magazine of the dashboard: its roles as dots, a status word and its cost against the target."""
    job = issue.jobs.order_by("-created_at").first()
    cost, target = issue.ai_all or 0, settings.AI_BUDGET["newsroom_target"] * 1_000_000
    return {"issue": issue, "roles": roles(issue, cost), "status": STATUS.get(job.status, job.status) if job else "Not made",
            "stage": job.stage if job and job.status == "running" else "", "cost": money(cost), "target": money(target),
            "share": min(round(100 * cost / target), 100) if target else 0, "over": cost > target}
