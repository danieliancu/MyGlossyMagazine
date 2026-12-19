"""Who may see a magazine. Every view gets its magazine from here; strangers get the same 404 as for a wrong address."""
import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone


def session_token(request):
    """A random value kept in the visitor's session. Only its hash is stored with the magazine."""
    if "owner" not in request.session:
        request.session["owner"] = secrets.token_urlsafe(24)
    return hashlib.sha256(request.session["owner"].encode()).hexdigest()


def is_local(request):
    """Magazines made from folders on this computer are only for whoever sits at it."""
    return settings.LOCAL_FOLDERS and request.META.get("REMOTE_ADDR") in ("127.0.0.1", "::1")


def may_open(request, issue):
    if issue.origin == "folder":
        return is_local(request)
    if issue.owner_id:
        return request.user.is_authenticated and request.user.pk == issue.owner_id
    return bool(issue.owner_token) and issue.owner_token == session_token(request)


def get_issue(request, pk):
    from apps.magazines.models import Issue

    issue = get_object_or_404(Issue, pk=pk)
    if not may_open(request, issue):
        raise Http404
    _used(issue)
    return issue


def _used(issue):
    """A magazine without an account is kept while somebody uses it. One of an account counts from its last change instead."""
    if issue.origin != "upload" or issue.owner_id:
        return
    name, after = ("seen_at", timedelta(minutes=30)) if issue.seen_at else ("updated_at", timedelta(days=1))
    if getattr(issue, name) < timezone.now() - after:          # not at every picture of a page
        setattr(issue, name, timezone.now())
        type(issue).objects.filter(pk=issue.pk, owner=None).update(**{name: getattr(issue, name)})


def own_issues(request):
    from apps.magazines.models import Issue

    uploads = Issue.objects.filter(origin="upload")
    if request.user.is_authenticated:
        return uploads.filter(owner=request.user)
    return uploads.filter(owner=None, owner_token=session_token(request))


def adopt(request, user):
    """After signing in, the magazines made in this session belong to the account."""
    from apps.magazines.models import Issue

    Issue.objects.filter(origin="upload", owner=None, owner_token=session_token(request)).update(owner=user)
