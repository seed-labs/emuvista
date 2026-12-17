#!/opt/emuvista-agent/venv/bin/python -I
"""Marketplace tools authenticate as the resident, never as the shop administrator."""
from emuvista_agent.http import ServiceHTTPError, basic, request
from functools import partial
from emuvista_agent.outcome import ToolOutcomeError
from emuvista_agent.observation import Observation, command_arguments, device_settings


PAYMENT_ERRORS = {
    'You cannot purchase from your own wallet': 'You cannot purchase from your own store.',
    'Payment balance is insufficient': 'Your wallet balance is insufficient.',
    'This checkout already has a payment attempt; retry with the original source':
        'This checkout already has a payment attempt. Check the order and use the original source.',
    'Choose a wallet and payment source': 'Omit source for balance or use a linked card ID from payment.cards.',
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


def pay(arguments, shop, payment_session):
    order_id = int(arguments['order'])
    checkout = shop(f'/orders/{order_id}/checkout', {})
    if checkout.get('status') == 'paid':
        return orders({}, shop)
    config, headers = payment_session()
    if checkout['group'] != config['group']:
        raise ToolOutcomeError('rejected', 'Order currency community does not match your payment wallet.',
                               retryable=False, order=order_id)
    payment = {'url': config['accountingURL'], 'timeout': 120}
    session_path = '/checkout/sessions/' + checkout['id']
    session = request(payment, session_path, headers=headers)
    if session.get('status') == 'paid':
        receipt = session
    else:
        if any(item['payee'] == config['account'] for item in session.get('allocations', [])):
            raise ToolOutcomeError('rejected', 'You cannot purchase from your own store.',
                                   retryable=False, order=order_id)
        try:
            receipt = request(payment, session_path + '/pay', method='POST', headers=headers,
                              body={'payer': config['account'], 'source': arguments.get('source', 'balance')},
                              read_error=True)
        except (ServiceHTTPError, OSError) as error:
            reason = payment_reason(error.details) if isinstance(error, ServiceHTTPError) else None
            if reason:
                raise ToolOutcomeError('rejected', reason, retryable=False, order=order_id) from None
            raise ToolOutcomeError('unknown', 'Payment could not be confirmed. Check shop.orders before '
                                   'retrying the same order and source.', retryable=False, order=order_id) from None
    if receipt.get('status') != 'paid':
        reason = payment_reason(receipt)
        if reason:
            raise ToolOutcomeError('rejected', reason, retryable=False, order=order_id)
        raise ToolOutcomeError('pending', 'Payment is not confirmed yet. Check shop.orders for this order.',
                               retryable=False, order=order_id)
    try:
        result = orders({}, shop)
    except (ServiceHTTPError, OSError):
        raise ToolOutcomeError('pending', 'Payment reports paid. Check shop.orders for shop confirmation.',
                               retryable=False, order=order_id) from None
    if not any(item['id'] == order_id and item.get('paid') is True for item in result['orders']):
        raise ToolOutcomeError('pending', 'Payment reports paid. Check shop.orders for shop confirmation.',
                               retryable=False, order=order_id)
    return {'payment': receipt, 'orders': result['orders']}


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
            from emuvista_tools_payment.client import login, wallet

            payment_account = arguments['wallet']
            payments = settings['tool_config']['payment']
            payment_provider = payments[payment_account.get('instance') or next(iter(payments))]
            payment_config = wallet(payment_provider, payment_account)
            result = pay(arguments, shop, lambda: login(payment_config))
        else:
            result = COMMANDS[operation](arguments, shop)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
