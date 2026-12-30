"""The pages of the magazines already made, drawn again in the background after the drawing code changes.

A page's picture is kept under a key that holds the version of that code (services.previews), so after a change every saved
magazine would be drawn page by page while its owner waits. The worker does it before, a page at a time and only when it has
nothing else to do, the magazines changed last first. Once for each version: a picture cleared away later because nobody
looked at it (library/expiry.py) is drawn again only when somebody does."""
import logging
import time

from django.conf import settings

from apps.rendering.pdf import RENDERER_VERSION, write_atomic

from . import services
from .models import Unit

log = logging.getLogger(__name__)
REST = 1.0          # seconds at most between two pages: as long as the page took, so that the site keeps half of the processor
LOOKED_AT = 25      # pages looked at in one step, when they are drawn already: a new magazine never waits long


def mark():
    return settings.WORKING_DIR / "previews" / "drawn_by"


class Redraw:
    """`step` draws the next page that has no picture yet and says whether there may be more to do."""

    def __init__(self):
        self.left = None            # the pages still to look at, the last one first; None: not listed yet
        self.done = False
        self.drawn = 0

    def step(self):
        if self.done:
            return False
        if self.left is None:
            path = mark()
            if path.exists() and path.read_text("utf-8") == RENDERER_VERSION:
                self.done = True
                return False
            self.left = list(Unit.objects.order_by("-issue__updated_at", "issue", "first_page").values_list("pk", flat=True))[::-1]
        for _ in range(LOOKED_AT):
            if not self.left:
                break
            unit = Unit.objects.filter(pk=self.left.pop()).first()          # it may have been deleted meanwhile
            if unit and self._draw(unit):
                return True
        if self.left:
            return True
        self.done = True
        write_atomic(mark(), RENDERER_VERSION.encode())
        if self.drawn:
            log.warning("%d pages of saved magazines drawn again", self.drawn)
        return False

    def _draw(self, unit):
        started = time.monotonic()
        try:
            if all(path.exists() for path in services.previews(unit, draw=False)[1]):
                return False
            for path in services.previews(unit)[1]:
                services.small(path)
        except Exception:           # such as a photograph that is gone: the others are drawn all the same
            log.exception("Page %s could not be drawn again", unit.pk)
            return False
        self.drawn += 1
        time.sleep(min(time.monotonic() - started, REST))
        return True
