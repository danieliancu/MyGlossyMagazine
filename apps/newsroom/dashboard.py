"""The Newsroom Dashboard: for every magazine, who in the newsroom did their part well (green), left something to look at
(amber) or had nothing to do (grey), what the magazine is doing now, and what its AI cost against the newsroom's target.
Read from what is kept anyway: the last checkpoint of the writing, the pages, the versions and the AI costs."""
from django.conf import settings
from django.db.models import Count, OuterRef, Subquery

from .models import Checkpoint
from .saver import DjangoSaver

GOOD, LOOK, IDLE, OVER = "good", "look", "idle", "over"
ROLES = ["Photo Editor", "Layout Designer", "Editor-in-Chief", "Writer", "Copy Editor", "Art Director", "Proofreader", "Budget Manager"]
# each name on two lines, under its silhouette: those of one word take the title a magazine gives them
HEADS = {"Photo Editor": ("Photo", "Editor"), "Layout Designer": ("Layout", "Designer"), "Editor-in-Chief": ("Editor-in-", "Chief"),
         "Writer": ("Staff", "Writer"), "Copy Editor": ("Copy", "Editor"), "Art Director": ("Art", "Director"),
         "Proofreader": ("Senior", "Proofreader"), "Author": ("The", "Author"), "Reader": ("The", "Reader"), "Budget Manager": ("Budget", "Manager")}
# how each of them works: asking the AI, our own code, or both (the code checks, the AI writes again what it sends back)
HOW = {"Photo Editor": "AI + Python", "Layout Designer": "Python", "Editor-in-Chief": "AI", "Writer": "AI",
       "Copy Editor": "AI + Python", "Art Director": "AI + Python", "Proofreader": "AI + Python", "Author": "AI", "Reader": "AI", "Budget Manager": "Python"}
HOW_CLASS = {"AI": "ai", "Python": "py", "AI + Python": "both"}
# what each of them does, shown when a role is pressed: every one of these is done by the code named, in this order
DUTIES = {
    "Photo Editor": [
        "Reads every photograph: what is in it, the faces, how sharp it is and how many pixels it has for print.",
        "Leaves out near copies; of a burst, gives the better photograph the larger place.",
        "Sends photographs to the pages of their subject (the cake to Sweet things) and, for a look read by the day, to their moment of it.",
        "Orders the magazine as its look is read: by the day, by time, or by subject with the best first.",
        "Uses AI only to read the photographs."],
    "Layout Designer": [
        "Decides with the Photo Editor how many photographs each page takes.",
        "Chooses the look's own layouts, so the same page never comes twice side by side while another fits.",
        "Gives a page that comes again another face: its title in the other colour, shorter and larger.",
        "Asks the Art Director while the layouts are chosen. No AI."],
    "Editor-in-Chief": [
        "Gives the magazine its red thread and every page its angle, in one AI call.",
        "Keeps that plan in the magazine, so every later rewrite, ours or asked for, writes from it.",
        "Owns the contents page and the captions written from the descriptions."],
    "Writer": [
        "Writes every word of the magazine from the plan, the photographs and the owner's facts.",
        "Writes the cover lines (Write the cover) and the inside pages (Write the inside pages).",
        "Rewrites a text when asked: by the owner, by a note on the desk, or when a photograph left its page.",
        "The only role that writes with AI; answers every note once."],
    "Copy Editor": [
        "Fits the words into their places.",
        "Finds texts that begin alike or repeat a headline or a phrase, and sends them back with the reason.",
        "Counts the texts that do not fit, for the list of things to check. No AI."],
    "Art Director": [
        "Balances titles and keeps a last word from standing alone; lets quotation marks hang.",
        "Keeps words out of the fold and off faces; sets captions on one line.",
        "Tones titles to the look, keeps the horizon, picks the calmest cover photograph.",
        "Asks for a text a quarter shorter when it stands too close to another or over a face. No AI."],
    "Proofreader": [
        "Knows which photograph each paragraph was written from and which facts it uses.",
        "Reads every text against the photographs of its page; what it doubts is looked at again with the photographs in sight.",
        "What tells of something else there too is written again once, then taken out.",
        "Spells the owner's names their way.",
        "Marks the words a photograph change may no longer match, with Keep it and Let us rewrite it.",
        "Owns the checks before print: originals, sharpness, resolution, texts never written. AI only reads the texts against the photographs."],
    "Author": [
        "Writes the whole magazine alone, with the photographs in sight: cover, articles, titles, captions.",
        "Chooses the thread of the story first, then writes page after page, knowing what it has said before.",
        "Answers the notes of the reader, the Copy Editor and the Art Director once.",
        "Writes again a spread from its chat, for a new photograph or layout, in sight of the rest of the magazine."],
    "Reader": [
        "Reads every text once against the photographs of its page and what the owner told us.",
        "Sends back what is not in the photographs, a name nobody gave, an invented deed, news told twice.",
        "Reads again what was written again; what is still wrong is taken out.",
        "Never holds a magazine up when it does not answer."],
    "Budget Manager": [
        "Weighs every note to the Writer against the newsroom's target for a magazine.",
        "Past the target, lets through only the Art Director's three most needed notes.",
        "Never stops a magazine: one over the target is shown in red here. No AI."],
}


INSTEAD = {"Writer": "Author", "Proofreader": "Reader"}      # in a magazine with one author (magazines/author.py), who has no Editor-in-Chief


def team(one=False):
    """[{"role", "head", "duties"}]: the newsroom in the order it works, for the heads of the dashboard. `one`: that of a
    magazine with one author."""
    return [{"role": r, "head": HEADS[r], "name": _name(r), "how": HOW[r], "how_class": HOW_CLASS[HOW[r]], "duties": DUTIES[r]}
            for r in ([INSTEAD.get(r, r) for r in ROLES if r != "Editor-in-Chief"] if one else ROLES)]


def _name(role):
    first, second = HEADS[role]
    return f"{first}{'' if first.endswith('-') else ' '}{second}"


from apps.access import budget
from apps.access.money import exact as money       # in pounds, as everywhere in admin: the AI is billed in dollars
STATUS = {"queued": "Waiting", "running": "Making", "done": "Ready", "failed": "Stopped", "cancelled": "Cancelled"}


def gather(issues):
    """{magazine id: what `row` and `roles` tell of it}, read from the tables once for all of them."""
    from apps.jobs.models import Job
    from apps.magazines.models import Revision, Unit
    from apps.magazines.services import photo_counts

    ids = [i.pk for i in issues]
    jobs, units = {pk: [] for pk in ids}, {pk: [] for pk in ids}
    for job in Job.objects.filter(issue__in=ids).order_by("created_at"):
        jobs[job.issue_id].append(job)
    for unit in Unit.objects.filter(issue__in=ids).order_by("first_page"):
        units[unit.issue_id].append(unit)
    renewed = dict(Revision.objects.filter(issue__in=ids, label__startswith="We updated").order_by().values_list("issue").annotate(n=Count("pk")))
    states, photos, costs = _written(jobs), photo_counts(issues), budget.by_roles(issues)
    return {pk: {"job": jobs[pk][-1] if jobs[pk] else None, "state": states.get(pk, {}), "pages": _pages(units[pk]),
                 "renewed": renewed.get(pk, 0), "photos": photos.get(pk, 0), "by_role": costs.get(pk, [])} for pk in ids}


def _written(jobs):
    """{magazine id: the last state of the writing of its latest job that wrote}, of those whose writing is kept.
    `jobs`: those of each magazine, the latest last."""
    names = {f"write:{job.pk}": pk for pk, mine in jobs.items() for job in mine}
    kept = set(Checkpoint.objects.filter(thread__in=names).order_by().values_list("thread", flat=True).distinct())
    last = [next((t for job in reversed(mine) if (t := f"write:{job.pk}") in kept), None) for mine in jobs.values()]
    newest = Checkpoint.objects.filter(thread=OuterRef("thread"), ns="").order_by("-checkpoint_id").values("pk")[:1]
    rows, read = Checkpoint.objects.filter(thread__in=[t for t in last if t], ns="", pk=Subquery(newest)), DjangoSaver().serde
    return {names[c.thread]: dict(read.loads_typed((c.kind, bytes(c.data))).get("channel_values", {})) for c in rows}


def _pages(units):
    from apps.layouts.schema import Content, Instance
    from apps.magazines import binding
    found = []
    for unit in units:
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


def roles(issue, cost=None, known=None):
    """[{"role", "state", "said"}] for one magazine, in the order the newsroom works. `known`: what `gather` read of it."""
    from apps.magazines import author
    known = known or gather([issue])[issue.pk]
    single = author.writes(issue)
    state, pages, renewed, photos = known["state"], known["pages"], known["renewed"], known["photos"]
    plan, failures = state.get("plan") or {}, issue.writing_failures or []
    target = settings.AI_BUDGET["newsroom_target"] * 1_000_000
    to_review, crowded = sum(p["review"] for p in pages), sum(p["crowded"] for p in pages)
    ours = sum(p["ours"] for p in pages)
    wrote = bool(state)

    def one(role, kind, said):
        first, second = HEADS[role]
        items = [x for x in (said if isinstance(said, list) else [said]) if x]      # each its own line, with a bullet
        return {"role": role, "state": kind, "said": "; ".join(items), "items": items, "head": HEADS[role], "money": [], "verdict": None,
                "how": HOW[role], "how_class": HOW_CLASS[HOW[role]],
                "name": f"{first}{'' if first.endswith('-') else ' '}{second}"}
    notes = state.get("desk", [])
    by = lambda who: sum(n[0] == who for n in notes)
    poor = len(state.get("poor", []))
    found = [
        one("Photo Editor", GOOD if photos else IDLE, f"{photos} photos looked at" if photos else "No photos yet"),
        one("Layout Designer", GOOD if pages else IDLE, f"{sum(p['span'] for p in pages)} pages laid out" if pages else "Not laid out yet"),
        one("Editor-in-Chief", GOOD if plan else IDLE,
            ["A thread", f"{len(plan.get('angles', {}))} page angles", f"{len(state.get('fresh', []))} texts given out"] if plan
            else f"{len(state.get('fresh', []))} texts given out, without a plan" if wrote else "Nothing given out"),
        one("Writer", (LOOK if failures else GOOD) if wrote or renewed or ours else IDLE,
            [f"{len(failures)} places not written well" if failures else f"{len(state.get('known', {}))} texts written" if wrote
             else f"{ours} texts of ours in the pages" if ours else "",
             f"{renewed} {'spread' if renewed == 1 else 'spreads'} written again for a new photo" if renewed else ""] if wrote or renewed or ours else "Nothing written"),
        one("Copy Editor", (LOOK if poor else GOOD) if wrote else IDLE,
            [f"{poor} texts do not take their room" if poor else "Every text fits",
             f"{by('Copy Editor')} sent back for repeats" if by("Copy Editor") else ""] if wrote else "Nothing to read"),
        one("Art Director", (LOOK if crowded else GOOD) if pages else IDLE,
            [f"{crowded} texts too close or over a face" if crowded else "Every page clear",
             f"{by('Art Director')} sent back shorter" if by("Art Director") else ""]),
        one("Proofreader", LOOK if to_review else GOOD if pages else IDLE,
            [f"{to_review} texts to check" if to_review else "Nothing to check",
             f"{by('Proofreader')} sent back: not in the photos" if by("Proofreader") else "",
             f"{len(state['wrong'])} taken out" if state.get("wrong") else "",
             "Every text knows its photos" if any(p["sources"] for p in pages) else ""]),
        # past the target nobody is stopped: every role still does its work, and here is who spent what
        one("Budget Manager", OVER if cost is not None and cost > target else GOOD if cost else IDLE,
            [f"{money(cost)} of {money(target)}", "Over the target: no work was stopped" if cost > target else "",
             *(f"{who} {money(n)}" for who, n in known["by_role"])] if cost else "No AI cost yet"),
    ]
    if single:          # the same places in the table, so that the dots stand under their heads
        kept = issue.newsroom or {}
        counts, notes = kept.get("counts") or {}, kept.get("desk") or []
        thread, subjects = (kept.get("plan") or {}).get("thread"), (kept.get("plan") or {}).get("angles") or {}
        done = bool(counts)
        found[2] = one("Editor-in-Chief", IDLE, "No plan apart: one author chose the thread and wrote everything")
        found[3] = one("Author", (LOOK if failures else GOOD) if done else IDLE,
                       ["A thread" if thread else "", f"{len(subjects)} subjects, one for each page or spread" if subjects else "", f"{counts.get('texts', 0)} texts written",
                        f"{len(failures)} places to look at" if failures else "",
                        f"{renewed} {'spread' if renewed == 1 else 'spreads'} written again for a new photo" if renewed else ""] if done else "Nothing written")
        found[4] = one("Copy Editor", GOOD if done else IDLE,
                       [f"{by('Copy Editor')} sent back for repeats and worn turns" if by("Copy Editor") else "Nothing sent back"] if done else "Nothing to read")
        found[6] = one("Reader", LOOK if to_review else GOOD if done else IDLE,
                       [f"{to_review} texts to check" if to_review else "Nothing to check", f"{by('Reader') - counts.get('out', 0)} doubts sent back" if by("Reader") else "",
                        f"{counts['out']} still wrong, taken out" if counts.get("out") else ""] if done else "Nothing to read")
    if cost:            # the Budget Manager as a small table: what was spent against the target, then who spent it
        found[-1] |= {"verdict": ("Over the target", OVER) if cost > target else ("Within the target", GOOD),
                      "money": [("Spent", money(cost)), ("Target", money(target)), *((who, money(n)) for who, n in known["by_role"])]}
    return found


def production(issue, pages):
    """Small cards above the newsroom of one magazine: how long it took, what it asked of the AI and what that cost."""
    from django.db.models import Sum
    from apps.access.models import AICost
    from apps.magazines.services import issue_photos
    job = issue.jobs.filter(kind="build", finished_at__isnull=False).order_by("-created_at").first()
    took = round((job.finished_at - job.created_at).total_seconds()) if job else None
    used = AICost.objects.filter(issue=issue).aggregate(calls=Count("id"), given=Sum("input_tokens"), back=Sum("output_tokens"))
    cost, target = issue.ai_all or 0, settings.AI_BUDGET["newsroom_target"] * 1_000_000
    tokens = lambda n: f"{(n or 0) / 1000:.1f}k"
    return [
        ("Made in", f"{took // 60} min {took % 60} s" if took and took >= 60 else f"{took} s" if took is not None else "—", ""),
        ("Photos", issue_photos(issue).count(), ""), ("Pages", sum(p["span"] for p in pages), ""),
        ("AI requests", used["calls"], ""), ("Tokens in", tokens(used["given"]), ""), ("Tokens out", tokens(used["back"]), ""),
        ("AI cost", money(cost), ""), ("Target", money(target), ""),
        ("Over the target by", money(cost - target), OVER) if cost > target else ("Under the target by", money(target - cost), GOOD),
    ]


def spreads(pages):
    """The pages as the reader sees them: the cover alone, then two by two, the back alone."""
    flat = [{"unit": p["unit"], "half": h, "number": p["unit"].first_page + h, "state": p["state"], "review": p["review"],
             "crowded": p["crowded"]} for p in pages for h in range(p["span"])]
    if len(flat) < 3:
        groups = [[f] for f in flat]
    else:
        middle = flat[1:-1]
        groups = [flat[:1], *(middle[i:i + 2] for i in range(0, len(middle), 2)), flat[-1:]]
    worst = lambda g: LOOK if any(f["state"] == LOOK for f in g) else GOOD
    units = lambda g: {f["unit"].pk: f for f in g}.values()        # a spread of one unit counts its words once
    return [{"pages": g, "state": worst(g), "label": f"{g[0]['number']}" + (f"–{g[-1]['number']}" if len(g) > 1 else ""),
             "review": sum(f["review"] for f in units(g)), "crowded": sum(f["crowded"] for f in units(g))} for g in groups]


def row(issue, known=None):
    """One magazine of the dashboard: its roles as dots, a status word and its cost against the target."""
    known = known or gather([issue])[issue.pk]
    job = known["job"]
    cost, target = issue.ai_all or 0, settings.AI_BUDGET["newsroom_target"] * 1_000_000
    from apps.magazines.collections import find
    found = find(issue.look) if issue.look else None
    return {"issue": issue, "look": found[1]["name"] if found else "", "roles": roles(issue, cost, known), "status": STATUS.get(job.status, job.status) if job else "Not made",
            "stage": " ".join(filter(None, [f"{job.stage}...", job.message])) if job and job.status == "running" else "",
            "left": job.left if job else "", "pill": job.status if job else "none", "cost": money(cost), "target": money(target),
            "share": min(round(100 * cost / target), 100) if target else 0, "over": cost > target}
