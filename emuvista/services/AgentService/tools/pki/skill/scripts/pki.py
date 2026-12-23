#!/home/node/emuvista/venv/bin/python -I
"""Run the device's certificate and TLS utilities."""

import argparse
import json
from pathlib import Path
import sys

from skills.pki.scripts.catalog import Catalog
from skills.pki.scripts.execution import LocalBackend
from skills.pki.scripts.registration import register_pki_tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', help='PKI operation, or list to show all operations')
    parser.add_argument('--schema', action='store_true', help='Show the input schema for this operation')
    parser.add_argument('--args', default='{}', help='JSON arguments. Use - to read from standard input.')
    cli = parser.parse_args()
    settings = json.loads((Path.home() / 'emuvista/config.json').read_text())
    catalog = Catalog()
    register_pki_tools(catalog, LocalBackend(settings['persona']['id']))
    definitions = {tool.name.removeprefix('pki.'): tool for tool in catalog.list_tools()}
    if cli.command == 'list':
        print(json.dumps({name: tool.description for name, tool in definitions.items()}, indent=2))
        return 0
    definition = definitions.get(cli.command)
    if not definition:
        parser.error('Unknown operation. Run list for the available commands.')
    if cli.schema:
        print(json.dumps(definition.input_schema, indent=2))
        return 0
    arguments = json.load(sys.stdin) if cli.args == '-' else json.loads(cli.args)
    if 'source' in definition.input_schema.get('properties', {}):
        arguments['source'] = 'local'
    try:
        result = catalog.call(definition.name, arguments)
    except Exception as error:
        print(json.dumps({'error': str(error)}))
        return 1
    print(result.model_dump_json())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
