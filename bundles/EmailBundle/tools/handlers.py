"""Expose email operations to LangChain."""

from emuvista_agent.mail import configuration, messages
from .skills.email.scripts.email import send as send_message


def inbox(arguments, context):
    return list(reversed(messages(configuration(context))))


def send(arguments, context):
    config = configuration(context)
    if arguments['recipient'] != config['email'] and arguments['recipient'] not in context.knowledge['emails']:
        raise ValueError('recipient is not in the world directory')
    return send_message(arguments, config)
