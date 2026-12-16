#!/opt/emuvista-agent/venv/bin/python -I
"""SMTP and IMAP from the agent's own mailbox."""
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import imaplib
import re
import smtplib
from emuvista_agent.mail import mailbox, messages, save_sent
from emuvista_agent.observation import Observation, command_arguments, device_settings


def send(arguments, config):
    if not arguments['body'].strip():
        raise ValueError('Email body must not be empty')
    message = EmailMessage()
    message['From'] = config['email']
    message['To'] = arguments['recipient']
    message['Subject'] = arguments['subject']
    message['Date'] = formatdate(localtime=False)
    message['Message-ID'] = make_msgid(domain=config['email'].split('@')[1])
    if arguments.get('inReplyTo'):
        parent = arguments['inReplyTo']
        if not re.fullmatch(r'<[^<>\s]+@[^<>\s]+>', parent):
            raise ValueError('Invalid reply message identifier')
        message['In-Reply-To'] = parent
        message['References'] = parent
    message.set_content(arguments['body'])
    with smtplib.SMTP(config['hostname'], config.get('smtpPort', 587), timeout=15) as client:
        client.login(config['email'], config['password'])
        client.send_message(message)
    result = {'sent': True, 'sender': config['email'], 'recipient': arguments['recipient'],
              'subject': arguments['subject'], 'messageId': str(message['Message-ID'])}
    try:
        result.update(savedToSent=True, sentFolder=save_sent(config, message))
    except (OSError, RuntimeError, imaplib.IMAP4.error) as error:
        result.update(savedToSent=False, warning='SMTP accepted the message, but its Sent copy could not be saved (' +
                      type(error).__name__ + '). Do not resend solely because filing failed.')
    return result


def main():
    operation, arguments = command_arguments('Read or send email.', ('inbox', 'send'))
    settings = device_settings()
    observation = Observation(settings, 'email.' + operation, arguments)
    try:
        account = {key: arguments[key] for key in ('email', 'password', 'instance') if key in arguments}
        config = mailbox(settings['tool_config']['email'], account)
        contacts = settings['persona'].get('knowledge', {}).get('emails')
        if (operation == 'send' and contacts is not None and arguments['recipient'] != config['email']
                and arguments['recipient'] not in contacts):
            raise ValueError('recipient is not in the world directory')
        result = list(reversed(messages(config))) if operation == 'inbox' else send(arguments, config)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
