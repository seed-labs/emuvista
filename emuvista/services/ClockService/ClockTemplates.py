"""HTTP clock server files."""

from typing import Dict

ClockFileTemplates: Dict[str, str] = {}

ClockFileTemplates['server.py'] = r'''from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from time import sleep, time

ORIGIN = Path('/run/world-clock/origin.json')


def timestamp():
    now = datetime.now(timezone.utc)
    if ORIGIN.is_file():
        origin = json.loads(ORIGIN.read_text())
        now = datetime.fromisoformat(origin['start']) + timedelta(seconds=time() - origin['epoch'])
    return json.dumps({'time': now.isoformat()}).encode()


class ClockHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/ticks':
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.end_headers()
            # Only the clock defines the cadence. At 1x one simulated minute takes 60 s.
            try:
                while True:
                    self.wfile.write(timestamp() + b'\n')
                    sleep(60)
            except ConnectionError:
                return
        elif self.path == '/time':
            payload = timestamp()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_error(404)


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 8080), ClockHandler).serve_forever()
'''
