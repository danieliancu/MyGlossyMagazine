"""Running a graph of the newsroom: with a checkpoint after every step when the run belongs to a job, so a job that is
run again after a stop starts from what the stopped run had already done."""
from langgraph.graph import END, START, StateGraph

from .saver import DjangoSaver

STEPS = 500         # steps of one run at most: a loop that never ends is stopped


def thread_of(issue, what):
    """The run's name: one for each job, so the same job run again finds it. None: no job, no checkpoints."""
    job = getattr(issue, "building", None)
    return f"{what}:{job.pk}" if job is not None and getattr(job, "pk", None) else None


class Run:
    def __init__(self, thread):
        self.thread, self.saver = thread, DjangoSaver() if thread else None

    def earlier(self):
        """What the stopped run of this thread had reached ({} if none), then the thread is cleared: this run starts
        from the beginning with it, which never leaves a step half done in between."""
        if not self.thread:
            return {}
        found = self.saver.get_tuple({"configurable": {"thread_id": self.thread, "checkpoint_ns": ""}})
        self.saver.delete_thread(self.thread)
        return dict(found.checkpoint.get("channel_values", {})) if found else {}

    def step(self, fn):
        """A node: what the run had reached is put into the tables first, from this thread."""
        def node(state):
            if self.saver:
                self.saver.flush()
            return fn(state)
        node.__name__ = fn.__name__
        return node

    def invoke(self, graph, state):
        compiled = graph.compile(checkpointer=self.saver)
        config = {"recursion_limit": STEPS, **({"configurable": {"thread_id": self.thread}} if self.thread else {})}
        try:
            final = compiled.invoke(state, config, durability="sync" if self.thread else None)
        finally:
            if self.saver:
                self.saver.flush()
        if self.saver:
            self.saver.prune([self.thread])
        return final


__all__ = ["END", "START", "Run", "StateGraph", "thread_of"]
