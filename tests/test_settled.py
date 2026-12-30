"""A change is never lost: not while the pages are composed again, not from an older tab. And no visitor waits for an email service."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core import mail as outbox
from django.test import Client
from django.utils import timezone

from apps.access import letters
from apps.access.models import Profile
from apps.jobs.models import Job
from apps.layouts import registry
from apps.magazines import services
from apps.magazines.models import Issue, Unit

from .test_acceptance import make

pytestmark = pytest.mark.django_db


def with_places(issue, *slots):
    return next(u for u in issue.units.all() if set(slots) <= registry.get_template(u.content["template_id"]).text_slots)


def test_no_change_is_taken_while_the_pages_are_composed(client, issue):
    unit = with_places(issue, "headline")
    before, job = unit.content, Job.objects.create(kind="build", issue=issue)
    at = f"/magazine/{issue.pk}"
    for path, fields in ((f"{at}/text/{unit.pk}/", {"slot": "headline", "value": "Lost"}), (f"{at}/photo/{unit.pk}/", {"slot": "hero", "reset": "1"}),
                         (f"{at}/barcode/{unit.pk}/", {"on": "0"}), (f"{at}/colours/{unit.pk}/", {"colours": "dark"}), (f"{at}/layout/{unit.pk}/", {"layout": "x"}),
                         (f"{at}/arrange/", {"move": str(unit.pk)})):
        reply = client.post(path, fields)
        assert reply.status_code == 409 and "composed again" in reply.content.decode(), path
    revisions = issue.revisions.count()
    assert "composed again" in client.post(f"{at}/undo/", follow=True).content.decode()
    assert Unit.objects.get(pk=unit.pk).content == before and issue.revisions.count() == revisions
    job.delete()
    assert client.post(f"{at}/text/{unit.pk}/", {"slot": "headline", "value": "Kept"}).status_code == 200


def test_an_older_tab_does_not_take_back_what_another_one_changed(issue):
    pk = with_places(issue, "headline", "standfirst").pk
    one, other = Unit.objects.get(pk=pk), Unit.objects.get(pk=pk)
    services.set_text(issue, one, "headline", "From the first")
    services.set_text(issue, other, "standfirst", "From the second")
    texts = Unit.objects.get(pk=pk).content["texts"]
    assert (texts["headline"], texts["standfirst"]) == ("From the first", "From the second")
    Unit.objects.filter(pk=pk).delete()
    with pytest.raises(services.GoneError):
        services.set_text(issue, other, "headline", "Too late")


def down(monkeypatch):
    def refuse(self, *args, **kwargs):
        raise OSError("the service does not answer")
    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", refuse)


def test_an_account_is_made_and_signed_in_though_no_email_goes_out(settings, monkeypatch):
    settings.EMAIL_READY, settings.PUBLIC_SITE_URL = True, "https://www.example.com"
    client = Client()
    issue = make(client)
    with monkeypatch.context() as broken:
        down(broken)
        reply = client.post("/sign-up/", {"email": "ana@example.com", "password": "correct-horse-9"})
        assert reply.status_code == 302
        user = User.objects.get(email="ana@example.com")
        assert Issue.objects.get(pk=issue.pk).owner == user and client.get("/account/").status_code == 200
        assert Client().post("/forgot/", {"email": "ana@example.com"}).status_code == 200
        assert "could not send the email just now" in client.post("/confirm-again/", follow=True).content.decode()
        Profile.objects.update(confirm_again_at=timezone.now() - timedelta(minutes=1))
        letters.confirm_later()
        assert Profile.objects.get().confirm_again_at > timezone.now()
    assert not outbox.outbox
    Profile.objects.update(confirm_again_at=timezone.now() - timedelta(minutes=1))
    letters.confirm_later()
    letters.confirm_later()
    assert len(outbox.outbox) == 1 and "https://www.example.com/confirm/" in outbox.outbox[0].body and Profile.objects.get().confirm_again_at is None
