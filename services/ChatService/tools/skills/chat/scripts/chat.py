#!/opt/emuvista-agent/venv/bin/python -I
"""Tinode requests from an Agent's own container and personal chat account."""

import base64
from contextlib import contextmanager
import json
from pathlib import Path
import re
import uuid
from urllib.parse import urlencode

import websocket
from emuvista_agent.outcome import ToolOutcomeError
from emuvista_agent.observation import Observation, command_arguments, device_settings


USER_ID = re.compile(r'usr[A-Za-z0-9_-]+')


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
def connection(provider, account, *, authenticate=True):
    client = Connection(provider)
    secret = base64.b64encode((account['username'] + ':' + account['password']).encode()).decode()
    try:
        if authenticate:
            client.request('login', {'scheme': 'basic', 'secret': secret})
        yield client, account, secret
    finally:
        client.socket.close()


def register(arguments, provider, account):
    with connection(provider, account, authenticate=False) as (client, account, secret):
        result = client.request('acc', {'user': 'new', 'scheme': 'basic', 'secret': secret,
                                       'login': True, 'desc': {'public': {'fn': account['name']}}})
        return {'user': result['control'].get('params', {}).get('user'), 'username': account['username']}


def conversations(arguments, provider, account):
    with connection(provider, account) as (client, _, _):
        client.request('sub', {'topic': 'me'})
        result = client.request('get', {'topic': 'me', 'what': 'sub'})
        return {'conversations': result.get('sub', [])[:60]}


def lookup(client, username):
    client.request('sub', {'topic': 'fnd'})
    client.request('set', {'topic': 'fnd', 'desc': {'public': 'basic:' + username}})
    result = client.request('get', {'topic': 'fnd', 'what': 'sub'})
    return result.get('sub', [])[:30]


def find(arguments, provider, account):
    with connection(provider, account) as (client, _, _):
        return {'users': lookup(client, arguments['username'])}


def send(arguments, provider, account):
    recipient = arguments['recipient'].strip()
    username = None if USER_ID.fullmatch(recipient) else recipient.removeprefix('basic:')
    if username is not None and not re.fullmatch(r'[A-Za-z0-9_.@-]{1,128}', username):
        raise ToolOutcomeError('invalid_input', 'Use a contact name, email, chat username or user ID.',
                               retryable=False)
    with connection(provider, account) as (client, _, _):
        if username is not None:
            users = lookup(client, username)
            destinations = (user.get('user') or user.get('topic') for user in users)
            targets = sorted({target for target in destinations
                              if isinstance(target, str) and USER_ID.fullmatch(target)})
            if not targets:
                raise ToolOutcomeError('rejected', 'No registered chat user matches this recipient.',
                                       retryable=False)
            if len(targets) > 1:
                raise ToolOutcomeError('invalid_input', 'Several chat users match. Choose a chat user ID.',
                                       retryable=False, candidates=targets)
            recipient = targets[0]
        client.request('sub', {'topic': recipient})
        result = client.request('pub', {'topic': recipient, 'noecho': True,
                                        'content': arguments['text']})
        return {'sent': True, 'recipient': recipient, 'sequence': result['control'].get('params', {}).get('seq')}


def read(arguments, provider, account):
    if not re.fullmatch(r'(usr|grp|chn)[A-Za-z0-9_-]+', arguments['topic']):
        raise ValueError('Choose a topic returned by chat.conversations')
    with connection(provider, account) as (client, _, _):
        client.request('sub', {'topic': arguments['topic']})
        result = client.request('get', {'topic': arguments['topic'], 'what': 'data',
                                        'data': {'limit': arguments.get('limit', 10)}})
        return {'messages': result['messages']}

COMMANDS = {
    'register': register,
    'conversations': conversations,
    'find': find,
    'send': send,
    'read': read,
}


def chat_provider(providers, instance):
    if len(providers) == 1 and instance in ('', 'default') and instance not in providers:
        instance = next(iter(providers))
    if instance not in providers:
        raise ValueError('Choose a chat instance from: ' + ', '.join(providers))
    return providers[instance]


def main():
    operation, arguments = command_arguments('Use your chat account.', COMMANDS)
    settings = device_settings()
    observation = Observation(settings, 'chat.' + operation, arguments)
    try:
        provider = chat_provider(settings['tool_config']['chat'], arguments.get('instance') or '')
        account = {'username': arguments['login'], 'password': arguments['password']}
        if operation == 'register':
            account['name'] = arguments['name']
        result = COMMANDS[operation](arguments, provider, account)
        if operation == 'register':
            (Path(settings['framework']['state_directory']).parent / 'chat.ready').touch()
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
