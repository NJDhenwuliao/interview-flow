"""LangGraph saver scoped to one server-issued execution lease.

Full snapshots and pending writes implement the official saver contract. Credentials,
prompts and user bodies stay in business tables, never in graph channels.
"""
import base64
import json

from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple, WRITES_IDX_MAP
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Interrupt
from sqlalchemy import text


class ScopedCheckpointSaver(BaseCheckpointSaver):
    def __init__(self, engine, run_id, lease, thread_id):
        super().__init__(serde=JsonPlusSerializer(
            pickle_fallback=False, allowed_json_modules=(),
            allowed_msgpack_modules=[Interrupt],
        ))
        self.engine, self.run_id, self.lease, self.thread_id = engine, run_id, lease, thread_id

    def _rpc(self, op, data):
        if data.get("thread_id") != self.thread_id:
            raise ValueError("Checkpoint thread outside execution scope")
        with self.engine.begin() as c:
            c.execute(text("SET LOCAL statement_timeout='10s'"))
            return c.scalar(text("SELECT app.interview_checkpoint(:r,:l,:op,CAST(:d AS jsonb))"), {
                "r": self.run_id, "l": self.lease, "op": op, "d": json.dumps(data)})

    def _scope(self, config):
        values = config["configurable"]
        if values["thread_id"] != self.thread_id:
            raise ValueError("Wrong checkpoint thread")
        return {"thread_id": self.thread_id, "namespace": values.get("checkpoint_ns", ""),
                "checkpoint_id": values.get("checkpoint_id")}

    def _dump(self, value):
        kind, body = self.serde.dumps_typed(value)
        if kind == "pickle":
            raise ValueError("Pickle checkpoints are disabled")
        return {"type": kind, "data": base64.b64encode(body).decode("ascii")}

    def _load(self, value):
        if value["type"] not in ("json", "msgpack", "bytes", "null"):
            raise ValueError("Unsupported checkpoint serialization")
        return self.serde.loads_typed((value["type"], base64.b64decode(value["data"], validate=True)))

    def _config(self, row, parent=False):
        return {"configurable": {"thread_id": self.thread_id, "checkpoint_ns": row.get("namespace", ""),
                                 "checkpoint_id": row["parent_id" if parent else "checkpoint_id"]}}

    def _tuple(self, row, namespace):
        row = {**row, "namespace": namespace}
        return CheckpointTuple(
            config=self._config(row), checkpoint=self._load(row["payload"]),
            metadata=row["metadata"],
            parent_config=self._config(row, True) if row.get("parent_id") else None,
            pending_writes=[(w["task_id"], w["channel"], self._load(w["payload"])) for w in row.get("writes", [])],
        )

    def get_tuple(self, config):
        scope = self._scope(config)
        row = self._rpc("get", scope)
        return self._tuple(row, scope["namespace"]) if row else None

    def list(self, config, *, filter=None, before=None, limit=None):
        if config is None:
            config = {"configurable": {"thread_id": self.thread_id}}
        scope = self._scope(config)
        scope.update(before=before["configurable"].get("checkpoint_id") if before else None, limit=limit or 50)
        for row in self._rpc("list", scope):
            if filter and any(row["metadata"].get(k) != v for k, v in filter.items()):
                continue
            # list returns the same pending-write contract as get_tuple.
            result = self.get_tuple(self._config(row))
            if result:
                yield result

    def put(self, config, checkpoint, metadata, new_versions):
        scope = self._scope(config)
        scope.update(parent_id=scope["checkpoint_id"], checkpoint_id=checkpoint["id"],
                     payload=self._dump(checkpoint), metadata=dict(metadata))
        self._rpc("put", scope)
        return {"configurable": {"thread_id": self.thread_id, "checkpoint_ns": scope["namespace"],
                                 "checkpoint_id": checkpoint["id"]}}

    def put_writes(self, config, writes, task_id, task_path=""):
        scope = self._scope(config)
        scope.update(task_id=task_id, task_path=task_path, writes=[
            {"index": WRITES_IDX_MAP.get(channel, n), "channel": channel, "payload": self._dump(value)}
            for n, (channel, value) in enumerate(writes)])
        self._rpc("writes", scope)

    def delete_thread(self, thread_id):
        # Deletion is controlled by the session tombstone maintenance function.
        raise PermissionError("Use session deletion, not unrestricted checkpoint deletion")
