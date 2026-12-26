"""The newsroom as the customer sees it while the magazine is being made: who is at work now and what they do. The stage
of a job names the one at work ("Writer is writing your story"); the box lists the team in the order they work."""

# (role, what they do, only when we write the story): the newsroom of eight, as the customer sees it at work
TEAM = [
    ("Photo Editor", "looks at every photo", False),
    ("Layout Designer", "chooses the cover and lays out the pages", False),
    ("Editor-in-Chief", "plans your story and gives out the work", True),
    ("Writer", "writes your story", True),
    ("Copy Editor", "fits the words and takes out repeats", True),
    ("Art Director", "checks and draws every page", False),
]

READING = "Photo Editor is reading your photos"
LOOKING = "Photo Editor is looking at your photos"
LAYING_OUT = "Layout Designer is choosing the cover and laying out the pages"
THREADING = "Editor-in-Chief is choosing the thread of your story"
PLANNING = "Editor-in-Chief is giving out the work"
WRITING = "Writer is writing your story"
FITTING = "Copy Editor is fitting the words and taking out repeats"
CHECKING = "Art Director is checking every page"
DRAWING = "Art Director is drawing the pages"


def at_work(job, story=True):
    """[{role, doing, state}] for a magazine being made: done, now or next."""
    team = [(role, doing) for role, doing, writes in TEAM if story or not writes]
    now = next((i for i, (role, _) in enumerate(team) if (job.stage or "").startswith(role)), 0)
    return [{"role": role, "doing": doing, "state": "done" if i < now else "now" if i == now else "next"}
            for i, (role, doing) in enumerate(team)]
