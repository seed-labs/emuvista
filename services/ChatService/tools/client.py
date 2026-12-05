"""Tinode WebSocket transport and personal account authentication."""

import base64
from contextlib import contextmanager
import json
import uuid
from urllib.parse import urlencode

import websocket


class ChatRequestError(RuntimeError):
    def __init__(self, code):
        super().__init__('Chat request failed with status ' + str(code))
        self.code = code


def account_secret(account):
    return base64.b64encode((account['username'] + ':' + account['password']).encode()).decode()


def create_account(client, name, secret):
    return client.request('acc', {'user': 'new', 'scheme': 'basic', 'secret': secret,
                                  'login': True, 'desc': {'public': {'fn': name}}})


def ensure_account(client, name, secret):
    try:
        return create_account(client, name, secret)
    except ChatRequestError as error:
        if error.code != 409:
            raise
    return client.request('login', {'scheme': 'basic', 'secret': secret})


class Connection:
    def __init__(self, provider):
        url = provider['url'].replace('http://', 'ws://', 1)
        self.socket = websocket.create_connection(url + '/v0/channels?' + urlencode({
            'apikey': provider['apiKey']}), timeout=15, http_no_proxy=['*'])
        try:
            self.request('hi', {'ver': '0.25', 'ua': 'Emuvista Agent', 'lang': 'en'})
        except Exception:
            self.socket.close()
            raise

    def mark_read(self, topic, sequence):
        self.socket.send(json.dumps({'note': {'topic': topic, 'what': 'read', 'seq': sequence}}))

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
                    raise ChatRequestError(control['code'])
                return {'control': control, 'messages': messages}


@contextmanager
def connection(arguments, context, *, authenticate=True):
    providers = context.tool_config['chat']
    instance = arguments.get('instance') or next(iter(providers), None)
    if instance not in providers:
        raise ValueError('Chat instance is not configured for this agent')
    provider = providers[instance]
    account = context.accounts['chat']
    secret = account_secret(account)
    client = Connection(provider)
    try:
        if authenticate:
            login = client.request('login', {'scheme': 'basic', 'secret': secret})
            client.user_id = login['control']['params']['user']
        yield client, account, secret
    finally:
        client.socket.close()
