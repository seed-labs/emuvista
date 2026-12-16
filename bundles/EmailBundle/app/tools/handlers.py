"""Keep the LangChain email tool contract while sharing the application client."""

import imaplib
from .skill.scripts import email


def configuration(context):
    return email.mailbox(context.tool_config['email'], context.accounts['email'])


def inbox(arguments, context):
    config = configuration(context)
    with imaplib.IMAP4(config['hostname'], config.get('imapPort', 143), timeout=15) as client:
        client.login(config['email'], config['password'])
        email.checked(client.select('INBOX', readonly=True), 'open the inbox')
        result = []
        for uid in reversed(email.search(client, 'ALL')[-5:]):
            message = email.read_message(client, uid)
            result.append({'uid': uid, **email.contents(message), 'messageId': str(message.get('Message-ID', '')),
                           'inReplyTo': str(message.get('In-Reply-To', ''))})
        return result


def send(arguments, context):
    config = configuration(context)
    recipient = email.address(arguments['recipient'], email.contacts(context.knowledge))
    return email.send(config, recipient, arguments['subject'], arguments['body'], arguments.get('inReplyTo'))
