#!/opt/emuvista-agent/venv/bin/python -I
"""A resident's mail client. IMAP owns the history and read flags."""
import argparse
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid, parseaddr, parsedate_to_datetime
import imaplib
import re
import smtplib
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


def address(value):
    value = value.strip()
    if not re.fullmatch(r'[^\s,;<>@]+@[^\s,;<>@.]+(?:\.[^\s,;<>@.]+)*', value):
        raise ValueError('Enter one full email address, such as bob@mail.com.')
    return value


def checked(response, action):
    status, rows = response
    if status != 'OK':
        raise RuntimeError('Could not ' + action)
    return rows


def special_folder(client, name):
    for row in checked(client.list(), 'list mail folders'):
        if isinstance(row, bytes):
            match = re.fullmatch(rb'\((.*?)\)\s+(?:"[^"]*"|NIL)\s+(.+)', row)
            if match and ('\\' + name).lower().encode() in match[1].lower().split():
                return match[2].decode('ascii')
    return name


def search(client, *criteria):
    rows = checked(client.uid('search', None, *criteria), 'search mail')
    return [int(uid) for uid in rows[0].split()]


def fetch(client, ids, fields):
    rows = checked(client.uid('fetch', ids, '(UID ' + fields + ')'), 'fetch messages')
    for row in rows:
        if isinstance(row, tuple):
            metadata, raw = row
            uid = int(re.search(rb'\bUID (\d+)', metadata)[1])
            yield uid, BytesParser(policy=policy.default).parsebytes(raw)


def matches(message, field, value):
    if not value:
        return True
    return any(a.addr_spec.casefold() == value.strip().casefold()
               for header in message.get_all(field, []) for a in header.addresses)


def listing(client, *, limit=10, before=None, unread=False, sender=None, to=None, subject=None, keyword=None):
    if not 1 <= limit <= 100:
        raise ValueError('Choose a limit between 1 and 100.')
    unseen = set(search(client, 'UNSEEN'))
    uids = unseen.copy() if unread else set(search(client, 'ALL'))
    for field, value in [('FROM', sender), ('TO', to), ('SUBJECT', subject), ('TEXT', keyword)]:
        if value is not None:
            # IMAP literals preserve non-ASCII text and quoted search terms.
            client.literal = (address(value) if field in ('FROM', 'TO') else value).encode('utf-8')
            uids.intersection_update(search(client, 'CHARSET', 'UTF-8', field))
    if uids and (sender or to):
        # IMAP searches substrings, so verify full addresses before counting and paging.
        headers = fetch(client, ','.join(map(str, uids)), 'BODY.PEEK[HEADER.FIELDS (FROM TO)]')
        uids = {uid for uid, msg in headers if matches(msg, 'From', sender) and matches(msg, 'To', to)}
    page = sorted((uid for uid in uids if before is None or uid < before), reverse=True)
    selected = page[:limit]
    summaries = {}
    if selected:
        # Read only the first 16 KiB of each message on this page, without setting Seen.
        for uid, msg in fetch(client, ','.join(map(str, selected)), 'BODY.PEEK[]<0.16384>'):
            text = ' '.join(body_text(msg).split())
            summaries[uid] = {'message': uid, 'unread': uid in unseen, **summary(msg), 'preview': text[:140]}
    return {'total': len(uids), 'unreadCount': len(uids & unseen),
            'messages': [summaries[i] for i in selected if i in summaries],
            'nextBefore': selected[-1] if len(page) > limit else None}


def summary(message):
    # Return addresses that can be copied directly into --to and --from.
    return {'from': parseaddr(str(message.get('From', '')))[1],
            'to': ', '.join(a.addr_spec for h in message.get_all('To', []) for a in h.addresses),
            'subject': str(message.get('Subject', '')), 'date': str(message.get('Date', ''))}


def read_message(client, uid):
    for _, message in fetch(client, str(uid), 'BODY.PEEK[]'):
        return message
    raise ValueError('Message not found. Check the folder and message number.')


def body_text(message):
    body = message.get_body(preferencelist=('plain', 'html'))
    return body.get_content() if body else ''


def contents(message):
    return {**summary(message), 'body': body_text(message)}


def thread(client, folder, uid):
    # Link replies across both folders by their message headers, never by subject.
    folders = {'inbox': 'INBOX', 'sent': special_folder(client, 'Sent')}
    headers = ('Message-ID', 'In-Reply-To', 'References')
    fields = 'BODY.PEEK[HEADER.FIELDS (' + ' '.join(headers) + ')]'
    links = {}
    by_id = {}
    for name, path in folders.items():
        opened = client.select(path, readonly=True)
        if opened[0] != 'OK' and name == 'sent' and folder == 'inbox':
            continue  # The first sent copy may not exist yet.
        checked(opened, 'open ' + path)
        for number, message in fetch(client, '1:*', fields):
            key = (name, number)
            ids = set(re.findall(r'<[^<>]+>', ' '.join(str(message.get(h, '')) for h in headers)))
            links[key] = ids
            for ref in ids:
                by_id.setdefault(ref, set()).add(key)

    pending = [(folder, uid)]
    if (folder, uid) not in links:
        raise ValueError('Message not found. Check the folder and message number.')
    related = set()
    while pending:
        key = pending.pop()
        if key not in related:
            related.add(key)
            for ref in links[key]:
                pending.extend(by_id.pop(ref, ()))

    messages = []
    for name, path in folders.items():
        numbers = [str(number) for source, number in related if source == name]
        if numbers:
            checked(client.select(path, readonly=True), 'open ' + path)
            for number, msg in fetch(client, ','.join(numbers), 'BODY.PEEK[]'):
                messages.append({'folder': name, 'message': number, **contents(msg)})
    return {'messages': sorted(messages, key=message_time)}


def message_time(message):
    try:
        return parsedate_to_datetime(message['date']).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def mark(client, uid, status):
    action = '+FLAGS.SILENT' if status == 'read' else '-FLAGS.SILENT'
    checked(client.uid('store', str(uid), action, r'(\Seen)'), 'mark message ' + status)
    return {'message': uid, 'unread': status == 'unread'}


def save_sent(config, message):
    """SMTP acceptance and IMAP filing are separate operations. Never resend here."""
    with imaplib.IMAP4(config['hostname'], config.get('imapPort', 143), timeout=15) as client:
        client.login(config['email'], config['password'])
        folder = special_folder(client, 'Sent')
        if client.select(folder, readonly=True)[0] != 'OK':
            client.create(folder)
            checked(client.select(folder, readonly=True), 'open Sent')
        if not search(client, 'HEADER', 'Message-ID', '"' + message['Message-ID'] + '"'):
            checked(client.append(folder, r'(\Seen)', imaplib.Time2Internaldate(time.time()),
                                  message.as_bytes(policy=policy.SMTP)), 'save the Sent copy')
        return folder.strip('"')


def send(config, recipient, subject, body, parent=None, references=''):
    recipient = address(recipient)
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


def operate(command, args, config):
    if command == 'send':
        return send(config, args['to'], args['subject'], args['body'])

    with imaplib.IMAP4(config['hostname'], config.get('imapPort', 143), timeout=15) as client:
        client.login(config['email'], config['password'])
        sent = command == 'sent' or args.get('sent', False)
        folder = 'sent' if sent else 'inbox'
        if command == 'thread':
            return thread(client, folder, args['message'])
        path = special_folder(client, 'Sent') if sent else 'INBOX'
        writable = command in ('read', 'mark', 'delete')
        checked(client.select(path, readonly=not writable), 'open ' + path)
        if command in ('inbox', 'sent', 'search'):
            options = {k: v for k, v in args.items() if k != 'sent'}
            return {'folder': folder, **listing(client, **options)}
        uid = args['message']
        if command in ('mark', 'delete'):
            if not search(client, 'UID', str(uid)):
                raise ValueError('Message not found. Check the folder and message number.')
            if command == 'mark':
                return mark(client, uid, args['status'])
            trash = special_folder(client, 'Trash')
            if client.status(trash, '(MESSAGES)')[0] != 'OK':
                checked(client.create(trash), 'create Trash')
            checked(client.uid('move', str(uid), trash), 'move message to Trash')
            return {'message': uid, 'movedTo': trash.strip('"')}

        original = read_message(client, uid)
        if command == 'read':
            result = contents(original)
            mark(client, uid, 'read')
            return {'folder': folder, 'message': uid, **result}

    if command == 'forward':
        details = '\n'.join(f'{key.title()}: {value}' for key, value in summary(original).items())
        body = (args['body'] + '\n\n---------- Forwarded message ----------\n' + details +
                '\n\n' + body_text(original)).lstrip()
        return send(config, args['to'], 'Fwd: ' + str(original.get('Subject', '')), body)

    # Follow up with the original recipient when replying from Sent.
    target = original.get('To') if sent else original.get('Reply-To') or original.get('From')
    recipient = parseaddr(str(target or ''))[1]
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
    for name in ('inbox', 'sent', 'search'):
        page = commands.add_parser(name)
        page.add_argument('--limit', type=int, default=10)
        page.add_argument('--before', type=int)
        page.add_argument('--unread', action='store_true')
        if name == 'search':
            page.add_argument('--from', dest='sender')
            page.add_argument('--to')
            page.add_argument('--subject')
            page.add_argument('--keyword')
            page.add_argument('--sent', action='store_true')
    compose = commands.add_parser('send')
    compose.add_argument('--to', required=True)
    compose.add_argument('--subject', required=True)
    compose.add_argument('--body', required=True)
    for name in ('read', 'thread', 'reply', 'forward', 'mark', 'delete'):
        action = commands.add_parser(name)
        action.add_argument('message', type=int)
        action.add_argument('--sent', action='store_true', help='Use the message number from Sent.')
        if name == 'reply':
            action.add_argument('--body', required=True)
        elif name == 'forward':
            action.add_argument('--to', required=True)
            action.add_argument('--body', default='', help='Optional note above the forwarded text.')
        elif name == 'mark':
            action.add_argument('status', choices=['read', 'unread'])
    args = vars(parser.parse_args())
    return args.pop('command'), args


def main():
    command, args = arguments()
    settings = device_settings()
    observation = Observation(settings, 'email.' + command, args)
    try:
        config = mailbox(settings['tool_config']['email'], settings['persona']['accounts']['email'])
        result = operate(command, args, config)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result, show_verification_codes=command == 'read')


if __name__ == '__main__':
    raise SystemExit(main())
