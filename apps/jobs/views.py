from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.access.owners import get_issue

from .models import Job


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
    template = "job_panel.html" if request.headers.get("HX-Request") else "job.html"
    return render(request, template, {"job": job, "issue": issue, "magazine": magazine})
