#!/opt/emuvista-agent/venv/bin/python -I
"""Run a game command using the resident's own device and marketplace accounts."""

from functools import partial
from pathlib import Path
import sys

from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_tools_game.client import public_result, quote, send_command


def buy(settings, game, text):
    providers = settings['tool_config']
    if not game.get('shop') or not {'payment', 'shop'}.issubset(providers):
        return {'action_status': 'denied', 'result': '当前居民未启用商城购物。'}

    # DSH installs service scripts under sibling skill directories.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from payment.scripts.payment import balance
    from shop.scripts import shop
    from emuvista_tools_payment.client import login, wallet
    from emuvista_tools_game.checkout import shop_purchase

    person = settings['persona']
    accounts = person['accounts']
    email = accounts['email']['email']
    payment = accounts['payment']
    payments = providers['payment']
    provider = payments[payment.get('instance') or next(iter(payments))]
    session = login(wallet(provider, {**payment, 'email': email}))
    result = quote(game, text, balance({}, *session))
    if result.get('action_status') != 'payment_required':
        return result
    stores = providers['shop']
    account = accounts['shop']
    store = stores[account.get('instance') or next(iter(stores))]
    request = partial(shop.shop_request, store, {**account, 'email': email})
    return shop_purchase(result, person['name'], lambda args: shop.order(args, request),
                         lambda args: shop.pay(args, request, lambda: session))


def main():
    _, arguments = command_arguments('Act in the shared physical world.', ('command',))
    settings = device_settings()
    observation = Observation(settings, 'game.command', arguments)
    try:
        text = arguments['command'].strip()
        if not 0 < len(text) <= 256:
            raise ValueError('Expected a command of 1 to 256 characters')
        game = settings['tool_config']['game']['game']
        if text.split(maxsplit=1)[0].lower() == 'buy':
            result = buy(settings, game, text)
        else:
            result = send_command(game, {'command': text})
    except Exception as error:
        return observation.failure(error)
    return observation.success(public_result(result))


if __name__ == '__main__':
    raise SystemExit(main())
