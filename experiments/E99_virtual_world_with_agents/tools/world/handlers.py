"""Expose world observations to LangChain."""

from functools import partial
from .skills.world.scripts.world import link_card as compose_link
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


def link_card(arguments, context):
    bank = arguments['bank']
    context.tools.invoke('payment.banks', {}, source='card_link')
    from emuvista_tools_payment.client import bank_request, configuration
    def authorize(authorization_url, redirect_uri, card_id):
        from emuvista_tools_bank.client import authorize_card
        return authorize_card(context, bank, authorization_url, redirect_uri, card_id)

    return compose_link(bank, arguments['cardNumber'], configuration(context),
                        partial(bank_request, context),
                        lambda: context.tools.invoke('bank.cards', {'bank': bank}, source='card_link'),
                        authorize)
