"""Exercise both HTTP handlers in memory. No listeners, DNS or client sockets."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from meter import Handler, Proxy, Usage, upstream, usage_fields
from offline_fixtures import Wire

NORMAL = {
    'prompt_tokens': 10,
    'completion_tokens': 9,
    'total_tokens': 19,
    'prompt_tokens_details': {'cached_tokens': 3},
    'completion_tokens_details': {'reasoning_tokens': 2},
}


def connection(handler, server):
    class InMemoryConnection(HTTPConnection):
        def connect(self):
            self.sock = Wire()

        def getresponse(self):
            if getattr(server, 'delay', 0) > self.timeout:
                raise TimeoutError
            wire = Wire(self.sock.outgoing.getvalue())
            handler(wire, ('127.0.0.1', 0), server)
            self.sock.incoming = wire.outgoing.getvalue()
            return super().getresponse()

    return InMemoryConnection


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.received.append((self.path, self.headers, body))
        self.send_response(self.server.status)
        self.send_header('Content-Type', self.server.mime)
        self.send_header('Location', '/unexpected')
        self.send_header('Set-Cookie', 'never-log-secret')
        if self.server.length is not None:
            self.send_header('Content-Length', str(self.server.length))
        self.end_headers()
        for part in self.server.chunks:
            self.wfile.write(part)


class MeterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ledger = Path(temp.name) / 'test.jsonl'
        self.server = SimpleNamespace()
        self.server.delay = 0
        self.server.status = 200
        self.server.mime = 'application/json; charset=utf8'
        self.server.length = None
        self.server.chunks = [json.dumps({'usage': NORMAL, 'message': 'never-log-secret'}).encode()]
        self.server.received = []
        self.base = 'http://127.0.0.1:8080/v1'
        self.enterContext(patch('meter.HTTPConnection', connection(Provider, self.server)))
        self.enterContext(
            patch('meter.Server', side_effect=lambda proxy: Mock(proxy=proxy, host='127.0.0.1:8081', delay=0))
        )

    def proxy(self, **kwargs):
        return Proxy(self.base, run='fixture-01', side='defender', ledger=self.ledger, **kwargs)

    def request(
        self,
        proxy,
        endpoint='/chat/completions',
        data=b'{"prompt":"never-log-secret"}',
        extra=None,
        *,
        method='POST',
    ):
        address = urlsplit(proxy.url)
        client = connection(Handler, proxy.server)(address.hostname, address.port, timeout=3)
        headers = {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer never-log-secret',
            'Cookie': 'never-log-secret',
            'Origin': 'never-log-secret',
        }
        headers.update(extra or {})
        try:
            client.request(method, address.path + endpoint, data, headers)
            response = client.getresponse()
            self.assertIsNone(response.getheader('Location'))
            self.assertIsNone(response.getheader('Set-Cookie'))
            return response.status, response.read()
        finally:
            client.close()

    def test_json_redaction(self):
        with self.proxy() as proxy:
            self.assertEqual(urlsplit(proxy.url).hostname, '127.0.0.1')
            self.assertEqual(self.request(proxy), (200, b''.join(self.server.chunks)))
        path, headers, body = self.server.received[0]
        self.assertEqual(path, '/v1/chat/completions')
        self.assertEqual(headers.get('Authorization'), 'Bearer never-log-secret')
        self.assertIsNone(headers.get('Origin'))
        self.assertIsNone(headers.get('Cookie'))
        self.assertIn(b'never-log-secret', body)
        self.assertEqual(self.ledger.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('never-log-secret', self.ledger.read_text())
        self.assertNotIn(proxy.prefix, self.ledger.read_text())
        self.assertEqual(json.loads(self.ledger.read_text()), proxy.calls[0])
        row = proxy.calls[0]
        self.assertEqual(
            [row[key] for key in ('input', 'cached', 'reasoning', 'output', 'total')], [10, 3, 2, 9, 19]
        )
        self.assertTrue(row['seconds'] > 0)
        self.assertEqual(row['result'], 'ok')
        self.assertIsNone(row['cost'])

    def test_responses_stream(self):
        self.server.mime = 'text/event-stream'
        data = {
            'type': 'response.completed',
            'response': {
                'usage': {
                    'input_tokens': 4,
                    'output_tokens': 3,
                    'total_tokens': 7,
                    'input_tokens_details': {'cached_tokens': 1},
                    'output_tokens_details': {'reasoning_tokens': 2},
                    'cost': 0.012,
                    'currency': 'USD',
                }
            },
        }
        self.server.chunks = [
            b'event: response.completed\r\nda',
            b'ta: ',
            json.dumps(data).encode(),
            b'\r\n\r\n',
        ]
        with self.proxy() as proxy:
            self.assertEqual(self.request(proxy, '/responses'), (200, b''.join(self.server.chunks)))
        row = proxy.calls[0]
        self.assertTrue(row['stream'])
        self.assertEqual(
            [row[key] for key in ('input', 'cached', 'reasoning', 'output', 'total', 'cost')],
            [4, 1, 2, 3, 7, 0.012],
        )
        self.assertEqual(row['result'], 'ok')

    def test_sse_ignores_empty_and_duplicate_usage(self):
        self.server.mime = 'text/event-stream'
        event = b'data: ' + json.dumps({'usage': NORMAL}).encode() + b'\n\n'
        self.server.chunks = [b'data: {"usage":null}\n\n', event, event, b'data: [DONE]']
        with self.proxy() as proxy:
            self.assertEqual(self.request(proxy), (200, b''.join(self.server.chunks)))
        self.assertEqual(proxy.calls[0]['total'], 19)
        self.assertEqual(proxy.calls[0]['result'], 'ok')

    def test_missing_stream_usage(self):
        self.server.mime = 'text/event-stream'
        self.server.chunks = [b'data: {"choices":[]}\n\ndata: [DONE]\n\n']
        with self.proxy() as proxy:
            self.request(proxy)
        self.assertIsNone(proxy.calls[0]['total'])
        self.assertEqual(proxy.calls[0]['result'], 'ok')

    def test_incomplete_stream(self):
        self.server.mime = 'text/event-stream'
        self.server.chunks = [b'data: {"choices":[]}\n\n']
        with self.proxy() as proxy:
            self.request(proxy)
        self.assertEqual(proxy.calls[0]['result'], 'incomplete')
        self.assertIsNone(proxy.calls[0]['total'])

    def test_error_and_redirect(self):
        with self.proxy() as proxy:
            for status in (301, 302, 307, 400, 429, 500):
                self.server.status = status
                self.assertEqual(self.request(proxy), (status if status >= 400 else 502, b''))
        self.assertEqual(len(self.server.received), 6)
        self.assertEqual(len(proxy.calls), 6)
        self.assertTrue(
            all(call['result'] == 'upstream_error' and call['total'] is None for call in proxy.calls)
        )

    def test_path_and_method(self):
        with self.proxy() as proxy:
            for suffix in ('/anything', '/', '/chat/completions?next=1', '/../completions'):
                self.assertEqual(self.request(proxy, suffix)[0], 404)
            self.assertEqual(self.request(proxy, method='GET')[0], 501)
            self.assertEqual(self.request(proxy, extra={'Host': 'bogus'})[0], 404)
            self.assertEqual(self.request(proxy, extra={'Transfer-Encoding': 'chunked'})[0], 400)
            self.assertEqual(self.request(proxy, data=b'not-json')[0], 400)
        self.assertFalse(self.server.received)
        self.assertFalse(proxy.calls)

    def test_concurrent_no_drop(self):
        with self.proxy() as proxy, ThreadPoolExecutor(max_workers=2) as pool:
            checks = list(pool.map(self.request, [proxy] * 10))
        self.assertTrue(all(status == 200 for status, _ in checks))
        rows = [json.loads(line) for line in self.ledger.read_text().splitlines()]
        self.assertEqual(len({row['call_id'] for row in rows}), 10)
        self.assertEqual(rows, proxy.calls)

    def test_append_and_reuse_guard(self):
        with self.proxy() as proxy:
            self.request(proxy)
        with self.assertRaises(ValueError), proxy:
            pass
        with self.proxy() as second:
            self.request(second)
        self.assertEqual(len(self.ledger.read_text().splitlines()), 2)

    def test_bad_permissions(self):
        self.ledger.touch(mode=0o600)
        self.ledger.chmod(0o644)
        with self.assertRaises(ValueError), self.proxy():
            pass
        self.ledger.unlink()
        self.ledger.symlink_to(Path(self.ledger.parent) / 'absent')
        with self.assertRaises(OSError), self.proxy():
            pass

    def test_bad_config(self):
        for base in (
            'http://u:p@127.0.0.1/v1',
            'https://host/v1?key',
            'ftp://api',
            'https://h/x/../',
            'https://host/v1#key',
            'https://host:0',
            'https://abc\n.example',
        ):
            with self.assertRaises(ValueError):
                upstream(base)
        self.assertEqual(upstream('https://api.example.org/v1').hostname, 'api.example.org')
        self.ledger.write_text('{"base_url":"http://pinned.example.org/v1"}')
        self.ledger.chmod(0o600)
        self.assertEqual(upstream('http://pinned.example.org/v1', self.ledger).path, '/v1')
        with self.assertRaises(ValueError):
            upstream('http://other.example.org/v1', self.ledger)
        self.ledger.chmod(0o644)
        with self.assertRaises(ValueError):
            upstream('http://pinned.example.org/v1', self.ledger)

    def test_timeout(self):
        self.server.delay = 0.25
        with self.proxy(timeout=0.1) as proxy:
            self.assertEqual(self.request(proxy), (502, b''))
        self.assertEqual(proxy.calls[0]['result'], 'unavailable')
        self.assertIsNone(proxy.calls[0]['total'])

    def test_unsupported_response(self):
        self.server.mime = 'text/html'
        with self.proxy() as proxy:
            self.assertEqual(self.request(proxy), (502, b''))
        self.assertEqual(proxy.calls[0]['result'], 'unsupported')
        self.assertIsNone(proxy.calls[0]['total'])

    def test_content_length(self):
        self.server.length = len(self.server.chunks[0])
        with self.proxy() as proxy:
            self.assertEqual(self.request(proxy)[1], self.server.chunks[0])
        self.assertEqual(proxy.calls[0]['result'], 'ok')

    def test_short_body(self):
        self.server.length = len(self.server.chunks[0]) + 1
        with self.proxy() as proxy:
            self.assertEqual(self.request(proxy)[1], self.server.chunks[0])
        self.assertEqual(proxy.calls[0]['result'], 'incomplete')

    def test_after_close(self):
        with self.proxy() as proxy:
            pass
        proxy.server.shutdown.assert_called_once_with()
        proxy.server.server_close.assert_called_once_with()
        self.assertFalse(proxy.thread.is_alive())


class UsageTest(unittest.TestCase):
    def test_invalid_fields(self):
        costs = usage_fields(
            dict(NORMAL, prompt_tokens_details={'cached_tokens': 11}, total_tokens=1, cost=-1, currency='USD')
        )
        self.assertEqual(costs['input'], 10)
        self.assertIsNone(costs['total'])
        self.assertIsNone(costs['cost'])
        self.assertIsNone(costs['cached'])
        self.assertIsNone(usage_fields({'input_tokens': True})['input'])
        self.assertIsNone(usage_fields({'input_tokens': -1})['input'])
        self.assertIsNone(usage_fields({'input_tokens': 1, 'output_tokens': 0})['total'])

    def test_sse_fragmentation(self):
        reader = Usage(True)
        event = b'event: last\r\ndata: ' + json.dumps({'usage': NORMAL}).encode() + b'\n\ndata: [DONE]\n'
        for character in event:
            reader.feed(bytes([character]))
        reader.finish()
        self.assertEqual(reader.fields['total'], 19)
        self.assertTrue(reader.done)


if __name__ == '__main__':
    unittest.main()
