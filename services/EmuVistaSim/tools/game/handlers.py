"""Send game commands and pay for purchases through the resident's Payment tools."""

from time import sleep

from emuvista_agent.http import ServiceHTTPError, request


def command(arguments, context):
    text = arguments['command']
    providers = context.tool_config['game']
    game = providers.get('game', providers)
    words = text.split(maxsplit=1)
    if words and words[0].lower() == 'buy':
        return buy(context, game, text)
    return send_command(game, {'command': text})


def send_command(game, body):
    try:
        return request(game, '/command', method='POST', body=body, read_error=True)
    except ServiceHTTPError as exc:
        if exc.status == 503 and isinstance(exc.details, dict) and exc.details.get('error'):
            raise RuntimeError(exc.details['error']) from exc
        raise


def buy(context, game, text):
    if game.get('shop'):
        required = {'payment.balance', 'payment.banks', 'shop.order', 'shop.pay'}
    else:
        required = {'payment.balance', 'payment.transfer', 'payment.receipt'}
    if not required.issubset(context.tools.allowed) or not (game.get('shop') or game.get('purchase_token')):
        return {'action_status': 'denied', 'result': '当前居民未启用钱包购物。'}
    balance = context.tools.invoke('payment.balance', {}, source='buy')
    body = {'command': text, 'budget_minor': balance['balanceMinor']}
    result = send_command(game, body)
    if isinstance(result, dict) and result.get('checkout_walk_id'):
        # Wait outside the game process. The server checks the walk again before quoting.
        sleep(result['walk']['remaining_seconds'])
        result = send_command(game, {**body, 'checkout_walk_id': result['checkout_walk_id']})
    if isinstance(result, dict) and result.get('action_status') == 'payment_required':
        if game.get('shop'):
            from .checkout import shop_purchase

            return shop_purchase(result, context.name,
                                 lambda args: context.tools.invoke('shop.order', args, source='buy'),
                                 lambda args: context.tools.invoke('shop.pay', args, source='buy'))
        return pay(context, game, result)
    return result


def pay(context, game, purchase):
    transfer = purchase['transfer']
    tx = transfer['id']
    pending = {'action_status': 'pending', 'transfer_id': tx,
               'result': '购买尚未确认，请先查背包和支付记录，勿另行转账。'}
    try:
        receipt = None
        if purchase['retry']:
            try:
                receipt = context.tools.invoke('payment.receipt', {'id': tx}, source='buy')
            except ServiceHTTPError as exc:
                if exc.status != 404:
                    raise
        if receipt is None:
            try:
                context.tools.invoke('payment.transfer', transfer, source='buy')
            except (ServiceHTTPError, OSError):
                # A lost response may still mean a debit. Check the same UUID.
                pass
            receipt = context.tools.invoke('payment.receipt', {'id': tx}, source='buy')
        if (receipt.get('id') != tx or receipt.get('state') != 'committed'
                or receipt.get('payer') != purchase['payer'] or receipt.get('payee') != purchase['payee']
                or receipt.get('amountMinor') != transfer['amountMinor'] or receipt.get('currency') != 'USD'):
            return pending
        return request(game, '/purchase/confirm', method='POST',
                       headers={'X-Purchase-Key': game['purchase_token']},
                       body={'id': tx, 'product': purchase['product']})
    except (ServiceHTTPError, OSError):
        return pending
