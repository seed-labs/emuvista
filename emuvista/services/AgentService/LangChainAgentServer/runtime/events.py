"""Timestamped LangGraph events for local observation."""

from datetime import datetime, timezone
import json
import threading
import uuid


class JsonEvents:
    def __init__(self, identity):
        self.identity = identity
        self.run_id = uuid.uuid4().hex
        self.lock = threading.Lock()

    def __call__(self, event, **fields):
        # The LangChain launch command redirects stdout to agent.log.
        with self.lock:
            fields.update(agent=self.identity, event=event, run_id=self.run_id,
                           timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds'))
            print(json.dumps(fields, allow_nan=False, default=str), flush=True)
