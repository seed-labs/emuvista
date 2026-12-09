#!/opt/emuvista-agent/venv/bin/python -I
"""Native wallet APIs using only this agent's payment identity."""
import uuid
import re
from urllib.parse import urlencode
from emuvista_agent.http import request
from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_tools_payment.client import banking, login, recipient_id, wallet


def balance(arguments, config, headers):
    data = request({**config, 'url': config['accountingURL']},
                   '/accounts/' + config['account'], headers=headers)['data']
    return {'balanceMinor': data['attributes']['balance'], 'currency': 'USD'}


def transfer(arguments, config, headers):
    payee = recipient_id(config, arguments['recipient'])
    identifier = arguments['id']
    uuid.UUID(identifier)
    data = {'data': {'type': 'transfers', 'id': identifier, 'attributes': {'state': 'committed',
                                                                           'amount': arguments['amountMinor'], 'meta': {'description': arguments['description']}},
                     'relationships': {'payer': {'data': {'type': 'accounts', 'id': config['account']}},
                                       'payee': {'data': {'type': 'accounts', 'id': payee}}}}}
    response = request({**config, 'url': config['accountingURL']},
                       '/transfers', method='POST', headers=headers, body=data)
    return {'id': response['data']['id'], 'state': response['data']['attributes']['state']}


def banks(arguments, config, headers):
    return banking(config, headers, '/providers')


def cards(arguments, config, headers):
    return banking(config, headers, '/sources')


def card_payments(arguments, config, headers):
    if 'id' in arguments and str(uuid.UUID(arguments['id'])) != arguments['id']:
        raise ValueError('Payment id must be a canonical UUID')
    payments = banking(config, headers, '/payments')['payments']
    if 'id' in arguments:
        return {'payments': [payment for payment in payments if payment['id'] == arguments['id']]}
    return {'payments': payments[:20]}


def card_payment(arguments, config, headers):
    identifier = arguments['id']
    if str(uuid.UUID(identifier)) != identifier:
        raise ValueError('Payment id must be a canonical UUID')
    if not re.fullmatch(r'[a-f0-9]{32}', arguments['source']):
        raise ValueError('Source must be a linked card identifier from payment.cards')
    # Ownership, card availability and currency are checked by the payment/bank APIs.
    return banking(config, headers, '/payments', {
        'id': identifier, 'source': arguments['source'], 'payer': config['account'],
        'payee': recipient_id(config, arguments['recipient']),
        'amountMinor': arguments['amountMinor'], 'description': arguments['description'],
    })


def _receipt(resource, config):
    attributes = resource['attributes']
    relationships = resource['relationships']
    return {'id': resource['id'], 'state': attributes['state'],
            'amountMinor': attributes['amount'], 'currency': config.get('currency', 'USD'),
            'created': attributes.get('created', ''),
            'payer': relationships['payer']['data']['id'], 'payee': relationships['payee']['data']['id'],
            'meta': attributes.get('meta') or {}}


def receipt(arguments, config, headers):
    identifier = arguments['id']
    if str(uuid.UUID(identifier)) != identifier:
        raise ValueError('Transfer id must be a canonical UUID')
    try:
        resource = request(
            {**config, 'url': config['accountingURL']}, '/transfers/' + identifier, headers=headers)['data']
        return _receipt(resource, config)
    except RuntimeError as error:
        if str(error) != 'Service returned HTTP 404':
            raise
    return _card_receipt(banking(config, headers, '/payments/' + identifier))


def _card_receipt(payment):
    return {'id': payment['id'], 'state': 'committed' if payment['status'] == 'completed' else
            ('failed' if payment['status'] == 'failed' else 'pending'),
            'amountMinor': payment['amountMinor'], 'currency': payment['currency'],
            'payer': payment['payer'], 'payee': payment['payee'], 'created': payment['created'],
            'meta': {'description': payment['description'], 'bankFunding': payment['id'],
                     'bank': payment['bank'], 'bankTransactionId': payment.get('bankTransactionId')}}


def history(arguments, config, headers):
    query = urlencode({'filter[account]': config['account'], 'sort': '-created'})
    resources = request({**config, 'url': config['accountingURL']},
                        '/transfers?' + query, headers=headers)['data']
    transfers = [_receipt(resource, config) for resource in resources[:20]]
    transfers.extend(_card_receipt(payment)
                     for payment in banking(config, headers, '/payments')['payments'])
    return {'transfers': sorted(transfers, key=lambda item: item.get('created', ''), reverse=True)[:20]}


COMMANDS = {
    'balance': balance,
    'transfer': transfer,
    'banks': banks,
    'cards': cards,
    'card_payments': card_payments,
    'card_payment': card_payment,
    'receipt': receipt,
    'history': history,
}


def main():
    operation, arguments = command_arguments('Use your payment wallet.', COMMANDS)
    settings = device_settings()
    observation = Observation(settings, 'payment.' + operation, arguments)
    try:
        providers = settings['tool_config']['payment']
        provider = providers[arguments.get('instance') or next(iter(providers))]
        account = {key: arguments[key] for key in ('email', 'password', 'group')}
        result = COMMANDS[operation](arguments, *login(wallet(provider, account)))
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
