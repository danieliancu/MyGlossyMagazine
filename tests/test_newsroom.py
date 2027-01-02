"""The newsroom's graphs (v1.2, phase 2): the writing of a story runs as a LangGraph graph, with a checkpoint in our own
tables after every step, so a job run again after a stop does not pay twice for the words it had already written."""
from typing import TypedDict

import pytest

from apps.analysis import writer
from apps.jobs.models import Job
from apps.magazines import story
from apps.newsroom.models import Checkpoint, Write
from apps.newsroom.run import END, START, Run, StateGraph

from .conftest import work
from .test_texts import made

pytestmark = pytest.mark.django_db


class Count(TypedDict):
    n: int


def test_a_graph_keeps_a_checkpoint_after_every_step_and_only_the_last_one_when_it_ends():
    run, seen = Run("test:1"), []

    def more(state):
        seen.append(Checkpoint.objects.filter(thread="test:1").count())     # the step before is in the tables already
        return {"n": state["n"] + 1}
    graph = StateGraph(Count)
    graph.add_node("more", run.step(more))
    graph.add_edge(START, "more")
    graph.add_conditional_edges("more", lambda s: END if s["n"] >= 3 else "more", [END, "more"])
    assert run.invoke(graph, {"n": 0}) == {"n": 3}
    assert seen[0] >= 1 and seen == sorted(seen) and seen[-1] > seen[0]
    assert Checkpoint.objects.filter(thread="test:1").count() == 1 and not Write.objects.filter(thread="test:1").exists()
    assert Run("test:1").earlier() == {"n": 3}                  # and it can be read back, which clears it
    assert not Checkpoint.objects.filter(thread="test:1").exists()


def test_without_a_job_nothing_is_kept():
    run = Run(None)
    graph = StateGraph(Count)
    graph.add_node("more", run.step(lambda s: {"n": s["n"] + 1}))
    graph.add_edge(START, "more")
    graph.add_edge("more", END)
    assert run.invoke(graph, {"n": 1}) == {"n": 2} and not Checkpoint.objects.exists()


def test_a_story_stopped_halfway_is_taken_up_again_without_paying_twice(client, monkeypatch):
    monkeypatch.setattr(story, "CALL", 400)                     # many small portions, so it can stop between them
    monkeypatch.setattr(story.copy_editor, "echoes", lambda *a, **k: {})     # only what the stop left is to be written
    real, first, again = writer.write_story, [], []

    def stops(issue, places, *a, **k):
        if first:
            raise RuntimeError("the worker was stopped")
        first.extend(p["key"] for p in places)
        return real(issue, places, *a, **k)
    monkeypatch.setattr(writer, "write_story", stops)
    issue = made(client, story="1")
    assert first and Checkpoint.objects.filter(thread__startswith="write:").exists()
    assert issue.writing_failures and "Writing stopped" in issue.writing_failures[0]["reason"]

    def counts(issue, places, *a, **k):
        again.extend(p["key"] for p in places)
        return real(issue, places, *a, **k)
    monkeypatch.setattr(writer, "write_story", counts)
    job = issue.jobs.get()
    Job.objects.filter(pk=job.pk).update(status=Job.QUEUED, finished_at=None)      # the same job, run again
    (done,) = work()
    assert done.status == "done", done.error
    # what was written before the stop is not asked for again; only a text that did not take its place is, after all the others
    new = set(again) - set(first)
    assert new and set(again[:len(new)]) == new
    issue.refresh_from_db()
    assert any(t for u in issue.units.all() for t in u.content["texts"].values()) and not any("stopped" in f["reason"] for f in issue.writing_failures)
    assert Checkpoint.objects.filter(thread=f"write:{job.pk}").count() == 1      # the finished run keeps its last step only


def test_the_box_says_what_is_done_in_one_line_without_naming_who():
    from apps.newsroom import team
    assert not any(s.split()[0] in ('Photo', 'Layout', 'Editor-in-Chief', 'Writer', 'Copy', 'Art') for s in (team.READING, team.LOOKING, team.LAYING_OUT,
               team.THREADING, team.PLANNING, team.WRITING, team.FITTING, team.CHECKING, team.DRAWING))
    assert all(len(s) <= 80 for s in (team.READING, team.LOOKING, team.LAYING_OUT, team.THREADING, team.PLANNING, team.WRITING, team.FITTING,
                                      team.CHECKING, team.DRAWING))      # as long as a job's stage may be


def test_the_editor_in_chief_plans_once_and_every_page_is_written_to_its_angle(client, monkeypatch):
    from apps.analysis.providers import SimulatedProvider
    real, sent = writer.write_story, []

    def keeps(issue, places, *a, **k):
        sent.append((places, a[-1] if len(a) >= 4 else k.get("thread", "")))
        return real(issue, places, *a, **k)
    monkeypatch.setattr(writer, "write_story", keeps)
    SimulatedProvider.calls.clear()
    made(client, story="1")
    assert SimulatedProvider.calls.count("Plan") == 1 and SimulatedProvider.calls.index("Plan") < SimulatedProvider.calls.index("Story")
    assert all(thread.startswith("A simulated thread") for _, thread in sent)
    assert any(p.get("angle", "").startswith("A simulated angle for page") for places, _ in sent for p in places)


def test_without_an_answer_from_the_editor_in_chief_the_story_is_written_as_before(client, monkeypatch):
    def fails(*a, **k):
        raise writer.ProviderError("no answer")
    monkeypatch.setattr(writer, "plan_story", fails)
    issue = made(client, story="1")
    assert any(t for u in issue.units.all() for t in u.content["texts"].values())


def test_the_newsroom_dashboard_shows_every_magazine_as_dots_a_word_and_a_bar(client, admin_client):
    issue = made(client, story="1")
    page = admin_client.get("/newsroom/checkpoint/", HTTP_HOST="admin.localhost").content.decode()
    assert issue.title in page and "Editor-in-Chief" in page and "Budget Manager" in page and "nr-bar" in page
    assert 'title="Staff Writer: ' in page and 'nr-dot good" title="Layout Designer' in page
    one = admin_client.get(f"/newsroom/checkpoint/magazine/{issue.pk}/", HTTP_HOST="admin.localhost").content.decode()
    assert "<li>A thread</li>" in one and "texts given out" in one and "<li>Every text knows its photos</li>" in one
    pages = sum(u.span for u in issue.units.all())
    assert one.count('class="nr-page"') == pages and one.count('class="nr-spread two"') == (pages - 2) // 2      # cover and back alone


def test_the_copy_editor_sends_back_what_repeats_once_and_keeps_the_old_words_if_no_new_ones_come(client, monkeypatch):
    from apps.analysis.providers import SimulatedProvider
    from apps.magazines import copy_editor
    seen, real = [], copy_editor.echoes

    def counted(*a, **k):
        found = real(*a, **k)
        seen.append(found)
        return found
    monkeypatch.setattr(copy_editor, "echoes", counted)
    SimulatedProvider.calls.clear()
    issue = made(client, story="1")         # the simulated writer begins every paragraph alike
    assert len(seen) == 1 and seen[0]                           # read once, and something sent back
    assert any(t for u in issue.units.all() for t in u.content["texts"].values())


def test_the_desk_sends_the_writer_a_note_with_its_reason_once_and_keeps_what_is_left_for_us(client, monkeypatch):
    real_resolve, real_write, rounds, sent = story.resolve, writer.write_story, [], []

    def crowded(content, *a, **k):              # every headline is too close to another text, however it is written
        drawn = real_resolve(content, *a, **k)
        return drawn.model_copy(update={"crowded": ["headline"]}) if "headline" in content.texts else drawn

    def keeps(issue, places, *a, **k):
        sent.append(places)
        return real_write(issue, places, *a, **k)
    monkeypatch.setattr(story, "resolve", crowded)
    monkeypatch.setattr(writer, "write_story", keeps)
    issue = made(client, story="1")
    noted = [p for places in sent for p in places if p.get("note")]
    assert noted and all("too close to another text" in p["note"] for p in noted if "headline" in p["kind"])
    keys = [p["key"] for p in noted]
    assert len(keys) == len(set(keys))                                   # answered once
    assert any("even after the Writer's shorter version" in f["reason"] for f in issue.writing_failures)


def test_past_the_target_every_note_is_still_answered_and_charged_to_who_sent_it(client, monkeypatch, settings):
    """The Budget Manager holds nothing back: it only tells admin who spent the money."""
    from apps.access.models import AICost
    settings.AI_BUDGET = settings.AI_BUDGET | {"newsroom_target": 0}
    real_resolve, sent = story.resolve, []

    def crowded(content, *a, **k):
        drawn = real_resolve(content, *a, **k)
        return drawn.model_copy(update={"crowded": ["headline"]}) if "headline" in content.texts else drawn
    monkeypatch.setattr(story, "resolve", crowded)
    issue = made(client, story="1")
    roles = set(AICost.objects.filter(issue=issue).values_list("role", flat=True))
    assert any("Art Director" in r for r in roles) and "Writer" in roles and "Editor-in-Chief" in roles
    assert not any("past the newsroom's target" in f["reason"] for f in issue.writing_failures)


def test_the_plan_is_kept_in_the_magazine_and_every_rewrite_writes_from_it(client, monkeypatch):
    from apps.magazines.models import Issue
    issue = Issue.objects.get(pk=made(client, story="1").pk)
    plan = issue.newsroom["plan"]
    assert plan["thread"].startswith("A simulated thread") and plan["angles"]
    unit = next(u for u in issue.units.order_by("first_page") if u.content["role"] in plan["by_role"] and "headline" in u.content["texts"])
    asked, real = [], writer._ask

    def seen(issue_, system, data, schema, max_output):
        asked.append(data)
        return real(issue_, system, data, schema, max_output)
    monkeypatch.setattr(writer, "_ask", seen)
    reply = client.post(f"/magazine/{issue.pk}/rewrite/{unit.pk}/", {"slot": "headline", "value": unit.content["texts"]["headline"]})
    assert reply.status_code == 200 and asked
    assert asked[0]["thread"] == plan["thread"] and asked[0]["angle"] == plan["by_role"][unit.content["role"]]


def test_the_writer_writes_three_portions_at_a_time(client, monkeypatch, settings):
    """With more than one worker the story is written WRITERS portions side by side, and every place is written all the same."""
    import threading
    import time

    from apps.jobs import handlers

    real, active, most, calls = writer.write_story, [0], [0], []
    lock = threading.Lock()

    def slow(issue, places, *a, **k):
        with lock:
            active[0] += 1
            most[0] = max(most[0], active[0])
            calls.append(len(places))
        time.sleep(0.3)
        with lock:
            active[0] -= 1
        return {p["key"]: ("Words for this place, written with care and long enough. " * 12)[:p["longest"]] for p in places}

    monkeypatch.setattr(handlers, "analyse", lambda *a, **k: {"done": 0, "failed": 0, "skipped": 0, "budget": 0, "refused": 0})
    monkeypatch.setattr(writer, "write_story", slow)
    monkeypatch.setattr(writer, "plan_story", lambda issue, pages: {})
    settings.AI = settings.AI | {"workers": 3}
    issue = made(client, 40, story="1")
    assert len(calls) > story.WRITERS and 2 <= most[0] <= story.WRITERS          # side by side, never more than WRITERS
    assert any(t for u in issue.units.all() for t in u.content["texts"].values())
