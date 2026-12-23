"""Chat accounts, private contacts and messages using Tinode's WebSocket API."""

import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

import websocket


class ChatError(Exception):
    def __init__(self, message, hint, candidates=None):
        super().__init__(message)
        self.hint = hint
        self.candidates = candidates or []
        self.result = {'error': message, 'hint': hint}
        if candidates:
            self.result['candidates'] = candidates


LOGIN_HINT = 'Use login with your chat username and password. Register first if you have no account.'
CONTACT_HINT = 'Check contacts. Use a remark, a nickname without a remark, or @username.'
# New private conversations allow invitations but no messages. Both people must allow reading and writing.
REQUEST = 'JPA'
FRIENDS = 'JRWPA'
REVOKED = 'JA'


def username(value):
    value = value.strip().removeprefix('@').lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{3,31}', value):
        raise ChatError('Invalid chat username.', 'Use 4 to 32 letters, digits, dots, dashes or underscores. Start with a letter or digit.')
    return value


def contact(row):
    public = row.get('public') or {}
    private = row.get('private')
    remark = private.get('remark') if isinstance(private, dict) else None
    return {'username': public.get('username'), 'name': public.get('fn'), 'remark': remark or None}


def relationship(row):
    access = row['acs']
    if 'W' in access['mode'] and 'R' in access['mode']:
        return 'friend'
    if 'W' in access['given'] and 'W' not in access['want']:
        return 'incoming'
    if 'W' in access['want'] and access['given'] == REQUEST:
        return 'outgoing'
    return 'none'


def select_contact(friends, value):
    key = value.strip().casefold()
    matches = []
    for row in friends:
        person = contact(row)
        label = person['remark'] or person['name']
        if key.startswith('@'):
            label = '@' + person['username']
        if label and label.casefold() == key:
            matches.append(row)
    if not matches:
        raise ChatError('No friend matches this contact.', CONTACT_HINT + ' To meet someone new, use find and add_friend.')
    # A deliberately chosen private remark takes precedence over an unrelated public nickname.
    remarks = [row for row in matches if contact(row)['remark']]
    if len(remarks) == 1:
        return remarks[0]
    if len(matches) > 1:
        raise ChatError('Several friends have this name.', 'Choose @username or set a unique remark with remark.',
                        [contact(row) for row in matches])
    return matches[0]


def message_text(message):
    content = message['content']
    if isinstance(content, str):
        return content
    if isinstance(content, dict) and content.get('txt'):
        return content['txt']
    return '[Attachment]'


class Chat:
    def __init__(self, provider, identity):
        url = provider['url'].rstrip('/')
        self.url = url.replace('http://', 'ws://', 1).replace('https://', 'wss://', 1) + '/v0/channels?' + urlencode({
            'apikey': provider['apiKey']})
        key = sha256((identity + ':' + url).encode()).hexdigest()
        self.session = Path.home() / '.cache' / 'emuvista-chat' / key / 'login.json'
        self.sequence = 0

    def request(self, operation, **payload):
        """Match a response to this command, ignoring unrelated live events."""
        self.sequence += 1
        key = str(self.sequence)
        self.socket.send(json.dumps({operation: {**payload, 'id': key}}))
        messages = []
        while True:
            packet = json.loads(self.socket.recv())
            if 'data' in packet and payload.get('what') == 'data':
                data = packet['data']
                # A reopened Tinode conversation can omit the topic on its data packets.
                if data.get('topic') == payload['topic'] or (
                        not data.get('topic') and data.get('from') in (self.user, payload['topic'])):
                    messages.append(data)
            meta = packet.get('meta', {})
            if meta.get('id') == key:
                return meta
            ctrl = packet.get('ctrl', {})
            if ctrl.get('id') != key:
                continue
            code = ctrl['code']
            if code < 400:
                return {**ctrl.get('params', {}), 'messages': messages}
            if operation == 'login':
                if payload['scheme'] == 'token':
                    raise ChatError('Your chat login has expired.', LOGIN_HINT)
                raise ChatError('Incorrect chat username or password.', LOGIN_HINT)
            if operation == 'acc':
                if code == 409:
                    raise ChatError('This chat username is taken.', 'Log in if it is yours or choose another username.')
                raise ChatError('Chat could not register this account.', 'Check the username and use a password of at least six characters.')
            if code in (403, 404):
                raise ChatError('This chat is unavailable.', 'Check contacts and friend_requests. Both people must agree to chat.')
            raise ChatError('Chat could not complete this action.', 'Check the current conversation or contact before trying again.')

    def sign_in(self, command, args):
        login = username(args['username'])
        password = args['password']
        if not password:
            raise ChatError('Missing chat password.', LOGIN_HINT)
        secret = base64.b64encode((login + ':' + password).encode()).decode()
        if command == 'register':
            name = args['name'].strip()
            if not name or len(name) > 64:
                raise ChatError('Invalid nickname.', 'Use a display name of 1 to 64 characters.')
            if len(password) < 6:
                raise ChatError('The password is too short.', 'Use at least six characters.')
            result = self.request('acc', user='new', scheme='basic', secret=secret, login=True,
                                  desc={'public': {'fn': name, 'username': login},
                                        'defacs': {'auth': REQUEST, 'anon': 'N'}})
        else:
            result = self.request('login', scheme='basic', secret=secret)
        # The notification receiver reads the same token. Never save the password.
        self.session.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', dir=self.session.parent, delete=False) as temp:
            json.dump({'username': login, 'user': result['user'], 'token': result['token'],
                       'signedIn': datetime.now(timezone.utc).isoformat()}, temp)
        Path(temp.name).replace(self.session)
        return {'status': 'signed_in', 'username': login, 'hint': 'Check friend_requests and contacts.'}

    def operate(self, command, args):
        signing_in = command in ('login', 'register')
        if signing_in or command == 'logout':
            # A failed account switch must not leave the previous sender active.
            self.session.unlink(missing_ok=True)
        if command == 'logout':
            return {'status': 'signed_out'}
        if not signing_in and not self.session.is_file():
            raise ChatError('You are not signed in to Chat.', LOGIN_HINT)
        try:
            self.socket = websocket.create_connection(self.url, timeout=15, http_no_proxy=['*'])
            try:
                self.request('hi', ver='0.25', ua='EmuVista Chat', lang='en')
                if signing_in:
                    return self.sign_in(command, args)
                login = json.loads(self.session.read_text())
                self.user = login['user']
                self.login_name = login['username']
                self.request('login', scheme='token', secret=login['token'])
                self.request('sub', topic='me')
                subscriptions = self.request('get', topic='me', what='sub').get('sub', [])
                self.people = [row for row in subscriptions if row.get('topic', '').startswith('usr')
                               and contact(row)['username']]
                return self.action(command, args)
            finally:
                self.socket.close()
        except (OSError, websocket.WebSocketException, ValueError):
            if command == 'send':
                raise ChatError('Message delivery could not be confirmed.', 'Read the conversation before sending again.') from None
            raise ChatError('Chat is unavailable.', 'Check the connection and try again shortly.') from None

    def lookup(self, handle):
        if handle == self.login_name:
            raise ChatError('That is your own chat account.', 'Choose a different chat username.')
        self.request('sub', topic='fnd')
        self.request('set', topic='fnd', desc={'public': 'basic:' + handle})
        matches = self.request('get', topic='fnd', what='sub').get('sub', [])
        for row in matches:
            if 'basic:' + handle in row.get('private', []) and contact(row)['username'] == handle:
                return row
        raise ChatError('No registered user has that chat username.', 'Check the spelling or ask the person to register first.')

    def request_status(self, row):
        state = relationship(row)
        if row['acs']['given'] == REVOKED and 'W' in row['acs']['want']:
            # After a rejection, a renewed invitation recreates the other subscription.
            topic = row['topic']
            self.request('sub', topic=topic)
            peers = self.request('get', topic=topic, what='sub').get('sub', [])
            if any(p['user'] == topic and 'W' in p['acs']['given'] for p in peers):
                return 'outgoing'
        return state

    def friendship(self, command, handle):
        row = next((r for r in self.people if contact(r)['username'] == handle), None)
        state = self.request_status(row) if row else 'none'
        if command == 'find':
            return {'contact': contact(row or self.lookup(handle)), 'relationship': state}
        if command == 'add_friend':
            if state == 'incoming':
                raise ChatError('This person has already invited you.', 'Use accept_friend or reject_friend with their chat username.')
            if state in ('friend', 'outgoing'):
                return {'contact': contact(row), 'status': 'already_friends' if state == 'friend' else 'request_pending'}
            row = row or self.lookup(handle)
        elif state != 'incoming':
            raise ChatError('No pending invitation from this account.', 'Use friend_requests to see who has invited you.')
        if command == 'reject_friend':
            return self.disconnect(row, 'rejected')

        # Tinode intersects each person's requested access with the other person's grant.
        topic = row['topic']
        self.request('sub', topic=topic, set={'sub': {'mode': FRIENDS}})
        self.request('set', topic=topic, sub={'user': topic, 'mode': FRIENDS})
        current = self.request('get', topic='me', what='sub', sub={'topic': topic})['sub']
        updated = next(r for r in current if r['topic'] == topic)
        status = 'accepted'
        if command == 'add_friend':
            status = 'restored' if relationship(updated) == 'friend' else 'request_sent'
        return {'status': status, 'contact': contact(updated)}

    def disconnect(self, row, status):
        topic = row['topic']
        self.request('sub', topic=topic)
        self.request('set', topic=topic, sub={'user': topic, 'mode': REVOKED})
        # An unsubscribe alone preserves the old write request when the peer invites us again.
        self.request('set', topic=topic, sub={'mode': REQUEST}, desc={'private': {'remark': ''}})
        self.request('leave', topic=topic, unsub=True)
        return {'status': status, 'contact': contact(row)}

    def action(self, command, args):
        if command in ('find', 'add_friend', 'accept_friend', 'reject_friend'):
            return self.friendship(command, username(args['username']))
        if command == 'friend_requests':
            requests = {'incoming': [], 'outgoing': []}
            for row in self.people:
                state = self.request_status(row)
                if state in requests:
                    requests[state].append(contact(row))
            return requests

        friends = [row for row in self.people if relationship(row) == 'friend']
        if command == 'contacts':
            result = {'contacts': [contact(row) for row in friends]}
            if not friends:
                result['hint'] = 'Check friend_requests or use add_friend with a chat username.'
            return result
        if command == 'remark':
            row = select_contact(friends, '@' + username(args['username']))
            name = args['name'].strip()
            if not name or name.startswith('@') or len(name) > 64:
                raise ChatError('Invalid remark.', 'Choose a private name of 1 to 64 characters without a leading @.')
            if any(other != row and (contact(other)['remark'] or '').casefold() == name.casefold() for other in friends):
                raise ChatError('You already use this remark.', 'Choose another remark or check contacts.')
            self.request('set', topic=row['topic'], desc={'private': {'remark': name}})
            return {'status': 'updated', 'contact': {**contact(row), 'remark': name}}

        if command in ('read', 'conversations'):
            page, limit = args.get('page', 1), args.get('limit', 10)
            if page < 1 or not 1 <= limit <= 30:
                raise ChatError('Invalid page or limit.', 'Start at page 1 and use a limit between 1 and 30.')
            if command == 'conversations':
                return self.conversations(friends, page, limit, args.get('unread', False))
            return self.read(select_contact(friends, args['contact']), page, limit)
        if command == 'remove_friend':
            return self.disconnect(select_contact(friends, args['contact']), 'removed')
        if command != 'send':
            raise ChatError('Unknown chat command.', 'Use the chat command list to choose an action.')
        row = select_contact(friends, args['to'])
        text = args['text'].strip()
        if not text or len(text) > 2000:
            raise ChatError('Message is empty or too long.', 'Send between 1 and 2000 characters.')
        self.request('sub', topic=row['topic'])
        self.request('pub', topic=row['topic'], noecho=True, content=text)
        return {'status': 'sent', 'contact': contact(row), 'text': text}

    def conversations(self, friends, page, limit, unread):
        rows = [row for row in friends if row.get('seq') and (not unread or row['seq'] > row.get('read', 0))]
        # Tinode emits UTC with variable precision, e.g. .6Z precedes .673Z.
        rows.sort(key=lambda row: (row['touched'].removesuffix('Z'), row['topic']), reverse=True)
        start = (page - 1) * limit
        result = {'conversations': [], 'page': page, 'more': len(rows) > start + limit}
        for row in rows[start:start + limit]:
            self.request('sub', topic=row['topic'])
            data = self.request('get', topic=row['topic'], what='data', data={'limit': 1})['messages']
            self.request('leave', topic=row['topic'])
            if data:
                result['conversations'].append({**contact(row), 'lastMessage': message_text(data[0])[:120],
                                                'time': data[0]['ts'], 'unread': max(0, row['seq'] - row.get('read', 0))})
        if not result['conversations']:
            result['hint'] = 'No conversations on this page. Try page 1 or check contacts.'
        return result

    def read(self, row, page, limit):
        # Tinode returns newest messages first. Display the selected page in reading order.
        before = row.get('seq', 0) + 1 - (page - 1) * limit
        person = contact(row)
        result = {'contact': person, 'messages': [], 'page': page, 'more': False}
        if before <= 1:
            result['hint'] = 'No messages on this page. Start with page 1 for the latest messages.'
            return result
        self.request('sub', topic=row['topic'])
        messages = self.request('get', topic=row['topic'], what='data',
                                data={'before': before, 'limit': limit})['messages']
        messages.sort(key=lambda msg: msg['seq'])
        for msg in messages:
            sender = 'You' if msg['from'] == self.user else person['remark'] or person['name']
            result['messages'].append({'sender': sender, 'time': msg['ts'], 'text': message_text(msg)})
        if messages:
            result['more'] = messages[0]['seq'] > 1
            if messages[-1]['seq'] > row.get('read', 0):
                self.socket.send(json.dumps({'note': {'topic': row['topic'], 'what': 'read', 'seq': messages[-1]['seq']}}))
        return result
