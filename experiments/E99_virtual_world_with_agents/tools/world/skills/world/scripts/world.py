#!/opt/emuvista-agent/venv/bin/python -I
"""Observe available services and connect a chosen bank card to a payment wallet."""

from functools import partial
import re
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler

from emuvista_agent.http import client, request
from emuvista_agent.observation import Observation, command_arguments, device_settings


def link_card(bank, number, payment, payment_request, get_cards, authorize_card):
    number = re.sub(r'[ -]', '', arguments['cardNumber'])
    if not re.fullmatch(r'[0-9]{16,19}', number):
        raise ValueError('A full card number is required')
    providers = payment_request('/providers')['banks']
    if bank not in {provider['id'] for provider in providers}:
        raise ValueError('Bank is not offered by the payment service')
    own_cards = get_cards()
    selected = next((card for card in own_cards if card['number'] == number), None)
    if selected is None:
        raise ValueError('Card does not belong to this agent at the selected bank')
    if selected['status'] != 'active':
        raise ValueError('Card is not active')

    redirect = payment.get('redirectURI', payment['url'].rstrip('/') + '/bank-accounts')
    target, base = urlsplit(redirect), urlsplit(payment['url'])
    if (target.scheme != 'http' or target.netloc != base.netloc
            or target.path != '/bank-accounts' or target.query or target.fragment):
        raise ValueError('Card callback must use this payment service inside the emulator')
    prepared = payment_request('/links', {
        'bank': bank, 'cardNumber': number, 'redirectURI': redirect,
    })
    # Authorization codes, OTPs and cookies stay inside these clients.
    callback = authorize_card(
        prepared['authorizationURL'], redirect, selected['cardId'])
    linked = payment_request('/links/complete', callback)
    sources = payment_request('/sources')['sources']
    source = next((source for source in sources if source['id'] == linked['id']), None)
    return {'status': 'linked', 'linked': True, 'source': linked['id'], 'bank': bank,
            'maskedCard': number[-4:], 'available': source['available'] if source else False}


def probe(name, config):
    try:
        transport = client(config)
        if config.get('certificate'):
            transport.add_handler(HTTPSHandler(
                context=ssl.create_default_context(cadata=config['certificate'])))
        with transport.open(config['url'], timeout=8) as response:
            return {'service': name, 'reachable': True, 'ready': response.status < 500, 'status': response.status}
    except HTTPError as error:
        return {'service': name, 'reachable': True, 'ready': error.code < 500, 'status': error.code}
    except (OSError, URLError):
        return {'service': name, 'reachable': False, 'error': 'Service is unreachable'}


def link_wallet_card(arguments, settings):
    from emuvista_tools_bank.client import consent_to_card, login as bank_login
    from emuvista_tools_payment.client import banking, login as wallet_login, wallet
    from emuvista_agent.mail import mailbox

    providers = settings['tool_config']
    bank = arguments['bank']
    bank_account = arguments['bank_account']
    bank_config = {**providers['bank'][bank], 'email': bank_account['email'],
                   'password': bank_account['password']}
    mail = mailbox(providers['email'], arguments['mailbox'])
    payment_account = arguments['wallet']
    payments = providers['payment']
    payment = wallet(payments[payment_account.get('instance') or next(iter(payments))], payment_account)
    bank_session = None

    def get_cards():
        nonlocal bank_session
        bank_session = bank_login(bank_config, mail, settings['identity'])
        opener, headers = bank_session
        return request(bank_config, '/api/v1/cards', opener=opener, headers=headers)

    def authorize(authorization_url, redirect_uri, card_id):
        return consent_to_card(bank_config, *bank_session, authorization_url, redirect_uri, card_id)

    return link_card(bank, arguments['cardNumber'], payment, partial(banking, *wallet_login(payment)),
                     get_cards, authorize)


def main():
    operation, arguments = command_arguments('Observe the world or link your card.', ('catalog', 'probe', 'link_card'))
    settings = device_settings()
    observation = Observation(settings, 'world.' + operation, arguments)
    try:
        services = {name: info for providers in settings['tool_config'].values() for name, info in providers.items()}
        if operation == 'link_card':
            result = link_wallet_card(arguments, settings)
        elif operation == 'probe':
            name = arguments['service']
            result = probe(name, services[name])
        else:
            result = {'services': {name: {'name': info.get('name', name)} for name, info in services.items()}}
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
