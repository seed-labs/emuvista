"""Expose world observations to LangChain."""

from .skills.world.scripts.world import probe as check_service


def catalog(arguments, context):
    services = {name: {'name': settings.get('name', name)}
                for providers in context.tool_config.values() for name, settings in providers.items()}
    return {**context.knowledge, 'services': services}


def probe(arguments, context):
    services = {name: settings for providers in context.tool_config.values() for name, settings in providers.items()}
    name = arguments['service']
    if name not in services:
        raise ValueError('unknown service')
    return check_service(name, services[name])
