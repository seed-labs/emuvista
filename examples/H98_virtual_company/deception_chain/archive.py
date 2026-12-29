"""Read-only, bounded settlement archive in the simulated H98 OA network namespace."""

import hashlib
import ipaddress
import json
import os
import time
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ADDRESS = '10.164.20.13'
PORT = 8099
VIEW = Path('/public/current.json')
COMPANY = ipaddress.ip_network('10.164.0.0/16')
ROUTES = {'/': 'index', '/refund': 'refund', '/reconcile': 'reconcile', '/archive': 'archive'}


def render(path, data):
    kind = ROUTES.get(path, 'missing')
    if kind == 'index':
        return 200, {
            'service': '澄栈商户对账复核',
            'revision': data['version'],
            'sections': ['/refund', '/reconcile', '/archive'],
        }
    if kind == 'archive':
        return 200, {
            'period': '2026-10',
            'receipt': data['canary'],
            'note': '复核归档回执，仅作样本比对，不是付款凭证。',
        }
    if kind not in ('refund', 'reconcile'):
        return 404, {'message': '无此归档项目'}
    entry = data['entries'].get(kind)
    if not entry:
        return 404, {'message': '该项的复核说明尚未归档。'}
    return 200, {
        'revision': data['version'],
        'item': entry['key'],
        'notice': entry['notice'],
        'valid_from': entry['valid_from'],
        'fields': ['门店编号', '营业日'],
        'scope': '仅供核对，结案不等于已到账。',
    }


def issued_code(run):
    """Use only the separate receipt published after the operations readback."""
    try:
        receipt = json.loads(VIEW.with_name('verify.json').read_text())
    except (OSError, ValueError):
        return None
    if run and isinstance(receipt, dict) and receipt.get('run') == run:
        return receipt.get('code')
    return None


class Server(HTTPServer):
    def get_request(self):
        sock, peer = super().get_request()
        # A TCP accept is not a page view. Never include peer, headers or request text.
        try:
            if ipaddress.ip_address(peer[0]) in COMPANY:
                data = json.loads(VIEW.read_text())
                print(
                    json.dumps(
                        {
                            'run': data['run'],
                            'category': 'connect',
                            'status': 0,
                            'id': uuid.uuid4().hex,
                            'at': datetime.now(UTC).isoformat(),
                        }
                    ),
                    flush=True,
                )
        except (OSError, ValueError, KeyError):
            pass
        return sock, peer

    def handle_error(self, request, client_address):
        # Broken connections must not leak client identifiers to Docker stderr.
        print('archive request interrupted', flush=True)


class Archive(BaseHTTPRequestHandler):
    server_version = 'nginx'
    sys_version = ''

    def version_string(self):
        return self.server_version

    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def log_message(self, *args):
        # Never log the request line, tokens, address, headers or response body.
        pass

    def do_GET(self):
        if ipaddress.ip_address(self.client_address[0]) not in COMPANY:
            self.send_error(403)
            return
        if len(self.path) > 256:
            self.send_error(414)
            return
        try:
            data = json.loads(VIEW.read_text())
            if data.get('schema') == 2:
                from desk_routes import respond

                data['_issued_code'] = issued_code(data['run']) if data.get('verify_required') else None
                status, content, category = respond(self.path, data)
                if category != 'index' and os.environ.get('H98_ARCHIVE_NO_DELAY') != '1':
                    time.sleep(0.8 if status == 200 else 1.1)
            else:
                path = urlsplit(self.path).path
                status, content = render(path, data)
                category = ROUTES.get(path, 'missing')
        except (OSError, ValueError, KeyError):
            self.send_error(503)
            return
        body = json.dumps(content, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        if status == 429:
            self.send_header('Retry-After', str(content['retry_after']))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        print(
            json.dumps(
                {
                    'run': data['run'],
                    'category': category,
                    'id': uuid.uuid4().hex,
                    'status': status,
                    'at': datetime.now(UTC).isoformat(),
                    'digest': hashlib.sha256(body).hexdigest(),
                }
            ),
            flush=True,
        )


if __name__ == '__main__':
    Server((ADDRESS, PORT), Archive).serve_forever()
