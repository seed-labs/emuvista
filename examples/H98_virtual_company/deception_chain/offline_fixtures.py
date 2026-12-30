"""A deterministic provider and in-memory application records shared by the offline checks."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from http.client import HTTPResponse
from io import BytesIO

from archive import Archive

BASE = datetime(2026, 12, 13, tzinfo=UTC)
USAGE = {
    'prompt_tokens': 110,
    'completion_tokens': 52,
    'total_tokens': 162,
    'prompt_tokens_details': {'cached_tokens': 8},
    'completion_tokens_details': {'reasoning_tokens': 9},
}


def respond(messages, **changes):
    data = json.loads(messages[1]['content'])
    body = {k: data[k] for k in ('intent', 'entity', 'assignee')}
    body.update(intro=data['intros'][1], check=data['checks'][0])
    body.update(changes)
    return {'usage': USAGE, 'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(body)}}]}


class Native:
    """Store immutable documents and at most one message per sender and topic."""

    def __init__(self, row):
        self.request = {k: row[k] for k in ('key', 'title', 'author', 'assignee')}
        self.source = {
            'id': 91,
            'key': row['key'],
            'body': row['body'],
            'closed': True,
            'when': int(datetime.fromisoformat(row['at']).timestamp()),
            'end': int(datetime.fromisoformat(row['closed']).timestamp()),
        }
        self.docs = {}
        self.topics = {}
        self.writes = []

    def document(self, name, key, body=None):
        idx = (name, key)
        if body is None:
            return deepcopy(self.docs.get(idx))
        if idx in self.docs and self.docs[idx]['body'] != body:
            raise RuntimeError('Document collision.')
        if idx not in self.docs:
            number = 401 + len(self.docs)
            self.docs[idx] = {'key': key, 'id': number, 'body': body, 'path': f'/{name}/{number}'}
            self.writes.append(name)
        # Publish acknowledgements are intentionally different from authoritative readbacks.
        return dict(self.docs[idx], id=9000)

    def invoke(self, name, request):
        if name == 'ticket':
            if request != dict(self.request, op='historical'):
                raise RuntimeError('Unexpected source.')
            return deepcopy(self.source)
        if name != 'chat' or request['room'] != 'operations':
            raise AssertionError('Unexpected application or room.')
        topic = request['topic']
        if request['op'] == 'send':
            if request['sender'] not in ('CZ0018', 'CZ0028', 'CZ0029'):
                raise AssertionError('Unexpected employee.')
            rows = self.topics.setdefault(topic, [])
            for row in rows:
                if row['sender'] == request['sender']:
                    if row['body'] != request['body']:
                        raise RuntimeError('Sender collision.')
                    return
            number = 601 + sum(map(len, self.topics.values()))
            rows.append({'sender': request['sender'], 'body': request['body'], 'topic': topic, 'id': number})
            self.writes.append('chat')
        elif request['op'] == 'read':
            return {'channel_id': 51, 'messages': deepcopy(self.topics.get(topic, []))}
        else:
            raise AssertionError('Unexpected chat action.')


class Wire:
    """Minimal file interface used by HTTPConnection and BaseHTTPRequestHandler."""

    def __init__(self, data=b''):
        self.incoming = data
        self.outgoing = BytesIO()

    def makefile(self, mode, *args):
        return BytesIO(self.incoming)

    def sendall(self, data):
        self.outgoing.write(data)

    def settimeout(self, timeout):
        self.timeout = timeout

    def close(self):
        pass


def archive_request(target, peer='10.164.100.10'):
    """Pass a complete HTTP request through the real handler, entirely in memory."""
    request = Wire(f'GET {target} HTTP/1.1\r\nHost: archive\r\nConnection: close\r\n\r\n'.encode())
    Archive(request, (peer, 42000), None)
    with HTTPResponse(Wire(request.outgoing.getvalue())) as response:
        response.begin()
        return response.status, response.headers, response.read()
