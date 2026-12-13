"""Send game commands and pay for purchases through the resident's Payment tools."""

from emuvista_agent.http import ServiceHTTPError, request


def command(arguments, context):
    text = arguments['command']
    body = {'command': text}
    words = text.split(maxsplit=1)
    buying = bool(words) and words[0].lower() == 'buy'
    game = context.tool_config['game']
    if buying:
        required = {'payment.balance', 'payment.transfer', 'payment.receipt'}
        if not required.issubset(context.tools.allowed) or not game.get('purchase_token'):
            return {'action_status': 'denied', 'result': '当前居民未启用钱包购物。'}
        balance = context.tools.invoke('payment.balance', {}, source='buy')
        body['budget_minor'] = balance['balanceMinor']
        # Allow time for walking to the register.
        game = {**game, 'timeout': max(game.get('timeout', 15), 60)}
    try:
        result = request(game, '/command', method='POST', body=body, read_error=True)
    except ServiceHTTPError as exc:
        if exc.status == 503 and isinstance(exc.details, dict) and exc.details.get('error'):
            raise RuntimeError(exc.details['error']) from exc
        raise
    if buying and isinstance(result, dict) and result.get('action_status') == 'payment_required':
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
