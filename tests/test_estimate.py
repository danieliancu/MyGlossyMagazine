"""How long a magazine still has to go: in round figures, from the magazines made before, corrected as it comes along."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.jobs import estimate


def test_the_time_left_is_said_in_round_figures():
    assert estimate.words(None) == ""
    assert estimate.words(20) == "Less than a minute left"
    assert estimate.words(100) == "About 2 min left" and estimate.words(400) == "About 7 min left"


@pytest.mark.django_db
def test_the_time_left_comes_down_as_the_work_goes_on():
    started = lambda seconds, progress: SimpleNamespace(active=True, kind="build", issue_id=None, progress=progress,
                                                        created_at=timezone.now() - timedelta(seconds=seconds))
    early, late = estimate.seconds_left(started(5, 0.05)), estimate.seconds_left(started(120, 0.8))
    assert early > late > 0
    assert estimate.seconds_left(started(300, 0.5)) > 60          # slower than usual: what is left follows how far it came
    assert estimate.seconds_left(SimpleNamespace(active=False)) is None
