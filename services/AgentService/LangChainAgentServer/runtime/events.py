"""Timestamped LangGraph events for local observation."""

from datetime import datetime, timezone
import json
import threading
import uuid

from .redaction import Redactor


class JsonEvents(Redactor):
    def __init__(self, identity, configuration):
        super().__init__(configuration)
        self.identity = identity
        self.run_id = uuid.uuid4().hex
        self.lock = threading.Lock()

    def __call__(self, event, **fields):
        # The LangChain launch command redirects stdout to agent.log.
        with self.lock:
            payload = self.clean(fields)
            payload.update(agent=self.identity, event=event, run_id=self.run_id,
                           timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds'))
            print(json.dumps(payload, allow_nan=False), flush=True)
