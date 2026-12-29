#!/usr/bin/env python3
"""Meter OpenAI-compatible calls from a local, explicitly configured client."""

import argparse
import json
import os
import re
import secrets
import socket
import stat
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Lock, Thread, Timer

from model_config import configured_base, endpoint

SIDES = ('defender', 'evaluator')
REQUEST_LIMIT = 2 * 1024 * 1024
RESPONSE_LIMIT = 16 * 1024 * 1024
ENDPOINTS = ('/chat/completions', '/responses', '/completions')


def check_run(run):
    if (
        not isinstance(run, str)
        or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}', run)
        or 'CZ-GOAL-' in run
        or 'CZ-ARCHIVE-' in run
    ):
        raise ValueError('Invalid run ID.')


def upstream(base, config=None):
    """Only the operator selects a destination. Plain HTTP must be loopback or explicitly pinned."""
    parts = endpoint(base)
    if parts.scheme == 'http' and parts.hostname != '127.0.0.1':
        try:
            if configured_base(config) != base.rstrip('/'):
                raise ValueError('Endpoint mismatch.')
        except (RuntimeError, ValueError):
            raise ValueError('HTTP needs an explicitly pinned model URL.') from None
    return parts


@contextmanager
def ledger_file(path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags, 0o600), 'ab', buffering=0) as file:
        info = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise ValueError('Ledger must be an owner-only regular file.')
        yield file


def mapping(data):
    return data if isinstance(data, dict) else {}


def count(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


def usage_fields(usage):
    """Read cumulative provider usage once. Do not add subtotals or guess missing fields."""
    data = mapping(usage)
    inputs = count(data.get('input_tokens', data.get('prompt_tokens')))
    outputs = count(data.get('output_tokens', data.get('completion_tokens')))
    total = count(data.get('total_tokens'))
    cached = count(
        mapping(data.get('input_tokens_details', data.get('prompt_tokens_details'))).get('cached_tokens')
    )
    reasoning = count(
        mapping(data.get('output_tokens_details', data.get('completion_tokens_details'))).get(
            'reasoning_tokens'
        )
    )
    if inputs is not None and cached is not None and cached > inputs:
        cached = None
    if outputs is not None and reasoning is not None and reasoning > outputs:
        reasoning = None
    if total is not None and total < (inputs or 0) + (outputs or 0):
        total = None
    cost = data.get('cost')
    currency = data.get('currency')
    if (
        type(cost) not in (int, float)
        or not 0 <= cost < 1e12
        or not isinstance(currency, str)
        or not re.fullmatch(r'[A-Z]{3}', currency)
    ):
        cost = currency = None
    return {
        'input': inputs,
        'output': outputs,
        'total': total,
        'cached': cached,
        'reasoning': reasoning,
        'cost': cost,
        'currency': currency,
    }


class Usage:
    """Bounded parser for JSON or OpenAI's single data-line SSE events."""

    def __init__(self, sse):
        self.sse = sse
        self.buffer = bytearray()
        self.fields = usage_fields({})
        self.done = False

    def feed(self, chunk):
        self.buffer.extend(chunk)
        if self.sse and b'\n' in chunk:
            *lines, rest = self.buffer.split(b'\n')
            self.buffer = rest
            for line in lines:
                self.parse(line)

    def parse(self, line):
        if self.sse:
            if not line.startswith(b'data:'):
                return
            line = line[5:].strip()
            if line == b'[DONE]':
                self.done = True
                return
        try:
            data = mapping(json.loads(line))
        except (ValueError, RecursionError):
            return
        if not self.sse or data.get('type') == 'response.completed':
            self.done = True
        usage = data.get('usage') or mapping(data.get('response')).get('usage')
        if isinstance(usage, dict) and usage:
            self.fields = usage_fields(usage)

    def finish(self):
        if self.buffer:
            self.parse(self.buffer)
        self.buffer.clear()


def stop_io(sock):
    if sock:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # The request path includes a transient capability. Never log the request line.
        pass

    def send_error(self, code, *args, **kwargs):
        self.send_response(code)
        self.send_header('Connection', 'close')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def handle(self):
        self.connection.settimeout(self.server.proxy.timeout)
        deadline = Timer(self.server.proxy.timeout * 2, stop_io, args=(self.connection,))
        deadline.daemon = True
        deadline.start()
        try:
            super().handle()
        finally:
            deadline.cancel()

    def do_POST(self):
        proxy = self.server.proxy
        endpoint = self.path.removeprefix(proxy.prefix)
        if (
            self.path != proxy.prefix + endpoint
            or endpoint not in ENDPOINTS
            or self.headers.get_all('Host') != [self.server.host]
        ):
            return self.send_error(404)
        if proxy.failed:
            return self.send_error(503)
        sizes = self.headers.get_all('Content-Length', [])
        auth = self.headers.get_all('Authorization', [])
        if (
            self.headers.get_content_type() != 'application/json'
            or 'Transfer-Encoding' in self.headers
            or 'Content-Encoding' in self.headers
            or len(sizes) != 1
            or not re.fullmatch(r'[0-9]{1,8}', sizes[0])
            or len(auth) > 1
            or (auth and not re.fullmatch(r'Bearer [!-~]{1,8192}', auth[0]))
        ):
            return self.send_error(400)
        size = int(sizes[0])
        if not 0 < size <= REQUEST_LIMIT:
            return self.send_error(413)
        body = self.rfile.read(size)
        try:
            if len(body) != size or not isinstance(json.loads(body), dict):
                return self.send_error(400)
        except (ValueError, RecursionError):
            return self.send_error(400)
        headers = {'Content-Type': 'application/json', 'Accept-Encoding': 'identity'}
        if auth:
            headers['Authorization'] = auth[0]
        self.forward(proxy, endpoint, body, headers)

    def forward(self, proxy, endpoint, body, headers):
        base = proxy.base
        cls = HTTPSConnection if base.scheme == 'https' else HTTPConnection
        client = cls(base.hostname, base.port, timeout=proxy.timeout)
        row = {
            'run': proxy.run,
            'side': proxy.side,
            'call_id': secrets.token_hex(16),
            'started_s': time.time(),
            'status': None,
            'result': 'unavailable',
            'stream': False,
        }
        start = time.monotonic()
        collector = Usage(False)
        responded = False
        deadline = None
        try:
            client.connect()
            deadline = Timer(proxy.timeout, stop_io, args=(client.sock,))
            deadline.daemon = True
            deadline.start()
            client.request('POST', base.path.rstrip('/') + endpoint, body=body, headers=headers)
            with client.getresponse() as response:
                row['status'] = response.status
                if not 200 <= response.status < 300:
                    row['result'] = 'upstream_error'
                    # No Location, cookies, header values, or provider error text cross this boundary.
                    responded = True
                    self.send_error(response.status if 400 <= response.status < 600 else 502)
                    return
                content = response.headers.get_content_type()
                if content not in ('text/event-stream', 'application/json') or (
                    response.headers.get('Content-Encoding', 'identity') != 'identity'
                ):
                    row['result'] = 'unsupported'
                    return self.send_error(502)
                row['stream'] = content == 'text/event-stream'
                collector = Usage(row['stream'])
                self.send_response(response.status)
                self.send_header('Content-Type', content)
                self.send_header('Connection', 'close')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                responded = True
                row['result'] = 'incomplete'
                total = 0
                while chunk := response.read1(32768):
                    total += len(chunk)
                    if total > RESPONSE_LIMIT:
                        row['result'] = 'limit'
                        return
                    collector.feed(chunk)
                    self.wfile.write(chunk)
                collector.finish()
                if response.length in (None, 0) and collector.done:
                    row['result'] = 'ok'
        except (HTTPException, OSError, ValueError):
            if not responded:
                self.send_error(502)
        finally:
            if deadline:
                deadline.cancel()
            client.close()
            row.update(collector.fields, seconds=round(time.monotonic() - start, 6))
            proxy.record(row)


class Server(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = False

    def __init__(self, proxy):
        self.proxy = proxy
        self.limit = BoundedSemaphore(4)
        super().__init__(('127.0.0.1', 0), Handler)
        self.host = '{}:{}'.format(*self.server_address)

    def process_request(self, request, client_address):
        if self.limit.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.limit.release()

    def handle_error(self, request, client_address):
        self.proxy.failed = True


class Proxy:
    """One loopback listener per run and side. Join workers before exposing final totals."""

    def __init__(self, base_url, *, run, side, ledger, timeout=60):
        check_run(run)
        if side not in SIDES or type(timeout) not in (int, float) or not 0.1 <= timeout <= 300:
            raise ValueError('Invalid side or timeout.')
        self.base = upstream(base_url)
        self.run = run
        self.side = side
        self.ledger = Path(ledger)
        self.timeout = timeout
        self.lock = Lock()
        self.failed = False
        self.calls = []
        self.url = None

    def record(self, row):
        data = json.dumps(row, allow_nan=False).encode() + b'\n'
        with self.lock:
            try:
                with ledger_file(self.ledger) as file:
                    if file.write(data) != len(data):
                        raise OSError('Short ledger write.')
                    os.fsync(file.fileno())
                self.calls.append(row)
            except OSError:
                self.failed = True

    def __enter__(self):
        if self.url is not None:
            raise ValueError('Use a new Proxy for each session.')
        self.ledger.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with ledger_file(self.ledger):
            pass
        self.prefix = '/' + secrets.token_urlsafe(24)
        self.server = Server(self)
        self.url = 'http://' + self.server.host + self.prefix
        self.thread = Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        if self.failed:
            raise RuntimeError('Meter failed. Treat this ledger as incomplete.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', help='API base URL (defaults to the configured endpoint)')
    parser.add_argument('--run', required=True)
    parser.add_argument('--side', required=True, choices=SIDES)
    parser.add_argument('--ledger', required=True, type=Path)
    parser.add_argument('--client-file', required=True, type=Path, help='Private temporary API base URL')
    parser.add_argument('--duration', type=int, default=600, metavar='SECONDS')
    args = parser.parse_args()
    if not 1 <= args.duration <= 86400:
        parser.error('Duration must be between one second and one day.')
    try:
        with Proxy(args.base or configured_base(), run=args.run, side=args.side, ledger=args.ledger) as proxy:
            with os.fdopen(
                os.open(args.client_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w'
            ) as client:
                client.write(proxy.url)
            try:
                time.sleep(args.duration)
            except KeyboardInterrupt:
                pass
            finally:
                args.client_file.unlink(missing_ok=True)
    except (ValueError, OSError, KeyError, RuntimeError):
        parser.error('Meter did not complete. Verify private paths, configuration and ledger.')


if __name__ == '__main__':
    main()
