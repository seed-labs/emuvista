"""Shared Sim command and checkout protocol for resident clients."""

from datetime import datetime
from decimal import Decimal
from time import sleep

from requests import Session

from .checkout import shop_purchase, signed_in_shop


def public_result(result):
    """Keep protocol keys and payment references out of model-visible replies."""
    public = {k: result[k] for k in (
        "action_status", "result", "position", "building_name", "room_name", "room_kind",
        "amountMinor", "owner",
    ) if k in result}
    for key, fields in (
        ("walk", ("target", "speed", "remaining_distance", "remaining_seconds")),
        ("seated_on", ("name",)),
        ("sleeping_on", ("name",)),
        ("activity", ("kind", "role", "leader", "participants")),
        ("physical_event", ("type", "satiety_hours")),
    ):
        if isinstance(result.get(key), dict):
            public[key] = {k: result[key][k] for k in fields if k in result[key]}
    if "heard" in result:
        public["heard"] = [{"name": m["name"], "text": m["text"]} for m in result["heard"]]
    return public


def send_command(game, body, path='/command', headers=None):
    with Session() as client:
        client.trust_env = False
        response = client.post(game['url'] + path, json=body, headers=headers, timeout=30)
        if response.status_code == 503:
            raise RuntimeError(response.json().get('error', 'Physical world unavailable.'))
        response.raise_for_status()
        return response.json()


def resident_command(settings, game, text):
    body = {'command': text}
    words = text.split(maxsplit=1)
    if words and words[0].lower() == 'sleep' and settings.get('soul'):
        from emuvista.agentsoul.checkpoint import sleep_check

        with Session() as client:
            client.trust_env = False
            response = client.get(settings['clock'] + '/time', timeout=15)
            response.raise_for_status()
            now = datetime.fromisoformat(response.json()['time'])
        body['sleep_check'] = sleep_check(settings['soul'], now)
    return send_command(game, body)


def buy_from_shop(settings, game, text, payment_client, shop_class):
    """Use the resident's own marketplace account and active USD wallet."""
    providers = settings['tool_config']
    person = settings['persona']
    accounts = person['accounts']
    email = accounts['payment']['email']
    payment = accounts['payment']
    provider = payment_client.provider_for(providers['payment'], payment.get('instance'))
    user = payment_client.authenticate(provider, email, payment['password'])
    wallets, headers = payment_client.wallets(provider, user)
    wallet = payment_client.select_wallet(wallets, currency='USD', group=payment['group'])
    result = quote(game, text, {'balanceMinor': int(Decimal(wallet['balance']) * 100)})
    if result.get('action_status') != 'payment_required':
        return result
    stores = providers['shop']
    account = accounts['shop']
    store = stores[account.get('instance') or next(iter(stores))]
    shop = signed_in_shop(shop_class(store, person['id']), account.get('email') or email, account['password'])
    return shop_purchase(result, person['name'], shop, (payment_client, wallet, headers))


def quote(game, text, balance):
    body = {'command': text, 'budget_minor': balance['balanceMinor']}
    result = send_command(game, body)
    if isinstance(result, dict) and result.get('checkout_walk_id'):
        # Wait outside the game process. The server checks the walk again before quoting.
        sleep(result['walk']['remaining_seconds'])
        result = send_command(game, {**body, 'checkout_walk_id': result['checkout_walk_id']})
    return result
