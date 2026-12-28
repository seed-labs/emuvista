"""Send game commands and pay for purchases through the resident's Payment tools."""

from decimal import Decimal

from requests import HTTPError

from .skills.game.scripts.client import buy_from_shop, public_result, quote, resident_command, send_command


class GameReply(dict):
    """Only the JSON fields go to LangChain. AgentSoul also needs the original receipt."""

    def __init__(self, result):
        super().__init__(public_result(result))
        self.physical_event = result.get("physical_event")


def command(arguments, context):
    text = arguments['command']
    providers = context.tool_config['game']
    game = providers.get('game', providers)
    words = text.split(maxsplit=1)
    if words and words[0].lower() == 'buy':
        result = buy(context, game, text)
    else:
        result = resident_command(context.config, game, text)
    return GameReply(result)


def buy(context, game, text):
    if game.get('shop'):
        required = {'payment.balance', 'shop.order', 'shop.checkout', 'shop.pay', 'shop.orders'}
    else:
        required = {'payment.balance', 'payment.transfer', 'payment.receipt'}
    if not required.issubset(context.tools.allowed) or not (game.get('shop') or game.get('purchase_token')):
        return {'action_status': 'denied', 'result': '当前居民未启用钱包购物。'}
    if game.get('shop'):
        from packages.payment.skills.payment.scripts import client as payment_client
        from packages.shop.skill.scripts.client import Shop

        return buy_from_shop(context.config, game, text, payment_client, Shop)
    balances = context.tools.invoke('payment.balance', {'currency': 'USD'}, source='buy')['wallets']
    if len(balances) != 1:
        return {'action_status': 'denied', 'result': '需要唯一的美元钱包。'}
    result = quote(game, text, {'balanceMinor': int(Decimal(balances[0]['balance']) * 100)})
    if isinstance(result, dict) and result.get('action_status') == 'payment_required':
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
            except HTTPError as exc:
                if exc.response.status_code != 404:
                    raise
        if receipt is None:
            try:
                context.tools.invoke('payment.transfer', transfer, source='buy')
            except (HTTPError, OSError):
                # A lost response may still mean a debit. Check the same UUID.
                pass
            receipt = context.tools.invoke('payment.receipt', {'id': tx}, source='buy')
        if (receipt.get('id') != tx or receipt.get('state') != 'committed'
                or receipt.get('payer') != purchase['payer'] or receipt.get('payee') != purchase['payee']
                or receipt.get('amountMinor') != transfer['amountMinor'] or receipt.get('currency') != 'USD'):
            return pending
        return send_command(game, {'id': tx, 'product': purchase['product']}, '/purchase/confirm',
                            headers={'X-Purchase-Key': game['purchase_token']})
    except (HTTPError, OSError):
        return pending
