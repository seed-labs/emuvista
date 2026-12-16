#!/opt/emuvista-agent/venv/bin/python -I
"""A resident's mail client. IMAP owns the history and read flags."""
import argparse
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid, parseaddr
import imaplib
import json
from pathlib import Path
import re
import smtplib
import sys
import time

from emuvista_agent.observation import Observation, device_settings


def mailbox(providers, account):
    domain = account['email'].rpartition('@')[2].lower()
    instance = account.get('instance')
    provider = providers.get(instance) if instance else next(
        (p for p in providers.values() if domain in p['domains']), None)
    if not provider:
        raise ValueError('No installed mail service for this address.')
    domains = {domain.lower() for entry in providers.values() for domain in entry['domains']}
    return {**provider, 'email': account['email'], 'password': account['password'], 'world_domains': domains}


def contacts(knowledge):
    # Earlier personas only recorded addresses.
    return [item if isinstance(item, dict) else {'email': item}
            for item in knowledge.get('emails', [])]


def address(value, people):
    value = value.strip()
    if re.fullmatch(r'[^\s,;<>@]+@[^\s,;<>@]+', value):
        return value
    matches = {person['email'] for person in people
               if value.casefold() in (person.get('name', '').casefold(), person.get('nickname', '').casefold(),
                                       person['email'].partition('@')[0].casefold())}
    if not value or not matches:
        raise ValueError('Unknown contact. Check contacts or enter a full email address.')
    if len(matches) > 1:
        raise ValueError('Several contacts match. Specify an address: ' + ', '.join(sorted(matches)))
    return matches.pop()


def checked(response, action):
    status, rows = response
    if status != 'OK':
        raise RuntimeError('Could not ' + action)
    return rows


def sent_folder(client):
    for row in checked(client.list(), 'list mail folders'):
        if isinstance(row, bytes):
            match = re.fullmatch(rb'\((.*?)\)\s+(?:"[^"]*"|NIL)\s+(.+)', row)
            if match and b'\\sent' in match[1].lower().split():
                return match[2].decode('ascii')
    return 'Sent'


def search(client, *criteria):
    rows = checked(client.uid('search', None, *criteria), 'search mail')
    return [int(uid) for uid in rows[0].split()]


def listing(client, *, limit=10, before=None, unread=False, sender=None, subject=None, keyword=None):
    if not 1 <= limit <= 100:
        raise ValueError('Choose a limit between 1 and 100.')
    uids = search(client, 'UNSEEN' if unread else 'ALL')
    for field, value in [('FROM', sender), ('SUBJECT', subject), ('TEXT', keyword)]:
        if value:
            # IMAP literals preserve non-ASCII text and quoted search terms.
            client.literal = value.encode('utf-8')
            matches = set(search(client, 'CHARSET', 'UTF-8', field))
            uids = [uid for uid in uids if uid in matches]
    page = [uid for uid in reversed(uids) if before is None or uid < before]
    selected = page[:limit]
    summaries = {}
    if selected:
        headers = '(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])'
        rows = checked(client.uid('fetch', ','.join(map(str, selected)), headers), 'list messages')
        for row in rows:
            if not isinstance(row, tuple):
                continue
            metadata, raw = row
            uid = int(re.search(rb'\bUID (\d+)', metadata)[1])
            msg = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
            summaries[uid] = {'message': uid, 'unread': b'\\Seen' not in imaplib.ParseFlags(metadata),
                              **summary(msg)}
    return {'total': len(uids), 'messages': [summaries[i] for i in selected if i in summaries],
            'nextBefore': selected[-1] if len(page) > limit else None}


def summary(message):
    return {key: str(message.get(key, '')) for key in ('from', 'to', 'subject', 'date')}


def read_message(client, uid):
    rows = checked(client.uid('fetch', str(uid), '(BODY.PEEK[])'), 'open message')
    raw = next((row[1] for row in rows if isinstance(row, tuple)), None)
    if raw is None:
        raise ValueError('Message not found. Check the folder and message number.')
    return BytesParser(policy=policy.default).parsebytes(raw)


def contents(message):
    body = message.get_body(preferencelist=('plain', 'html'))
    return {**summary(message), 'body': body.get_content() if body else ''}


def save_sent(config, message):
    """SMTP acceptance and IMAP filing are separate operations. Never resend here."""
    with imaplib.IMAP4(config['hostname'], config.get('imapPort', 143), timeout=15) as client:
        client.login(config['email'], config['password'])
        folder = sent_folder(client)
        if client.select(folder, readonly=True)[0] != 'OK':
            client.create(folder)
            checked(client.select(folder, readonly=True), 'open Sent')
        if not search(client, 'HEADER', 'Message-ID', '"' + message['Message-ID'] + '"'):
            checked(client.append(folder, r'(\Seen)', imaplib.Time2Internaldate(time.time()),
                                  message.as_bytes(policy=policy.SMTP)), 'save the Sent copy')
        return folder.strip('"')


def send(config, recipient, subject, body, parent=None, references=''):
    if recipient.rpartition('@')[2].lower() not in config['world_domains']:
        raise ValueError('Choose an address hosted by a mail service in this world.')
    if not body.strip():
        raise ValueError('Email body must not be empty.')
    message = EmailMessage()
    message['From'] = config['email']
    message['To'] = recipient
    message['Subject'] = subject
    message['Date'] = formatdate(localtime=False)
    message['Message-ID'] = make_msgid(domain=config['email'].split('@')[1])
    if parent:
        message['In-Reply-To'] = parent
        message['References'] = (references + ' ' + parent).strip()
    message.set_content(body)
    with smtplib.SMTP(config['hostname'], config.get('smtpPort', 587), timeout=15) as client:
        client.login(config['email'], config['password'])
        client.send_message(message)
    result = {'sent': True, 'sender': config['email'], 'recipient': recipient, 'subject': subject}
    try:
        result.update(savedToSent=True, sentFolder=save_sent(config, message))
    except (OSError, RuntimeError, imaplib.IMAP4.error) as error:
        result.update(savedToSent=False, warning='SMTP accepted the message, but its Sent copy could not be saved (' +
                      type(error).__name__ + '). Do not resend solely because filing failed.')
    return result


def operate(command, args, config, people):
    if command == 'contacts':
        term = args.get('name', '').casefold()
        return [p for p in people if any(term in str(value).casefold() for value in p.values())]
    if command == 'send':
        return send(config, address(args['to'], people), args['subject'], args['body'])

    with imaplib.IMAP4(config['hostname'], config.get('imapPort', 143), timeout=15) as client:
        client.login(config['email'], config['password'])
        if command == 'login':
            return {'signedIn': config['email']}
        folder = sent_folder(client) if command == 'sent' or args.get('sent') else 'INBOX'
        checked(client.select(folder, readonly=command != 'read'), 'open ' + folder)
        if command in ('inbox', 'sent', 'search'):
            options = {k: v for k, v in args.items() if k != 'sent'}
            if options.get('sender'):
                options['sender'] = address(options['sender'], people)
            return listing(client, **options)
        uid = args['message']
        original = read_message(client, uid)
        if command == 'read':
            result = contents(original)
            checked(client.uid('store', str(uid), '+FLAGS.SILENT', r'(\Seen)'), 'mark message as read')
            return {'message': uid, **result}

    # Reply using the original headers, even if the sender is new to the resident.
    recipient = parseaddr(str(original.get('Reply-To') or original.get('From', '')))[1]
    if not recipient:
        raise ValueError('This message has no reply address.')
    subject = str(original.get('Subject', ''))
    if not subject.lower().startswith('re:'):
        subject = 'Re: ' + subject
    references = str(original.get('References') or original.get('In-Reply-To') or '')
    return send(config, recipient, subject, args['body'], original.get('Message-ID'), references)


def arguments():
    parser = argparse.ArgumentParser(description='Use your mailbox.')
    commands = parser.add_subparsers(dest='command', required=True)
    login = commands.add_parser('login', help='Sign in once using email and password on stdin.')
    login.add_argument('--args', choices=['-'], default='-')
    for name in ('inbox', 'sent', 'search'):
        page = commands.add_parser(name)
        page.add_argument('--limit', type=int, default=10)
        page.add_argument('--before', type=int)
        page.add_argument('--unread', action='store_true')
        if name == 'search':
            page.add_argument('--from', dest='sender')
            page.add_argument('--subject')
            page.add_argument('--keyword')
            page.add_argument('--sent', action='store_true')
    read = commands.add_parser('read')
    read.add_argument('message', type=int)
    read.add_argument('--sent', action='store_true')
    compose = commands.add_parser('send')
    compose.add_argument('--to', required=True)
    compose.add_argument('--subject', required=True)
    reply = commands.add_parser('reply')
    reply.add_argument('message', type=int)
    for action in (compose, reply):
        action.add_argument('--body', required=True)
    commands.add_parser('contacts').add_argument('name', nargs='?', default='')
    args = vars(parser.parse_args())
    return args.pop('command'), args


def main():
    command, args = arguments()
    settings = device_settings()
    observation = Observation(settings, 'email.' + command, args)
    try:
        providers = settings['tool_config']['email']
        persona = settings['persona']
        account = persona['accounts']['email']
        config = mailbox(providers, account)
        # Keep only the selected mailbox on disk. The device already has the listener's credentials.
        signed_in = Path(settings['framework']['state_directory']).parent / 'email.account'
        if command == 'login':
            login = json.load(sys.stdin)
            if not isinstance(login, dict) or login.get('email') != account['email'] or not login.get('password'):
                raise ValueError('Provide email and password for the mailbox on this device.')
            config['password'] = login['password']
        elif not signed_in.exists() or signed_in.read_text() != account['email']:
            raise ValueError('Sign in once with login --args - before using mail.')
        people = contacts(persona.get('knowledge', {}))
        result = operate(command, args, config, people)
        if command == 'login':
            signed_in.write_text(account['email'])
    except Exception as error:
        return observation.failure(error)
    return observation.success(result, show_verification_codes=command == 'read')


if __name__ == '__main__':
    raise SystemExit(main())
