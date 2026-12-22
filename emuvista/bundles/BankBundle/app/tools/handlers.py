"""Bank customer queries through each resident's own authenticated session."""

from emuvista_agent.http import request
from .client import BankSession, configuration, connection


def login(arguments, context):
    config = configuration(context, arguments.get('bank'))
    return BankSession(config, context.identity).login(config['email'], config['password'])


def verify_email(arguments, context):
    config = configuration(context, arguments.get('bank'))
    return BankSession(config, context.identity).verify_email(arguments['otp'])


def read(context, path, bank=None):
    config, opener, headers = connection(context, bank)
    return request(config, '/api/v1/' + path, opener=opener, headers=headers)


def accounts(arguments, context):
    return read(context, 'savings', arguments.get('bank'))


def cards(arguments, context):
    if 'card' in arguments:
        session = BankSession(configuration(context, arguments.get('bank')), context.identity)
        session.connection()
        return session.card_for_consent(arguments['card'])
    return read(context, 'cards', arguments.get('bank'))


def card_payments(arguments, context):
    return read(context, 'card-payments', arguments.get('bank'))


def products(arguments, context):
    return read(context, 'customer-accounts/products', arguments.get('bank'))


def open_account(arguments, context):
    config, opener, headers = connection(context, arguments.get('bank'))
    return request(config, '/api/v1/customer-accounts', method='POST', opener=opener, headers=headers,
                   body={'productId': arguments['productId'], 'id': arguments['id']})


def issue_card(arguments, context):
    config, opener, headers = connection(context, arguments.get('bank'))
    return request(config, '/api/v1/cards', method='POST', opener=opener, headers=headers,
                   body={'accountId': arguments['accountId'], 'id': arguments['id']})
