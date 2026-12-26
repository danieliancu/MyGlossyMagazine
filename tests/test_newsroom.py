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
    assert again and not set(first) & set(again)                # what was written before the stop is not asked for again
    issue.refresh_from_db()
    assert any(t for u in issue.units.all() for t in u.content["texts"].values()) and not any("stopped" in f["reason"] for f in issue.writing_failures)
    assert Checkpoint.objects.filter(thread=f"write:{job.pk}").count() == 1      # the finished run keeps its last step only
