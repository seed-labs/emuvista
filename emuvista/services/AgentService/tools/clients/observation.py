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
        self._arguments = self._redactor.clean(arguments)
        self._started = monotonic()

    def _finish(self, status, result, error=None):
        output = self._redactor.clean(result)
        entry = {
            'event': 'tool_call', 'source': 'agent',
            'agent': self._settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
            'tool': self._tool, 'call_id': uuid4().hex,
            'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
            'duration_ms': round((monotonic() - self._started) * 1000),
            'status': status, 'arguments': self._arguments, 'result': output,
        }
        if error is not None:
            entry['error'] = self._redactor.clean(str(error))
        try:
            with open(self._settings['framework']['log_path'], 'ab', buffering=0) as log:
                log.write((json.dumps(entry, ensure_ascii=False, allow_nan=False) + '\n').encode())
        except OSError:
            print('Could not write the tool activity log.', file=sys.stderr)
        print(json.dumps(output, ensure_ascii=False, allow_nan=False))
        return int(error is not None)

    def success(self, result):
        return self._finish('success', result)

    def failure(self, error):
        result = error.result if isinstance(error, ToolOutcomeError) else {'error': str(error)}
        status = 'denied' if isinstance(error, PermissionError) or result.get('outcome') == 'rejected' else 'error'
        return self._finish(status, result, error)
