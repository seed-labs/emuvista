"""Timestamped LangGraph events for local observation."""

from datetime import datetime, timezone
import json
import threading
import uuid

from .redaction import Redactor


class JsonEvents(Redactor):
    def __init__(self, identity, configuration, *, run_id=None, log_path=None):
        super().__init__(configuration)
        self.identity = identity
        self.run_id = run_id or uuid.uuid4().hex
        self.log_path = log_path
        self.sequence = 0
        self.lock = threading.Lock()

    def __call__(self, event, **fields):
        with self.lock:
            self.sequence += 1
            payload = self.clean(fields)
            payload.update(agent=self.identity, event=event, run_id=self.run_id,
                           sequence=self.sequence,
                           timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds'))
            line = json.dumps(payload, allow_nan=False)
            if self.log_path is None:
                print(line, flush=True)
            else:
                with open(self.log_path, 'ab', buffering=0) as output:
                    output.write((line + '\n').encode())


def result_summary(value):
    """Compact outcome alongside the full, sanitized tool observation."""
    if isinstance(value, dict):
        public = ('state', 'balanceMinor', 'currency', 'sent', 'recipient',
                  'reachable', 'ready', 'status', 'agent', 'hostname')
        summary = {key: value[key] for key in public if key in value and
                   (value[key] is None or isinstance(value[key], (str, int, float, bool)))}
        if isinstance(value.get('addresses'), list):
            summary['addresses'] = [item for item in value['addresses']
                                    [:20] if isinstance(item, str)]
        return summary or {'keys': list(value)[:20]}
    if isinstance(value, list):
        return {'items': len(value)}
    return {'type': type(value).__name__}
