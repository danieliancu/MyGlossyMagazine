from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.access.owners import get_issue

from .models import Job


def scene(issue):
    """The photographs of this magazine and words for the moving background of the progress page.
    The user's own words come first, then a few in the language of the magazine."""
    from apps.magazines import services
    from apps.magazines.brief import own_words
    from apps.magazines.languages import get_language

    photos = (services.admitted_photos(issue) or list(services.issue_photos(issue)))[:30]
    own = [p.caption for p in photos if p.caption]
    own += [row["text"] for row in (issue.edits or {}).get("photos", {}).values() if row.get("text")]
    words = list(dict.fromkeys(w.strip() for w in [issue.title, *own, *own_words(issue.brief or {}), *get_language(issue.language).waiting] if w and w.strip()))
    return {"photos": [reverse("photo_image", args=[issue.pk, p.pk]) + "?size=large" for p in photos],
            "words": [w[:60] for w in words][:40]}


def status(request, pk):
    """Progress of a magazine being composed or of a print file being made."""
    job = get_object_or_404(Job, pk=pk)
    if job.issue_id is None:
        raise Http404
    issue = get_issue(request, job.issue_id)
    magazine = reverse("magazine", args=[issue.pk])
    originals = {}
    # Ready: it opens at its cover at once. The large photographs go on arriving meanwhile (the magazine says so), and print waits for them.
    if job.status == Job.DONE:
        target = f"{magazine}?pdf={job.result['export']}" if job.kind == "export" else f"{magazine}?cover=1" if job.kind == "build" else magazine
        if request.headers.get("HX-Request"):
            response = render(request, "job_panel.html", {"job": job, "issue": issue, "magazine": magazine})
            response["X-Ready"] = target      # static/job.js: in place of this page, not after it
            return response
        return redirect(target)
    if request.headers.get("HX-Request"):
        return render(request, "job_panel.html", {"job": job, "issue": issue, "magazine": magazine, "originals": originals, "team": _team(job, issue)})
    return render(request, "job.html", {"job": job, "issue": issue, "magazine": magazine, "scene": scene(issue), "originals": originals,
                                        "team": _team(job, issue)})


def _team(job, issue):
    """The newsroom at work on this magazine, for the box: who has finished, who is at work, who comes next."""
    from apps.newsroom.team import at_work
    return at_work(job, issue.story) if job.kind == "build" and job.active else []
