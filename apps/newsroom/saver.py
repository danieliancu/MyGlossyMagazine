"""LangGraph's checkpoints in our own tables.

LangGraph hands a checkpoint to its saver on a thread of its own, and a Django connection belongs to one thread. So what
is handed over is kept in memory, and written to the tables by `flush()`, called from the run's own thread: at the start
of every step of the graph and when the run ends. A run that is stopped loses at most the step it was in.
"""
import threading

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP, BaseCheckpointSaver, CheckpointTuple, get_checkpoint_id, get_checkpoint_metadata, writes_sort_key)

from .models import Checkpoint, Write


class DjangoSaver(BaseCheckpointSaver):
    def __init__(self, *, serde=None):
        super().__init__(serde=serde)
        self.lock = threading.Lock()
        self.checkpoints = {}       # (thread, ns, id) -> row: everything this saver was given
        self.writes = {}            # (thread, ns, id, task, idx) -> row
        self.unsaved = []           # (model, row) not yet in the tables
        self.loaded = set()         # threads whose rows were read from the tables

    # Reading -----------------------------------------------------------------------------------------------------------
    def _load(self, thread):
        """The thread's rows from the tables, once: after that this saver knows all of them."""
        if thread in self.loaded:
            return
        rows = {(c.thread, c.ns, c.checkpoint_id): {
            "thread": c.thread, "ns": c.ns, "checkpoint_id": c.checkpoint_id, "parent_id": c.parent_id,
            "kind": c.kind, "data": bytes(c.data), "meta_kind": c.meta_kind, "meta": bytes(c.meta)}
            for c in Checkpoint.objects.filter(thread=thread)}
        written = {(w.thread, w.ns, w.checkpoint_id, w.task_id, w.idx): {
            "thread": w.thread, "ns": w.ns, "checkpoint_id": w.checkpoint_id, "task_id": w.task_id, "idx": w.idx,
            "channel": w.channel, "kind": w.kind, "value": bytes(w.value), "task_path": w.task_path}
            for w in Write.objects.filter(thread=thread)}
        with self.lock:
            self.checkpoints = rows | self.checkpoints
            self.writes = written | self.writes
            self.loaded.add(thread)

    def _tuple(self, row):
        thread, ns, cid = row["thread"], row["ns"], row["checkpoint_id"]
        with self.lock:
            mine = [w for k, w in self.writes.items() if k[:3] == (thread, ns, cid)]
        mine.sort(key=lambda w: writes_sort_key(w["task_path"], w["task_id"], w["idx"]))
        here = {"configurable": {"thread_id": thread, "checkpoint_ns": ns, "checkpoint_id": cid}}
        return CheckpointTuple(
            config=here,
            checkpoint=self.serde.loads_typed((row["kind"], row["data"])),
            metadata=self.serde.loads_typed((row["meta_kind"], row["meta"])),
            parent_config={"configurable": {"thread_id": thread, "checkpoint_ns": ns, "checkpoint_id": row["parent_id"]}}
            if row["parent_id"] else None,
            pending_writes=[(w["task_id"], w["channel"], self.serde.loads_typed((w["kind"], w["value"]))) for w in mine])

    def _rows(self, thread, ns=None):
        self._load(thread)
        with self.lock:
            found = [r for k, r in self.checkpoints.items() if k[0] == thread and (ns is None or k[1] == ns)]
        return sorted(found, key=lambda r: r["checkpoint_id"], reverse=True)

    def get_tuple(self, config):
        thread, ns = config["configurable"]["thread_id"], config["configurable"].get("checkpoint_ns", "")
        rows = self._rows(thread, ns)
        if cid := get_checkpoint_id(config):
            rows = [r for r in rows if r["checkpoint_id"] == cid]
        return self._tuple(rows[0]) if rows else None

    def list(self, config, *, filter=None, before=None, limit=None):
        if config is None:
            threads = set(Checkpoint.objects.values_list("thread", flat=True)) | {k[0] for k in self.checkpoints}
        else:
            threads = {config["configurable"]["thread_id"]}
        ns = config["configurable"].get("checkpoint_ns") if config else None
        cid = get_checkpoint_id(config) if config else None
        last = get_checkpoint_id(before) if before else None
        for thread in sorted(threads):
            for row in self._rows(thread, ns):
                if (cid and row["checkpoint_id"] != cid) or (last and row["checkpoint_id"] >= last):
                    continue
                found = self._tuple(row)
                if filter and any(found.metadata.get(k) != v for k, v in filter.items()):
                    continue
                if limit is not None:
                    if limit <= 0:
                        return
                    limit -= 1
                yield found

    # Writing -----------------------------------------------------------------------------------------------------------
    def put(self, config, checkpoint, metadata, new_versions):
        thread, ns = config["configurable"]["thread_id"], config["configurable"].get("checkpoint_ns", "")
        kind, data = self.serde.dumps_typed(checkpoint)
        meta_kind, meta = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))
        row = {"thread": thread, "ns": ns, "checkpoint_id": checkpoint["id"], "parent_id": config["configurable"].get("checkpoint_id") or "",
               "kind": kind, "data": data, "meta_kind": meta_kind, "meta": meta}
        with self.lock:
            self.checkpoints[(thread, ns, checkpoint["id"])] = row
            self.unsaved.append((Checkpoint, row))
        return {"configurable": {"thread_id": thread, "checkpoint_ns": ns, "checkpoint_id": checkpoint["id"]}}

    def put_writes(self, config, writes, task_id, task_path=""):
        thread, ns = config["configurable"]["thread_id"], config["configurable"].get("checkpoint_ns", "")
        cid = config["configurable"]["checkpoint_id"]
        with self.lock:
            for i, (channel, value) in enumerate(writes):
                idx = WRITES_IDX_MAP.get(channel, i)
                key = (thread, ns, cid, task_id, idx)
                if idx >= 0 and key in self.writes:
                    continue
                kind, data = self.serde.dumps_typed(value)
                row = {"thread": thread, "ns": ns, "checkpoint_id": cid, "task_id": task_id, "idx": idx,
                       "channel": channel, "kind": kind, "value": data, "task_path": task_path}
                self.writes[key] = row
                self.unsaved.append((Write, row))

    def flush(self):
        """Into the tables: what was handed over since the last time. From the run's own thread only."""
        with self.lock:
            unsaved, self.unsaved = self.unsaved, []
        for model in (Checkpoint, Write):
            rows = [model(**row) for m, row in unsaved if m is model]
            if rows:
                model.objects.bulk_create(rows, ignore_conflicts=True)

    def delete_thread(self, thread_id):
        Checkpoint.objects.filter(thread=thread_id).delete()
        Write.objects.filter(thread=thread_id).delete()
        with self.lock:
            self.checkpoints = {k: v for k, v in self.checkpoints.items() if k[0] != thread_id}
            self.writes = {k: v for k, v in self.writes.items() if k[0] != thread_id}
            self.unsaved = [(m, r) for m, r in self.unsaved if r["thread"] != thread_id]
            self.loaded.discard(thread_id)

    def prune(self, thread_ids, *, strategy="keep_latest"):
        """Only the last checkpoint of a finished run is kept, to be looked at; its writes are no longer needed."""
        self.flush()
        for thread in thread_ids:
            if strategy == "delete":
                self.delete_thread(thread)
                continue
            for ns in set(Checkpoint.objects.filter(thread=thread).values_list("ns", flat=True)):
                newest = Checkpoint.objects.filter(thread=thread, ns=ns).order_by("-checkpoint_id").first()
                Checkpoint.objects.filter(thread=thread, ns=ns).exclude(pk=newest.pk).delete()
            Write.objects.filter(thread=thread).delete()
            with self.lock:
                self.loaded.discard(thread)
                self.checkpoints = {k: v for k, v in self.checkpoints.items() if k[0] != thread}
                self.writes = {k: v for k, v in self.writes.items() if k[0] != thread}
