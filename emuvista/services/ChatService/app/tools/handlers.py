"""Expose the Chat client to LangChain using the resident's configured login."""

from functools import partial

from emuvista_agent.outcome import ToolOutcomeError
from .client import Chat, ChatError


def operate(command, arguments, context):
    providers = context.tool_config['chat']
    account = context.accounts['chat']
    instance = arguments.get('instance') or account.get('instance')
    if not instance and len(providers) == 1:
        instance = next(iter(providers))
    if instance not in providers:
        raise ToolOutcomeError('invalid_input', 'Choose a chat server.', retryable=False,
                               hint='Set instance to one of ' + ', '.join(providers) + '.')

    if command in ('register', 'login'):
        arguments = account
    try:
        return Chat(providers[instance], context.identity).operate(command, arguments)
    except ChatError as error:
        details = {'hint': error.hint}
        if error.candidates:
            details['candidates'] = error.candidates
        raise ToolOutcomeError('invalid_input', str(error), retryable=False, **details) from None


register = partial(operate, 'register')
login = partial(operate, 'login')
logout = partial(operate, 'logout')
find = partial(operate, 'find')
add_friend = partial(operate, 'add_friend')
friend_requests = partial(operate, 'friend_requests')
accept_friend = partial(operate, 'accept_friend')
reject_friend = partial(operate, 'reject_friend')
contacts = partial(operate, 'contacts')
remark = partial(operate, 'remark')
remove_friend = partial(operate, 'remove_friend')
conversations = partial(operate, 'conversations')
send = partial(operate, 'send')
read = partial(operate, 'read')
