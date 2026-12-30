"""What nobody watches: the AI's daily limits are told before they stop the writing, and the admin's sign-in closes after many wrong passwords."""
import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.access import budget
from apps.access.models import AICost
from config import admin_urls

pytestmark = pytest.mark.django_db
HOST = {"HTTP_HOST": "admin.localhost"}


def spend(usd, paid=False):
    AICost.objects.create(purpose=AICost.TEXT, paid=paid, micro_usd=int(usd * 1_000_000), model="x", state=AICost.SETTLED)


def test_the_admin_says_when_the_days_ai_limit_is_nearly_reached(settings, client):
    settings.AI_BUDGET = settings.AI_BUDGET | {"free_daily": 2, "paid_daily": 5}
    spend(1.5)
    assert budget.near() == []
    spend(0.2)
    assert [what for what, _ in budget.near()] == ["magazines not paid yet"]
    client.force_login(User.objects.create_superuser("boss", "boss@example.com", "correct-horse-9"))
    assert "of today&#x27;s AI limit used for magazines not paid yet" in client.get("/", **HOST).content.decode()


def test_no_lifetime_limit_stops_the_writing(settings):
    from datetime import timedelta
    from django.utils import timezone
    spend(500, paid=True)
    AICost.objects.update(created_at=timezone.now() - timedelta(days=2))
    from apps.magazines.models import Issue
    issue = Issue.objects.create(title="One", style_id="wedding", product="standard")
    assert budget.reserve(issue, AICost.TEXT, 1000, 1000).pk


def test_after_many_wrong_passwords_the_admin_is_closed_for_a_while(monkeypatch):
    from types import SimpleNamespace

    from apps.access import limits
    monkeypatch.setattr(limits, "time", SimpleNamespace(time=lambda: 3600 * 500000 + 60))      # they are counted by the hour: none may begin meanwhile
    User.objects.create_superuser("boss", "boss@example.com", "correct-horse-9")
    client, good = Client(), {"username": "boss", "password": "correct-horse-9"}
    assert client.get("/login/", **HOST).status_code == 200
    for _ in range(admin_urls.TRIES - 1):
        assert client.post("/login/", good | {"password": "no"}, **HOST).status_code == 200
    assert Client().post("/login/", good, **HOST).status_code == 302               # one's own few slips lock nobody out
    client.post("/login/", good | {"password": "no"}, **HOST)
    assert client.post("/login/", good, **HOST).status_code == 429
    assert Client(REMOTE_ADDR="9.9.9.9").post("/login/", good, **HOST).status_code == 302
