"""What the customer reads while the magazine is being made: the stage of a job, in the one line of the white box. The
newsroom does the work ("Writing your story" is the Writer at work), but the line says what is done, not who does it."""

READING = "Reading your photos"                                  # the Photo Editor
LOOKING = "Looking at your photos"                               # the Photo Editor
LAYING_OUT = "Choosing the cover and laying out the pages"       # the Layout Designer
THREADING = "Choosing the thread of your story"                  # the Editor-in-Chief
PLANNING = "Giving out the work"                                 # the Editor-in-Chief
WRITING = "Writing your story"                                   # the Writer
FITTING = "Fitting the words and taking out repeats"             # the Copy Editor
POLISHING = "Polishing the words"                                # the Writer, answering what was sent back
CHECKING = "Checking every page"                                 # the Art Director
DRAWING = "Drawing the pages"                                    # the Art Director


STAGES = (READING, LOOKING, LAYING_OUT, PLANNING, DRAWING)       # the parts of the bar, in their order
PARTS = {THREADING: PLANNING, WRITING: PLANNING, FITTING: PLANNING, POLISHING: PLANNING, CHECKING: PLANNING}     # all of them the story


def shares(photos, pages, story, folder=False):
    """Where every part of the making begins on the progress bar, 0 to 1: as long as it takes, so that the bar moves with
    the clock. Seconds measured on a magazine of 12 pages (31 December 2026): eight photographs were looked at in 16, the
    story written in 55 (59 with its reading against the photographs, 1 January 2027), the pages drawn in 36. `photos`: those still to be looked at."""
    seconds = {READING: 5 if folder else 0, LOOKING: 2 * photos, LAYING_OUT: 4, PLANNING: 30 + 2.5 * pages if story else 0, DRAWING: 2 * pages}
    total, at, starts = sum(seconds.values()), 0, {}
    for name in STAGES:
        starts[name] = at / total
        at += seconds[name]
    return starts | {"end": 1.0}
