from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.access.owners import get_issue

from .models import Job

# Shown behind the words while the story is written, with the user's own words first.
WORDS = ["Once upon a summer", "We were there", "The light changed", "Do you remember", "Chapter one", "Almost home",
         "Nobody wanted to leave", "Later that evening", "The first morning", "Still laughing", "One more picture"]


def scene(issue):
    """The photographs of this magazine and words for the moving background of the progress page."""
    from apps.magazines import services

    photos = (services.admitted_photos(issue) or list(services.issue_photos(issue)))[:30]
    own = [p.caption for p in photos if p.caption]
    own += [row["text"] for row in (issue.edits or {}).get("photos", {}).values() if row.get("text")]
    words = list(dict.fromkeys(w.strip() for w in [issue.title, *own, *(issue.brief or {}).values(), *WORDS] if w and w.strip()))
    return {"photos": [reverse("photo_image", args=[issue.pk, p.pk]) + "?size=large" for p in photos],
            "words": [w[:60] for w in words][:40]}


def status(request, pk):
    """Progress of a magazine being composed or of a print file being made."""
    job = get_object_or_404(Job, pk=pk)
    if job.issue_id is None:
        raise Http404
    issue = get_issue(request, job.issue_id)
    magazine = reverse("magazine", args=[issue.pk])
    if job.status == Job.DONE:
        target = f"{magazine}?pdf={job.result['export']}" if job.kind == "export" else magazine
        if request.headers.get("HX-Request"):
            response = render(request, "job_panel.html", {"job": job, "issue": issue, "magazine": magazine})
            response["HX-Redirect"] = target
            return response
        return redirect(target)
    if request.headers.get("HX-Request"):
        return render(request, "job_panel.html", {"job": job, "issue": issue, "magazine": magazine})
    return render(request, "job.html", {"job": job, "issue": issue, "magazine": magazine, "scene": scene(issue)})
