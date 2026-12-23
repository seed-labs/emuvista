"""Expose the Chat client to LangChain using the resident's configured login."""

from functools import partial

from .skill.scripts.client import Chat, ChatError


def operate(command, arguments, context):
    providers = context.tool_config['chat']
    account = context.accounts['chat']
    instance = arguments.get('instance') or account.get('instance')
    if not instance and len(providers) == 1:
        instance = next(iter(providers))
    if instance not in providers:
        raise ChatError('Choose a chat server.', 'Set instance to one of ' + ', '.join(providers) + '.')

    if command in ('register', 'login'):
        arguments = account
    return Chat(providers[instance], context.identity).operate(command, arguments)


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
