#!/opt/emuvista-agent/venv/bin/python -I
"""Run a game command using the resident's own device and marketplace accounts."""

from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_tools_game.client import buy_from_shop, public_result, send_command


def buy(settings, game, text):
    providers = settings['tool_config']
    if not game.get('shop') or not {'payment', 'shop'}.issubset(providers):
        return {'action_status': 'denied', 'result': '当前居民未启用商城购物。'}

    from emuvista_tools_payment import client as payment_client
    from emuvista_tools_shop.client import Shop

    return buy_from_shop(settings, game, text, payment_client, Shop)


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
