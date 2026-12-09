"""Marketplace tools authenticate as the resident, never as the shop administrator."""
from emuvista_agent.http import ServiceHTTPError, basic, request
from emuvista_agent.outcome import ToolOutcomeError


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


def shop_request(context, path, body=None):
    account = context.accounts['shop']
    providers = context.tool_config['shop']
    provider = providers[account.get('instance') or next(iter(providers))]
    email = account.get('email', context.accounts['email']['email'])
    return request({**provider, 'url': provider['url'] + '/wp-json/emuvista/v1', 'timeout': 120}, path,
                   method='GET' if body is None else 'POST', body=body,
                   headers={'Authorization': basic(email, account['password'])})


def catalog(arguments, context):
    return shop_request(context, '/catalog')


def open_store(arguments, context):
    return shop_request(context, '/stores', arguments)


def publish(arguments, context):
    return shop_request(context, '/products', arguments)


def order(arguments, context):
    return shop_request(context, '/orders', arguments)


def checkout(arguments, context):
    return shop_request(context, f'/orders/{arguments["order"]}/checkout', {})


def pay(arguments, context):
    order_id = arguments['order']
    if hasattr(context, 'tools'):
        context.tools.invoke('payment.banks', {}, source='checkout')
    elif 'payment.banks' not in context.config['allowed_tools']:
        raise PermissionError('Payment is unavailable for this resident')
    from emuvista_tools_payment.client import connection
    checkout = shop_request(context, f'/orders/{order_id}/checkout', {})
    if checkout.get('status') == 'paid':
        return orders({}, context)
    config, headers = connection(context)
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
        result = orders({}, context)
    except (ServiceHTTPError, OSError):
        raise ToolOutcomeError('pending', 'Payment reports paid. Check shop.orders for shop confirmation.',
                               retryable=False, order=order_id) from None
    if not any(item['id'] == order_id and item.get('paid') is True for item in result['orders']):
        raise ToolOutcomeError('pending', 'Payment reports paid. Check shop.orders for shop confirmation.',
                               retryable=False, order=order_id)
    return {'payment': receipt, 'orders': result['orders']}


def orders(arguments, context):
    return shop_request(context, '/orders')


def sales(arguments, context):
    return shop_request(context, '/sales')


def downloads(arguments, context):
    return shop_request(context, '/downloads')


def read_download(arguments, context):
    return shop_request(context, f'/downloads/{arguments["product"]}')
