#!/home/node/emuvista/venv/bin/python -Es
"""Run a game command using the resident's own device and marketplace accounts."""

import argparse
import json
import os
import sys
from pathlib import Path


def buy(settings, game, text):
    providers = settings['tool_config']
    if not game.get('shop') or not {'payment', 'shop'}.issubset(providers):
        return {'action_status': 'denied', 'result': '当前居民未启用商城购物。'}

    from skills.game.scripts.client import buy_from_shop
    from skills.payment.scripts import client as payment_client
    from skills.shop.scripts.client import Shop

    return buy_from_shop(settings, game, text, payment_client, Shop)


def main():
    from skills.game.scripts.client import public_result, send_command

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['command'])
    parser.add_argument('--args', required=True, type=json.loads)
    arguments = parser.parse_args().args
    settings = json.loads((Path.home() / 'emuvista/config.json').read_text())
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
        print(json.dumps({'error': str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(public_result(result), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    # Explicit "python3 game.py" bypasses the shebang and the device's Skill paths.
    python = '/home/node/emuvista/venv/bin/python'
    if sys.executable != python and Path(python).is_file():
        os.execv(python, [python, '-Es', *sys.argv])
    raise SystemExit(main())
