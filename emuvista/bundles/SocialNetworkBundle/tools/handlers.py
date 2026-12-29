"""Expose social network operations to LangChain, with the device's own token."""

from .skills.social.scripts.client import COMMANDS, session_for


def _run(operation, arguments, context):
    session = session_for(context.tool_config.get('social', {}), context.accounts.get('social'),
                          arguments.get('instance'))
    return COMMANDS[operation](session, arguments)


def timeline(arguments, context):
    return _run('timeline', arguments, context)


def hashtag(arguments, context):
    return _run('hashtag', arguments, context)


def open_post(arguments, context):
    return _run('open', arguments, context)


def post(arguments, context):
    return _run('post', arguments, context)


def delete(arguments, context):
    return _run('delete', arguments, context)


def like(arguments, context):
    return _run('like', arguments, context)


def unlike(arguments, context):
    return _run('unlike', arguments, context)


def boost(arguments, context):
    return _run('boost', arguments, context)


def unboost(arguments, context):
    return _run('unboost', arguments, context)


def profile(arguments, context):
    return _run('profile', arguments, context)


def edit_profile(arguments, context):
    return _run('edit_profile', arguments, context)


def follow(arguments, context):
    return _run('follow', arguments, context)


def unfollow(arguments, context):
    return _run('unfollow', arguments, context)


def notifications(arguments, context):
    return _run('notifications', arguments, context)


def search(arguments, context):
    return _run('search', arguments, context)
