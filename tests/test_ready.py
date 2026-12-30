"""What is made ready before anyone asks: the pages of saved magazines after the drawing code changes, and the parts of the
first page that are the same for everyone."""
import pytest

from apps.magazines import redraw, services
from apps.magazines.redraw import Redraw

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(redraw, "REST", 0)


def all_steps(limit=200):
    worker = Redraw()
    for _ in range(limit):
        if not worker.step():
            return worker
    raise AssertionError("it never ends")


def test_saved_magazines_are_drawn_again_once_after_the_drawing_changes(issue, settings, tmp_path, monkeypatch):
    settings.WORKING_DIR = tmp_path / "fresh"
    drawn = []
    monkeypatch.setattr(services, "previews", _fake(drawn, tmp_path))
    units = issue.units.count()
    assert all_steps().drawn == units == len(set(drawn))
    assert redraw.mark().read_text() == redraw.RENDERER_VERSION

    for path in (tmp_path / "pictures").glob("*"):              # cleared away with time: only whoever opens it draws it then
        path.unlink()
    assert all_steps().drawn == 0

    monkeypatch.setattr(redraw, "RENDERER_VERSION", "another")  # the drawing changed: once more
    assert all_steps().drawn == units and all_steps().drawn == 0


def _fake(drawn, folder):
    from PIL import Image

    def previews(unit, draw=True):
        path = folder / "pictures" / f"{unit.pk}_0.jpg"
        if draw and not path.exists():
            path.parent.mkdir(exist_ok=True)
            Image.new("RGB", (30, 40)).save(path)
            drawn.append(unit.pk)
        return "key", [path]
    return previews


def test_a_page_that_cannot_be_drawn_does_not_stop_the_others(issue, settings, tmp_path, monkeypatch):
    settings.WORKING_DIR = tmp_path / "fresh"
    good, bad = _fake([], tmp_path), issue.units.first().pk

    def previews(unit, draw=True):
        if draw and unit.pk == bad:
            raise OSError("the photograph is gone")
        return good(unit, draw)
    monkeypatch.setattr(services, "previews", previews)
    assert all_steps().drawn == issue.units.count() - 1 and redraw.mark().exists()


def test_the_first_page_kept_ready_is_the_same_page_and_holds_nothing_of_the_visitor(client, django_user_model, settings, issue):
    from django.core.cache import cache
    from django.test import Client

    settings.LOCAL_FOLDERS = False
    cache.clear()
    plain = Client().get("/").content.decode()
    settings.KEPT_PAGE_SECONDS = 60
    token = lambda page: page.split('name="csrfmiddlewaretoken" value="')[1].split('"')[0]
    first, second = Client().get("/").content.decode(), Client().get("/").content.decode()
    assert first.replace(token(first), "") == second.replace(token(second), "") == plain.replace(token(plain), "")
    assert token(first) != token(second)                        # the form is each visitor's own

    someone = django_user_model.objects.create_user("ana", "ana@example.com", "a-long-password-1")
    client.force_login(someone)
    mine = client.get("/").content.decode()
    assert "Sign out" in mine and "Sign out" not in Client().get("/").content.decode()
    cache.clear()


def test_the_kept_parts_are_not_worked_out_again(settings, monkeypatch):
    from django.core.cache import cache
    from django.test import Client
    from apps.magazines import views

    settings.KEPT_PAGE_SECONDS, asked = 60, []
    cache.clear()
    real = views._deck
    monkeypatch.setattr(views, "_deck", lambda row: asked.append(1) or real(row))
    Client().get("/")
    Client().get("/")
    assert len(asked) == 1
    cache.clear()
