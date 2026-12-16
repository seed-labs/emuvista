#!/opt/emuvista-agent/venv/bin/python -I
"""Use your account at the simulated stock exchange."""

from functools import partial
from pathlib import Path
import re
from urllib.parse import quote

from emuvista_agent.http import request
from emuvista_agent.mail import mailbox, messages
from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_tools_stock.client import login, opener


QUERIES = {'cash': '/cash', 'positions': '/positions', 'orders': '/orders', 'bank_links': '/bank-links'}
SUBMISSIONS = {
    'place_order': ('/orders', ('client_order_id', 'symbol', 'side', 'quantity', 'limit_price')),
    'buy_from_system': ('/system-purchases', ('client_order_id', 'symbol', 'quantity', 'max_unit_price')),
    'deposit': ('/cash/deposits', ('id', 'bank_link_id', 'amount')),
}
COMMANDS = (*QUERIES, *SUBMISSIONS, 'register', 'verify_email', 'login', 'market', 'cancel_order',
            'bank_cards', 'link_bank_card', 'unlink_bank_card', 'deposit_status')


def register_account(config, transport, name):
    return request(config, '/api/v1/accounts/register', method='POST', opener=transport,
                   body={'email': config['email'], 'password': config['password'], 'display_name': name})


def verify_account(config, transport, mail, previous=0):
    for message in reversed(messages(mail, 30)):
        if message['uid'] <= previous or config['sender'].lower() not in message['from'].lower():
            continue
        match = re.search(r'verification code is ([0-9]{6})', message['body'], re.IGNORECASE)
        if match:
            return request(config, '/api/v1/accounts/verify-email', method='POST', opener=transport,
                           body={'email': config['email'], 'code': match.group(1)})
    raise RuntimeError('Stock Service verification email was not found')


def card_details(cards):
    return [{'cardId': card['cardId'], 'name': card['name'], 'maskedCard': '••••' + str(card['number'])[-4:],
             'currency': card['currency'], 'status': card['status'], 'balanceMinor': card['balanceMinor']}
            for card in cards]


def link_card(stock, bank, card_id, cards, authorize):
    selected = next((card for card in cards if str(card.get('cardId')) == card_id), None)
    if selected is None or selected.get('status') != 'active':
        raise ValueError('Choose an active card from bank.cards')
    begin = stock('/api/v1/bank-links', method='POST', body={
        'bank': bank, 'card_id': selected['cardId'], 'card_number': selected['number'],
    })
    callback = authorize(begin['authorization_url'], begin['redirect_uri'], selected['cardId'])
    return stock('/api/v1/bank-links/complete', method='POST', body=callback)


def stock_operation(operation, arguments, settings):
    providers = settings['tool_config']
    exchanges = providers['stock']
    provider = exchanges[arguments.get('instance') or next(iter(exchanges))]
    if operation == 'market':
        return request(provider, '/api/v1/market/' + quote(arguments['symbol'], safe=''), opener=opener(provider))

    if operation in ('bank_cards', 'link_bank_card'):
        from emuvista_tools_bank.client import consent_to_card, login as bank_login

        bank = arguments['bank']
        account = arguments['bank_account']
        bank_config = {**providers['bank'][bank], 'email': account['email'], 'password': account['password']}
        mail = mailbox(providers['email'], arguments['mailbox'])
        bank_transport, bank_headers = bank_login(bank_config, mail, settings['identity'])
        cards = request(bank_config, '/api/v1/cards', opener=bank_transport, headers=bank_headers)
        if operation == 'bank_cards':
            return card_details(cards)

    config = {**provider, 'email': arguments['email'], 'password': arguments['password']}
    if operation == 'register':
        return register_account(config, opener(config), arguments['name'])
    if operation == 'verify_email':
        return verify_account(config, opener(config), mailbox(providers['email'], arguments['mailbox']))

    transport, headers = login(config)
    stock = partial(request, config, opener=transport, headers=headers)
    if operation == 'login':
        return {'status': 'authenticated', 'email': config['email']}
    if operation == 'link_bank_card':
        return link_card(stock, bank, arguments['card_id'], cards,
                         partial(consent_to_card, bank_config, bank_transport, bank_headers))
    if operation in QUERIES:
        return stock('/api/v1' + QUERIES[operation])
    if operation in SUBMISSIONS:
        route, fields = SUBMISSIONS[operation]
        body = {key: arguments[key] for key in fields if key in arguments}
        return stock('/api/v1' + route, method='POST', body=body)
    if operation == 'unlink_bank_card':
        return stock('/api/v1/bank-links/' + quote(arguments['bank_link_id'], safe=''), method='DELETE')
    if operation == 'cancel_order':
        return stock('/api/v1/orders/' + quote(arguments['client_order_id'], safe='') + '/cancel',
                     method='POST', body={})
    return stock('/api/v1/cash/deposits/' + quote(arguments['id'], safe=''))


def main():
    operation, arguments = command_arguments('Use the stock exchange.', COMMANDS)
    settings = device_settings()
    observation = Observation(settings, 'stock.' + operation, arguments)
    try:
        result = stock_operation(operation, arguments, settings)
        if operation in ('verify_email', 'login'):
            (Path(settings['framework']['state_directory']).parent / 'stock.ready').touch()
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
