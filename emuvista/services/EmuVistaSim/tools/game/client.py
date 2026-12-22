"""Shared Sim command and checkout protocol for resident clients."""

from decimal import Decimal
from time import sleep

from emuvista_agent.http import ServiceHTTPError, request


def public_result(result):
    # Keep instance IDs in the Sim API for renderers and legacy clients.
    if isinstance(result, dict):
        result.pop('item_id', None)
        if isinstance(result.get('seated_on'), dict):
            result['seated_on'].pop('id', None)
    return result


def send_command(game, body):
    try:
        return request(game, '/command', method='POST', body=body, read_error=True)
    except ServiceHTTPError as exc:
        if exc.status == 503 and isinstance(exc.details, dict) and exc.details.get('error'):
            raise RuntimeError(exc.details['error']) from exc
        raise


def buy_from_shop(settings, game, text, payment_client, shop_class):
    """Use the resident's own marketplace account and active USD wallet."""
    from .checkout import shop_purchase, signed_in_shop

    providers = settings['tool_config']
    person = settings['persona']
    accounts = person['accounts']
    email = person.get('email') or accounts['email']['email']
    payment = accounts['payment']
    provider = payment_client.provider_for(providers['payment'], payment.get('instance'))
    user = payment_client.authenticate(provider, payment.get('email') or email, payment['password'])
    wallets, headers = payment_client.wallets(provider, user)
    wallet = payment_client.select_wallet(wallets, currency='USD', group=payment['group'])
    result = quote(game, text, {'balanceMinor': int(Decimal(wallet['balance']) * 100)})
    if result.get('action_status') != 'payment_required':
        return result
    stores = providers['shop']
    account = accounts['shop']
    store = stores[account.get('instance') or next(iter(stores))]
    shop = signed_in_shop(shop_class(store, settings['identity']), account.get('email') or email, account['password'])
    return shop_purchase(result, person['name'], shop, (wallet, headers))


def quote(game, text, balance):
    body = {'command': text, 'budget_minor': balance['balanceMinor']}
    result = send_command(game, body)
    if isinstance(result, dict) and result.get('checkout_walk_id'):
        # Wait outside the game process. The server checks the walk again before quoting.
        sleep(result['walk']['remaining_seconds'])
        result = send_command(game, {**body, 'checkout_walk_id': result['checkout_walk_id']})
    return result
