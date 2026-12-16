"""Command input and Monitor output for device scripts."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from .outcome import ToolOutcomeError
from .redaction import Redactor


def device_settings():
    return json.loads(Path('/etc/emuvista-agent/config.json').read_text())


def command_arguments(description, commands):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('command', choices=commands)
    parser.add_argument('--args', default='{}', help='JSON object. Use - to read from standard input.')
    parsed = parser.parse_args()
    try:
        arguments = json.load(sys.stdin) if parsed.args == '-' else json.loads(parsed.args)
        if not isinstance(arguments, dict):
            raise ValueError('Expected a JSON object')
    except ValueError:
        parser.error('Provide a valid JSON object')
    return parsed.command, arguments


class Observation:
    """Record one operation using the Monitor event format."""

    def __init__(self, settings, tool, arguments):
        self._settings = settings
        self._tool = tool
        self._redactor = Redactor(settings, arguments)
        self._run_id = os.environ.get('DSH_EMUVISTA_RUN_ID')
        self._call_id = uuid4().hex
        self._started = monotonic()
        self._record('tool_started', arguments=arguments)

    def _record(self, event, **fields):
        if self._run_id:
            entry = dict(self._redactor.clean(fields), event=event, agent=self._settings['identity'],
                         run_id=self._run_id, call_id=self._call_id, tool=self._tool, source='agent',
                         detail_version=2, timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds'))
            with open(self._settings['framework']['log_path'], 'ab', buffering=0) as log:
                log.write((json.dumps(entry, allow_nan=False) + '\n').encode())

    def success(self, result, *, show_verification_codes=False):
        # Only the resident's command output can include codes. Always redact the log.
        self._record('tool_finished', status='success', result=result,
                     duration_ms=round((monotonic() - self._started) * 1000))
        output = self._redactor.clean(result, show_verification_codes=show_verification_codes)
        print(json.dumps(output, ensure_ascii=False, allow_nan=False))
        return 0

    def failure(self, error, *, hint=None):
        result = error.result if isinstance(error, ToolOutcomeError) else {'error': str(error)}
        if hint:
            result = {**result, 'hint': hint}
        status = 'denied' if isinstance(error, PermissionError) or result.get('outcome') == 'rejected' else 'error'
        self._record('tool_failed', status=status, error=str(error), result=result,
                     duration_ms=round((monotonic() - self._started) * 1000))
        print(json.dumps(self._redactor.clean(result), ensure_ascii=False, allow_nan=False))
        return 1
