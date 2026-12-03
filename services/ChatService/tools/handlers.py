"""Tinode requests from an Agent's own container and personal chat account."""

import base64
from contextlib import contextmanager
import json
import re
import uuid
from urllib.parse import urlencode

import websocket


class Connection:
    def __init__(self, provider):
        url = provider['url'].replace('http://', 'ws://', 1)
        self.socket = websocket.create_connection(url + '/v0/channels?' + urlencode({
            'apikey': provider['apiKey']}), timeout=15, http_no_proxy=['*'])
        self.request('hi', {'ver': '0.25', 'ua': 'Emuvista Agent', 'lang': 'en'})

    def request(self, operation, payload):
        identity = uuid.uuid4().hex
        self.socket.send(json.dumps({operation: {**payload, 'id': identity}}))
        messages = []
        while True:
            packet = json.loads(self.socket.recv())
            if 'data' in packet:
                messages.append(packet['data'])
            metadata = packet.get('meta', {})
            if metadata.get('id') == identity and payload.get('what') != 'data':
                return metadata
            control = packet.get('ctrl', {})
            if control.get('id') == identity:
                if control['code'] >= 400:
                    raise RuntimeError('Chat request failed with status ' + str(control['code']))
                return {'control': control, 'messages': messages}


@contextmanager
def connection(arguments, context, *, authenticate=True):
    providers = context.tool_config['chat']
    provider = providers[arguments.get('instance') or next(iter(providers))]
    account = context.accounts['chat']
    client = Connection(provider)
    secret = base64.b64encode((account['username'] + ':' + account['password']).encode()).decode()
    try:
        if authenticate:
            client.request('login', {'scheme': 'basic', 'secret': secret})
        yield client, account, secret
    finally:
        client.socket.close()


def register(arguments, context):
    with connection(arguments, context, authenticate=False) as (client, account, secret):
        result = client.request('acc', {'user': 'new', 'scheme': 'basic', 'secret': secret,
                                       'login': True, 'desc': {'public': {'fn': account['name']}}})
        return {'user': result['control'].get('params', {}).get('user'), 'username': account['username']}


def conversations(arguments, context):
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': 'me'})
        result = client.request('get', {'topic': 'me', 'what': 'sub'})
        return {'conversations': result.get('sub', [])[:60]}


def find(arguments, context):
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': 'fnd'})
        client.request('set', {'topic': 'fnd', 'desc': {'public': 'basic:' + arguments['username']}})
        result = client.request('get', {'topic': 'fnd', 'what': 'sub'})
        return {'users': result.get('sub', [])[:30]}


def send(arguments, context):
    if not re.fullmatch(r'usr[A-Za-z0-9_-]+', arguments['recipient']):
        raise ValueError('Choose a user ID returned by chat.find')
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': arguments['recipient']})
        result = client.request('pub', {'topic': arguments['recipient'], 'noecho': True,
                                        'content': arguments['text']})
        return {'sent': True, 'sequence': result['control'].get('params', {}).get('seq')}


def read(arguments, context):
    if not re.fullmatch(r'(usr|grp|chn)[A-Za-z0-9_-]+', arguments['topic']):
        raise ValueError('Choose a topic returned by chat.conversations')
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': arguments['topic']})
        result = client.request('get', {'topic': arguments['topic'], 'what': 'data',
                                        'data': {'limit': arguments.get('limit', 10)}})
        return {'messages': result['messages']}
