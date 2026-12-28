#!/home/node/emuvista/venv/bin/python -Es
"""Run a game command using the resident's own device and marketplace accounts."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time_ns


def buy(settings, game, text):
    providers = settings['tool_config']
    if not game.get('shop') or not {'payment', 'shop'}.issubset(providers):
        return {'action_status': 'denied', 'result': '当前居民未启用商城购物。'}

    from skills.game.scripts.client import buy_from_shop
    from skills.payment.scripts import client as payment_client
    from skills.shop.scripts.client import Shop

    return buy_from_shop(settings, game, text, payment_client, Shop)


def stage_event(settings, result):
    """Pass the private receipt to the resident bridge without printing its ID."""
    if not settings.get('soul') or result.get('action_status') != 'completed' or not result.get('physical_event'):
        return
    folder = Path(settings['soul']['checkpoint']).parent / 'game-events'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile('w', dir=folder, prefix=f'{time_ns()}-', delete=False) as stream:
        json.dump(result['physical_event'], stream)
    path = Path(stream.name)
    path.rename(path.with_suffix('.json'))


def main():
    from skills.game.scripts.client import public_result, resident_command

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
            result = resident_command(settings, game, text)
        stage_event(settings, result)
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
