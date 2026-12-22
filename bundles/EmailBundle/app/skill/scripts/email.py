#!/usr/bin/python3 -I
"""A resident's mail client. IMAP owns the history and read flags."""
import argparse
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid, parseaddr, parsedate_to_datetime
import imaplib
import json
import os
from pathlib import Path
import re
import smtplib
import sys
import time
from uuid import uuid4

CONFIG = Path('/etc/emuvista-agent/config.json')


class MailError(RuntimeError):
    def __init__(self, message, hint):
        super().__init__(message)
        self.hint = hint


def missing_message(folder, uid):
    other = 'For a message from Sent, add --sent.' if folder == 'inbox' else 'For Inbox, omit --sent.'
    return MailError(f'Message #{uid} was not found in {folder.title()}.',
                     f"Run 'scripts/email.py {folder}' to check the number. {other}")


def mailbox(providers, account):
    if not account or not account.get('email') or not account.get('password'):
        raise MailError('This device has no complete mailbox configuration.',
                        'Check that the resident has an email account configured on this device.')
    domain = account['email'].rpartition('@')[2].lower()
    instance = account.get('instance')
    provider = providers.get(instance) if instance else next(
        (p for p in providers.values() if domain in p['domains']), None)
    if not provider:
        raise MailError('No mail service is configured for this mailbox.',
                        'Check the email account and installed mail services on this device.')
    domains = {domain.lower() for entry in providers.values() for domain in entry['domains']}
    return {**provider, 'email': account['email'], 'password': account['password'], 'world_domains': domains}


def address(value, option='--to'):
    value = value.strip()
    if not re.fullmatch(r'[^\s,;<>@]+@[\w-]+(?:\.[\w-]+)*', value):
        raise MailError(f'{option} requires one full email address.',
                        f'Use {option} bob@mail.com without a display name or nickname.')
    return value


def recipient_address(config, value):
    recipient = address(value)
    domain = recipient.rpartition('@')[2].lower()
    if domain not in config['world_domains']:
        domains = ', '.join(sorted(config['world_domains']))
        raise MailError('The recipient domain is unavailable in this world.',
                        f'Check --to against the available mail domains ({domains}).')
    return recipient


def require_body(value):
    if not value.strip():
        raise MailError('The message body is empty.', 'Provide non-empty text with --body "Your message".')
    return value


def checked(response, action):
    status, rows = response
    if status != 'OK':
        raise MailError(f'The mail server could not {action}.',
                        'Check that the folder is accessible and try again later.')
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
    unseen = set(search(client, 'UNSEEN'))
    uids = unseen.copy() if unread else set(search(client, 'ALL'))
    for field, value in [('FROM', sender), ('TO', to), ('SUBJECT', subject), ('TEXT', keyword)]:
        if value is not None:
            # IMAP literals preserve non-ASCII text and quoted search terms.
            client.literal = value.encode('utf-8')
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


def read_message(client, uid, folder='inbox'):
    for _, message in fetch(client, str(uid), 'BODY.PEEK[]'):
        return message
    raise missing_message(folder, uid)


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
            if not any(checked(client.list('""', path), 'locate Sent')):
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
        raise missing_message(folder, uid)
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


def submit(config, message):
    # Only a disconnect during submission leaves acceptance uncertain.
    submitting = accepted = False
    try:
        with smtplib.SMTP(config['hostname'], config.get('smtpPort', 587), timeout=15) as client:
            client.login(config['email'], config['password'])
            submitting = True
            client.send_message(message)
            accepted = True
    except OSError as error:
        if accepted:
            return  # A failed QUIT does not undo a confirmed submission.
        if isinstance(error, smtplib.SMTPRecipientsRefused):
            if any(400 <= code < 500 for code, _ in error.recipients.values()):
                raise MailError('The recipient mailbox is temporarily unavailable.',
                                'No message was sent. Try again later.') from None
            raise MailError('The server rejected the recipient address.',
                            'Check the full address and confirm that the mailbox exists.') from None
        if isinstance(error, smtplib.SMTPAuthenticationError):
            raise MailError('The outgoing mail server rejected the mailbox login.',
                            'Check the mailbox settings on this device before sending again.') from None
        if isinstance(error, smtplib.SMTPResponseException):
            if 400 <= error.smtp_code < 500:
                raise MailError('The mail server temporarily refused the message.',
                                'No message was sent. Try again later.') from None
            raise MailError('The outgoing mail server rejected the message.',
                            'Check the sender, recipient and message size before trying again.') from None
        if submitting:
            raise MailError('The connection failed before the server confirmed the send.',
                            'The message may have been accepted. Check Sent and confirm with the recipient '
                            'before resending. A missing sent copy does not prove failure.') from None
        raise MailError('Could not connect to the outgoing mail service.',
                        'No message was sent. Try again when the service is available.') from None


def send(config, recipient, subject, body, parent=None, references=''):
    recipient = recipient_address(config, recipient)
    require_body(body)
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
    submit(config, message)
    result = {'sent': True, 'sender': config['email'], 'recipient': recipient, 'subject': subject}
    try:
        result.update(savedToSent=True, sentFolder=save_sent(config, message))
    except (OSError, RuntimeError, ValueError, imaplib.IMAP4.error):
        result.update(savedToSent=False, warning='The server accepted the message but the Sent copy could not '
                      'be confirmed. Do not resend just to save a copy.')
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
                raise missing_message(folder, uid)
            if command == 'mark':
                return mark(client, uid, args['status'])
            trash = special_folder(client, 'Trash')
            if client.status(trash, '(MESSAGES)')[0] != 'OK':
                checked(client.create(trash), 'create Trash')
            checked(client.uid('move', str(uid), trash), 'move message to Trash')
            return {'message': uid, 'movedTo': trash.strip('"')}

        original = read_message(client, uid, folder)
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
        raise MailError('This message has no reply address.',
                        'Use send with --to and a known email address instead.')
    subject = str(original.get('Subject', ''))
    if not subject.lower().startswith('re:'):
        subject = 'Re: ' + subject
    references = str(original.get('References') or original.get('In-Reply-To') or '')
    return send(config, recipient, subject, args['body'], original.get('Message-ID'), references)


class MailParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse can include unparsed mail text in its errors. Only echo known field names.
        if message.startswith('the following arguments are required: message'):
            raise MailError('Missing message number.',
                            "Use a number from 'scripts/email.py inbox' without #, as in 'scripts/email.py read 42'.")
        if message.startswith('the following arguments are required:'):
            reason = 'Missing required arguments' + message[message.index(':'):] + '.'
        elif message.startswith('argument ') and message.endswith(': expected one argument'):
            reason = 'A value is required for ' + message.split()[1].rstrip(':') + '.'
        else:
            reason = 'Unknown mail command or unexpected arguments.'
        usage = ' '.join(self.format_usage().split()[1:]).replace(' [-h]', '')
        raise MailError(reason, 'Check the command syntax. ' + usage)


def number(value, field, maximum, hint):
    if not re.fullmatch(r'[0-9]{1,10}', value) or not 1 <= int(value) <= maximum:
        raise MailError(f'Invalid {field}.', hint)
    return int(value)


def command_parser():
    parser = MailParser(prog='scripts/email.py', description='Use your mailbox.')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('inbox', 'sent', 'search'):
        page = commands.add_parser(name)
        page.add_argument('--limit', default='10')
        page.add_argument('--before')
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
    compose.add_argument('--body', type=require_body, required=True)
    for name in ('read', 'thread', 'reply', 'forward', 'mark', 'delete'):
        action = commands.add_parser(name)
        action.add_argument('message')
        action.add_argument('--sent', action='store_true', help='Use the message number from Sent.')
        if name == 'reply':
            action.add_argument('--body', type=require_body, required=True)
        elif name == 'forward':
            action.add_argument('--to', required=True)
            action.add_argument('--body', default='', help='Optional note above the forwarded text.')
        elif name == 'mark':
            action.add_argument('status', metavar='{read,unread}')
    return parser, commands.choices


def validate(command, args, config):
    if 'message' in args:
        args['message'] = number(args['message'], 'message number', 4294967295,
                                 'Use a positive number without #, as in scripts/email.py read 42.')
    if 'limit' in args:
        args['limit'] = number(args['limit'], '--limit', 100, 'Choose a page size from 1 to 100, such as --limit 10.')
    if args.get('before') is not None:
        args['before'] = number(args['before'], '--before', 4294967295,
                                'Use the positive nextBefore number from the previous page, such as --before 42.')
    if command == 'mark' and args['status'] not in ('read', 'unread'):
        raise MailError('Unknown read status.', 'Use scripts/email.py mark 42 read or mark 42 unread.')
    if command == 'search':
        for field, option in (('sender', '--from'), ('to', '--to')):
            if args[field] is not None:
                args[field] = address(args[field], option)
    if command in ('send', 'forward'):
        args['to'] = recipient_address(config, args['to'])
    if command == 'send' and re.search(r'[\r\n]', args['subject']):
        raise MailError('The subject contains a line break.', 'Keep --subject on one line and put details in --body.')


def mailbox_error(error, command, args):
    if isinstance(error, MailError):
        return error
    if isinstance(error, (OSError, imaplib.IMAP4.abort)):
        if command in ('mark', 'delete'):
            folder = 'sent' if args['sent'] else 'inbox'
            return MailError('The mailbox change could not be confirmed.',
                             f"Run 'scripts/email.py {folder}' and check the message before repeating the action.")
        return MailError('The mail server did not respond or the connection was interrupted.',
                         'Try again later when the mail service is available.')
    if isinstance(error, imaplib.IMAP4.error):
        return MailError('The mail server rejected the mailbox request.',
                         'Check that the mailbox is accessible on this device.')
    return MailError('The mail operation could not be completed.',
                     'Check the mailbox state before repeating the operation.')


def credentials(value):
    """Exclude configured credentials even when someone quotes one in mail."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and item and re.search(r'password|secret|token|api.?key', key, re.I):
                yield item
            else:
                yield from credentials(item)
    elif isinstance(value, list):
        for item in value:
            yield from credentials(item)


def mail_copy(fields, secrets, *, show_code=False):
    """Only an explicit read may display a verification message to the resident."""
    copy = dict(fields)
    if 'messages' in fields:
        copy['messages'] = [mail_copy(message, secrets) for message in fields['messages']]
    text = ' '.join(fields.get(key, '') or '' for key in ('subject', 'preview', 'body'))
    if not show_code and re.search(r'(?i)verification|one.time|security code|login code|passcode|\botp\b|验证码|动态码', text):
        for key in ('subject', 'preview', 'body'):
            if key in copy:
                copy[key] = '[redacted]'
    for key, value in copy.items():
        if isinstance(value, str):
            for secret in secrets:
                value = value.replace(secret, '[redacted]')
            copy[key] = re.sub(r'(?i)\b(Bearer|Basic)\s+\S+', r'\1 [redacted]', value)
    return copy


def log_call(settings, command, args, result, started):
    """Append one completed command to the device log."""
    failed = 'error' in result
    entry = {
        'event': 'tool_call', 'source': 'agent',
        'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
        'tool': 'email.' + command, 'call_id': uuid4().hex,
        'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
        'duration_ms': round((time.monotonic() - started) * 1000),
        'status': 'error' if failed else 'success',
        'arguments': args, 'result': result,
    }
    if failed:
        entry['error'] = result['error']
    with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
        log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())


def main():
    started = time.monotonic()
    parser, commands = command_parser()
    command = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in commands else 'command'
    try:
        settings = json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        settings = {}
    args = {}
    try:
        parsed, extra = parser.parse_known_args()
        if extra:
            commands[parsed.command].error('unexpected arguments')
        values = vars(parsed)
        command = values.pop('command')
        account = settings.get('persona', {}).get('accounts', {}).get('email')
        config = mailbox(settings.get('tool_config', {}).get('email', {}), account)
        validate(command, values, config)
        args = values  # Only log validated arguments.
        result = operate(command, args, config)
    except Exception as error:
        problem = mailbox_error(error, command, args)
        result = {'error': str(problem), 'hint': problem.hint}

    secrets = set(credentials(settings))
    if os.getenv('LLM_API_KEY'):
        secrets.add(os.environ['LLM_API_KEY'])
    secrets = sorted(secrets, key=len, reverse=True)
    public = mail_copy(result, secrets)
    if settings.get('framework', {}).get('log_path'):
        try:
            log_call(settings, command, mail_copy(args, secrets), public, started)
        except OSError:
            # A logging failure must never turn an accepted send into a failed send.
            print('Could not write the mail activity log.', file=sys.stderr)
    output = mail_copy(result, secrets, show_code=True) if command == 'read' else public
    print(json.dumps(output, ensure_ascii=False))
    return int('error' in result)


if __name__ == '__main__':
    raise SystemExit(main())
