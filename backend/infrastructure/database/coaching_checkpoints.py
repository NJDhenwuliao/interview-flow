import json
from sqlalchemy import text
from backend.infrastructure.database.checkpoints import ScopedCheckpointSaver


class CoachingCheckpointSaver(ScopedCheckpointSaver):
    """Same serialization contract, a separate job-lease scoped RPC."""
    def _rpc(self, op, data):
        if data.get('thread_id') != self.thread_id:
            raise ValueError('Checkpoint outside task scope')
        with self.engine.begin() as c:
            return c.scalar(text('SELECT app.coaching_checkpoint(:r,:l,:op,CAST(:d AS jsonb))'),
                {'r':self.run_id,'l':self.lease,'op':op,'d':json.dumps(data)})
