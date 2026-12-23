#!/home/node/emuvista/venv/bin/python -Es
"""Use the social network account that this device is signed in to."""

import argparse
import json
from pathlib import Path
import sys

from client import COMMANDS, SocialError, session_for


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=COMMANDS)
    parser.add_argument('--args', default='{}', help='JSON object or - for standard input.')
    cli = parser.parse_args()
    try:
        arguments = json.load(sys.stdin) if cli.args == '-' else json.loads(cli.args)
    except ValueError:
        parser.error('Provide a valid JSON object')
    if not isinstance(arguments, dict):
        parser.error('Expected a JSON object')
    settings = json.loads((Path.home() / 'emuvista/config.json').read_text())
    try:
        session = session_for(settings['tool_config'].get('social', {}),
                              settings['persona'].get('accounts', {}).get('social'), arguments.get('instance'))
        result = COMMANDS[cli.command](session, arguments)
    except SocialError as error:
        print(json.dumps(error.result, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
