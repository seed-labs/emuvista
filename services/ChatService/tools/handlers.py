"""Expose chat operations to LangChain."""

from emuvista_agent.outcome import ToolOutcomeError
from .skills.chat.scripts import chat


def _provider(arguments, context):
    return chat.chat_provider(context.tool_config['chat'], arguments.get('instance') or '')


def contact_username(context, recipient):
    knowledge = getattr(context, 'knowledge', {})
    contacts = knowledge.get('chatContacts')
    if contacts is None:
        contacts = [{'name': name, 'username': username}
                    for name, username in knowledge.get('chatUsernames', {}).items()]
    matches = [contact for contact in contacts if any(
        contact.get(field, '').casefold() == recipient.casefold() for field in ('name', 'email', 'username'))]
    if len(matches) > 1:
        candidates = [contact.get('email') or contact['username'] for contact in matches]
        raise ToolOutcomeError('invalid_input', 'Several contacts match. Choose a recipient by email or username.',
                               retryable=False, candidates=candidates)
    return matches[0]['username'] if matches else recipient.removeprefix('basic:')


def register(arguments, context):
    return chat.register(arguments, _provider(arguments, context), context.accounts['chat'])


def conversations(arguments, context):
    return chat.conversations(arguments, _provider(arguments, context), context.accounts['chat'])


def find(arguments, context):
    return chat.find(arguments, _provider(arguments, context), context.accounts['chat'])


def read(arguments, context):
    return chat.read(arguments, _provider(arguments, context), context.accounts['chat'])


def send(arguments, context):
    recipient = arguments['recipient'].strip()
    if not chat.USER_ID.fullmatch(recipient):
        recipient = contact_username(context, recipient)
    return chat.send({**arguments, 'recipient': recipient}, _provider(arguments, context), context.accounts['chat'])
