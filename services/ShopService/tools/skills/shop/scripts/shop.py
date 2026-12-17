#!/opt/emuvista-agent/venv/bin/python -I
"""Marketplace tools authenticate as the resident, never as the shop administrator."""
from functools import partial
from http.client import HTTPException

from emuvista_agent.http import ServiceHTTPError, basic, request
from emuvista_agent.outcome import ToolOutcomeError
from emuvista_agent.observation import Observation, command_arguments, device_settings


PAYMENT_ERRORS = {
    'You cannot purchase from your own wallet': 'You cannot purchase from your own store.',
    'Payment balance is insufficient': 'Your wallet balance is insufficient.',
    'Choose a wallet and payment source': 'Use both bank and card for a linked card, or omit both for balance.',
}


def payment_reason(details):
    """Map recognized Payment errors without exposing arbitrary response bodies."""
    if not isinstance(details, dict):
        return None
    errors = details.get('errors', [])
    records = [details, *errors] if isinstance(errors, list) else [details]
    for record in records:
        if isinstance(record, dict):
            for key in ('detail', 'message', 'error'):
                value = record.get(key)
                if isinstance(value, str) and value in PAYMENT_ERRORS:
                    return PAYMENT_ERRORS[value]
    return None


def shop_request(provider, account, path, body=None):
    return request({**provider, 'url': provider['url'] + '/wp-json/emuvista/v1', 'timeout': 120}, path,
                   method='GET' if body is None else 'POST', body=body,
                   headers={'Authorization': basic(account['email'], account['password'])})


def catalog(arguments, shop):
    return shop('/catalog')


def open_store(arguments, shop):
    return shop('/stores', {'name': arguments['name']})


def publish(arguments, shop):
    product = {key: arguments[key] for key in ('title', 'description', 'priceMinor', 'content') if key in arguments}
    return shop('/products', product)


def order(arguments, shop):
    return shop('/orders', {'requestId': arguments['requestId'], 'items': arguments['items']})


def checkout(arguments, shop):
    return shop(f'/orders/{int(arguments["order"])}/checkout', {})


def checkout_status(payment, path, headers):
    try:
        session = request(payment, path, headers=headers)
        return session if isinstance(session, dict) else {}
    except (ServiceHTTPError, HTTPException, OSError):
        return {}


def pay(arguments, shop, payment_session):
    if 'source' in arguments or ('card' in arguments) != ('bank' in arguments):
        raise ToolOutcomeError('rejected', 'Specify both bank name and card ending, or omit both for wallet balance.',
                               retryable=False)
    order_id = int(arguments['order'])
    checkout_info = checkout(arguments, shop)
    if checkout_info.get('status') == 'paid':
        return {'status': 'paid', **orders({}, shop)}
    config, headers = payment_session(group=checkout_info['group'])
    if checkout_info['group'] != config['group']:
        raise ToolOutcomeError('rejected', 'Order currency community does not match your payment wallet.',
                               retryable=False, order=order_id)
    payment = {'url': config['accountingURL'], 'timeout': 120}
    session_path = '/checkout/sessions/' + checkout_info['id']
    receipt = checkout_status(payment, session_path, headers)
    if receipt.get('status') == 'unpaid':
        if any(item['payee'] == config['account'] for item in receipt['allocations']):
            raise ToolOutcomeError('rejected', 'You cannot purchase from your own store.',
                                   retryable=False, order=order_id)
        source = 'balance'
        if 'card' in arguments:
            from emuvista_tools_payment.client import linked_card

            source = linked_card(config, headers, arguments['bank'], arguments['card'])['id']
        try:
            receipt = request(payment, session_path + '/pay', method='POST', headers=headers,
                              body={'payer': config['account'], 'source': source},
                              read_error=True)
        except (ServiceHTTPError, HTTPException, OSError) as error:
            reason = payment_reason(error.details) if isinstance(error, ServiceHTTPError) else None
            if reason:
                raise ToolOutcomeError('rejected', reason, retryable=False, order=order_id) from None
            receipt = None
        # A lost response may follow a successful debit. Only read the original checkout.
        if not isinstance(receipt, dict) or not receipt.get('status'):
            receipt = checkout_status(payment, session_path, headers)

    status = receipt.get('status')
    if status != 'paid':
        if status == 'failed':
            hint = payment_reason(receipt) or 'Payment failed. Check your payment receipt and contact the shop.'
        elif status == 'debited':
            hint = 'The bank confirmed a debit. The order is awaiting payment confirmation. Do not pay again.'
        elif status in ('pending', 'processing'):
            status = 'processing'
            hint = 'Payment is being checked. Wait for confirmation or check orders. Do not pay again.'
        else:
            status = 'unknown'
            hint = 'Payment could not be confirmed. Check orders and your payment receipt. Do not pay again.'
        return {'order': order_id, 'status': status, 'hint': hint}

    try:
        result = orders({}, shop)
    except (ServiceHTTPError, HTTPException, OSError):
        result = {}
    if not any(item['id'] == order_id and item.get('paid') is True for item in result.get('orders', [])):
        return {'order': order_id, 'status': 'paid',
                'hint': 'Payment completed. Wait for the shop to confirm the order. Do not pay again.'}
    return {'status': 'paid', 'payment': receipt, 'orders': result['orders']}


def orders(arguments, shop):
    return shop('/orders')


def sales(arguments, shop):
    return shop('/sales')


def downloads(arguments, shop):
    return shop('/downloads')


def read_download(arguments, shop):
    return shop(f'/downloads/{int(arguments["product"])}')


COMMANDS = {
    'catalog': catalog,
    'open_store': open_store,
    'publish': publish,
    'order': order,
    'checkout': checkout,
    'pay': pay,
    'orders': orders,
    'sales': sales,
    'downloads': downloads,
    'read_download': read_download,
}


def main():
    operation, arguments = command_arguments('Use the marketplace.', COMMANDS)
    settings = device_settings()
    observation = Observation(settings, 'shop.' + operation, arguments)
    try:
        providers = settings['tool_config']['shop']
        provider = providers[arguments.get('instance') or next(iter(providers))]
        account = {key: arguments[key] for key in ('email', 'password')}
        shop = partial(shop_request, provider, account)
        if operation == 'pay':
            from emuvista_tools_payment.client import PaymentSession

            payment = PaymentSession(settings, arguments.get('paymentInstance'))
            result = pay(arguments, shop, partial(payment.connection, wallet=arguments.get('wallet')))
        else:
            result = COMMANDS[operation](arguments, shop)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
