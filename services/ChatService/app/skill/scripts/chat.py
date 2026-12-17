#!/opt/emuvista-agent/venv/bin/python -I
"""Manage chat friends and private conversations."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from emuvista_tools_chat.client import Chat, ChatError

CONFIG = Path('/etc/emuvista-agent/config.json')


class ChatParser(argparse.ArgumentParser):
    def error(self, message):
        usage = ' '.join(self.format_usage().split()[1:]).replace(' [-h]', '')
        if self.prog in ('scripts/chat.py login', 'scripts/chat.py register'):
            usage += ' Supply the password on standard input.'
        if message.startswith('the following arguments are required:'):
            reason = 'Missing ' + message.split(': ')[-1] + '.'
        elif 'invalid int value' in message:
            reason = 'Use whole numbers for page and limit.'
        else:
            reason = 'Unknown chat command or invalid arguments.'
        raise ChatError(reason, usage)


def parser():
    root = ChatParser(prog='scripts/chat.py', description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest='command', required=True)

    def action(name, help_text):
        cmd = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        cmd.add_argument('--instance', help='Choose a chat server if more than one is installed.')
        return cmd

    for name in ('register', 'login'):
        cmd = action(name, 'Sign in with a password supplied on standard input.')
        cmd.add_argument('--username', required=True)
        if name == 'register':
            cmd.add_argument('--name', required=True, help='Public nickname.')
    action('logout', 'Sign out on this device and stop receiving notifications.')
    action('contacts', 'List your friends and their private remarks.')
    action('friend_requests', 'Check incoming and outgoing friend requests.')
    for name, help_text in [('find', 'Look up an exact chat username.'),
                            ('add_friend', 'Send a friend request.'),
                            ('accept_friend', 'Accept an incoming friend request.'),
                            ('reject_friend', 'Decline an incoming friend request.'),
                            ('remark', 'Set a private remark for a friend.')]:
        cmd = action(name, help_text)
        cmd.add_argument('username')
        if name == 'remark':
            cmd.add_argument('--name', required=True, help='A unique name in your contacts.')

    selector = 'Private remark, nickname if unlabelled, or @username.'
    action('remove_friend', 'Remove a friend.').add_argument('contact', help=selector)
    send = action('send', 'Send a private message to a friend.')
    send.add_argument('--to', required=True, help=selector)
    send.add_argument('--text', required=True)
    conversations = action('conversations', 'Preview recent conversations without marking them read.')
    conversations.add_argument('--unread', action='store_true')
    read = action('read', 'Open a conversation and mark the displayed messages as read.')
    read.add_argument('--with', dest='contact', required=True, help=selector)
    for cmd in (read, conversations):
        cmd.add_argument('--page', type=int, default=1)
        cmd.add_argument('--limit', type=int, default=10, help='1 to 30 entries, default 10.')
    return root


def main():
    started = monotonic()
    settings = json.loads(CONFIG.read_text())
    command, args = 'command', {}
    try:
        args = {k: v for k, v in vars(parser().parse_args()).items() if v is not None}
        command = args.pop('command')
        providers = settings['tool_config']['chat']
        instance = args.get('instance') or (next(iter(providers)) if len(providers) == 1 else None)
        if instance not in providers:
            raise ChatError('Choose a chat server.', 'Use --instance with one of ' + ', '.join(providers) + '.')
        chat = Chat(providers[instance], settings['identity'])
        # Keep the password out of both the command line and the activity log.
        inputs = args
        if command in ('login', 'register'):
            inputs = {**args, 'password': sys.stdin.readline().rstrip('\r\n')}
        result = chat.operate(command, inputs)
    except ChatError as error:
        result = {'error': str(error), 'hint': error.hint}
        if error.candidates:
            result['candidates'] = error.candidates

    entry = {'event': 'tool_call', 'source': 'agent', 'tool': 'chat.' + command,
             'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
             'call_id': uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
             'duration_ms': round((monotonic() - started) * 1000), 'arguments': args,
             'result': result, 'status': 'error' if 'error' in result else 'success'}
    if 'error' in result:
        entry['error'] = result['error']
    try:
        with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
            log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())
    except OSError:
        print('Could not write the chat activity log.', file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False))
    return int('error' in result)


if __name__ == '__main__':
    raise SystemExit(main())
