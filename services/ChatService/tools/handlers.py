"""Agent-facing chat actions backed by Tinode."""
import re

from .client import ChatRequestError, connection, ensure_account


def register(arguments, context):
    with connection(arguments, context, authenticate=False) as (client, account, secret):
        result = ensure_account(client, account['name'], secret)
        return {'user': result['control'].get('params', {}).get('user'), 'username': account['username']}


def conversations(arguments, context):
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': 'me'})
        result = client.request('get', {'topic': 'me', 'what': 'sub', 'sub': {'limit': 60}})
        return {'conversations': [row for row in result.get('sub', []) if not row.get('deleted')][:60]}


def find(arguments, context):
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': 'fnd'})
        client.request('set', {'topic': 'fnd', 'desc': {'public': 'basic:' + arguments['username']}})
        result = client.request('get', {'topic': 'fnd', 'what': 'sub'})
        users = []
        for row in result.get('sub', []):
            # Tinode discovery may identify a person by their direct-message topic.
            user = row.get('user') or row.get('topic')
            if isinstance(user, str) and re.fullmatch(r'usr[A-Za-z0-9_-]+', user):
                users.append({**row, 'user': user})
        return {'users': users[:30]}


def send(arguments, context):
    if not re.fullmatch(r'(usr|grp)[A-Za-z0-9_-]+', arguments['recipient']):
        raise ValueError('Choose a user ID from chat.find or a group ID from chat.conversations')
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': arguments['recipient']})
        result = client.request('pub', {'topic': arguments['recipient'], 'noecho': True,
                                        'content': arguments['text']})
        return {'sent': True, 'sequence': result['control'].get('params', {}).get('seq')}


def create_group(arguments, context):
    name = arguments['name'].strip()
    if not name:
        raise ValueError('Group name cannot be blank')
    with connection(arguments, context) as (client, _, _):
        reply = client.request('sub', {'topic': 'new', 'set': {'desc': {
            'public': {'fn': name}, 'defacs': {'auth': 'N', 'anon': 'N'}}}})
        topic = reply['control']['topic']
        if not re.fullmatch(r'grp[A-Za-z0-9_-]+', topic):
            raise RuntimeError('Chat server did not return a group ID')
        return {'topic': topic, 'name': name}


def invite(arguments, context):
    topic, user = arguments['topic'], arguments['user']
    if not re.fullmatch(r'grp[A-Za-z0-9_-]+', topic) or not re.fullmatch(r'usr[A-Za-z0-9_-]+', user):
        raise ValueError('An invitation requires a group ID and a user ID')
    with connection(arguments, context) as (client, _, _):
        try:
            client.request('sub', {'topic': topic})
            client.request('set', {'topic': topic, 'sub': {'user': user, 'mode': 'JRWP'}})
        except ChatRequestError as error:
            if error.code != 403:
                raise
            raise ValueError('Invitation denied (403). Ask the group owner to invite this user.') from error
        return {'invited': True, 'topic': topic, 'user': user}


def join_group(arguments, context):
    topic = _group_topic(arguments)
    with connection(arguments, context) as (client, _, _):
        reply = client.request('sub', {'topic': topic, 'set': {'sub': {'mode': 'JRWP'}}})
        mode = reply['control'].get('params', {}).get('acs', {}).get('mode')
        if mode is None:
            metadata = client.request('get', {'topic': topic, 'what': 'desc'})
            mode = metadata.get('desc', {}).get('acs', {}).get('mode')
        if not isinstance(mode, str) or not mode:
            raise RuntimeError('Could not confirm group access. Check this topic in chat.conversations.')
        return {'joined': 'J' in mode, 'topic': topic, 'access': mode}


def read(arguments, context):
    if not re.fullmatch(r'(usr|grp|chn)[A-Za-z0-9_-]+', arguments['topic']):
        raise ValueError('Choose a topic returned by chat.conversations')
    options = {key: arguments[key] for key in ('since', 'before') if key in arguments}
    if 'since' in options and 'before' in options and options['since'] >= options['before']:
        raise ValueError('since must be smaller than before')
    options['limit'] = arguments.get('limit', 10)
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': arguments['topic']})
        result = client.request('get', {'topic': arguments['topic'], 'what': 'data',
                                        'data': options})
        messages = [m for m in result['messages'] if m['topic'] == arguments['topic']
                    and m['seq'] >= options.get('since', 1)
                    and ('before' not in options or m['seq'] < options['before'])]
        # Live delivery can overlap a history response on the same connection.
        by_sequence = {message['seq']: message for message in messages}
        newest = set(sorted(by_sequence, reverse=True)[:options['limit']])
        return {'messages': [msg for seq, msg in by_sequence.items() if seq in newest]}


def _group_topic(arguments):
    topic = arguments['topic']
    if not re.fullmatch(r'grp[A-Za-z0-9_-]+', topic):
        raise ValueError('A group ID is required')
    return topic


def _subscriptions(client, topic):
    client.request('sub', {'topic': topic})
    result = client.request('get', {'topic': topic, 'what': 'sub'})
    return [s for s in result.get('sub', []) if s.get('user') and not s.get('deleted')]


def members(arguments, context):
    topic = _group_topic(arguments)
    with connection(arguments, context) as (client, _, _):
        rows = _subscriptions(client, topic)
        return {'topic': topic, 'members': [
            {'user': s['user'], 'public': s.get('public'), 'access': s.get('acs', {}).get('mode')}
            for s in rows]}


def read_status(arguments, context):
    topic, sequence = _group_topic(arguments), arguments['sequence']
    recipients = []
    with connection(arguments, context) as (client, _, _):
        for sub in _subscriptions(client, topic):
            if sub['user'] == client.user_id:
                continue
            read_seq, recv_seq = sub.get('read'), sub.get('recv')
            if read_seq is not None and read_seq >= sequence:
                status = 'read'
            elif recv_seq is not None and recv_seq >= sequence:
                status = 'received'
            elif read_seq is not None or recv_seq is not None:
                status = 'unconfirmed'
            else:
                status = 'unknown'
            recipients.append({'user': sub['user'], 'status': status, 'read': read_seq, 'recv': recv_seq})
    return {'topic': topic, 'sequence': sequence, 'recipients': recipients}


def leave_group(arguments, context):
    topic = _group_topic(arguments)
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': topic})
        client.request('leave', {'topic': topic, 'unsub': True})
    return {'topic': topic, 'left': True}


def _unread_history(client, topic, since, before):
    client.request('sub', {'topic': topic})
    history = {}
    while before > since:
        result = client.request('get', {'topic': topic, 'what': 'data',
                                'data': {'since': since, 'before': before, 'limit': 100}})
        page = {m['seq']: m for m in result['messages']
                if m['topic'] == topic and since <= m['seq'] < before}
        if not page:
            break
        history.update(page)
        before = min(page)
    return history


def inbox(arguments, context):
    """Collect unread history up to each conversation's sequence at discovery."""
    messages = []
    receipts = {}
    with connection(arguments, context) as (client, _, _):
        client.request('sub', {'topic': 'me'})
        subscriptions = client.request('get', {'topic': 'me', 'what': 'sub',
                                               'sub': {'limit': 2147483647}})
        for entry in subscriptions.get('sub', []):
            topic = entry.get('topic', '')
            if (entry.get('deleted') or not re.fullmatch(r'(usr|grp|chn)[A-Za-z0-9_-]+', topic)
                    or 'R' not in entry.get('acs', {}).get('mode', 'R')):
                continue
            since = entry.get('read', 0) + 1
            before = entry.get('seq', 0) + 1
            if before <= since:
                continue
            try:
                history = _unread_history(client, topic, since, before)
            except ChatRequestError as error:
                # Membership may change after listing the user's subscriptions.
                if error.code in (403, 404):
                    continue
                raise
            if history:
                messages.extend(history[i] for i in sorted(history)
                                if history[i].get('from') != client.user_id)
                receipts[topic] = max(history)

        # Read notes have no request ID or ctrl response. Only issue them once
        # all topics have been fetched, so a history error leaves the batch unread.
        for topic, seq in receipts.items():
            client.mark_read(topic, seq)
    return {'messages': messages}
