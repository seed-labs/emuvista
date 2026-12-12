#!/opt/emuvista-agent/venv/bin/python
"""Run the device's certificate and TLS utilities."""

import argparse
import json
import sys

from emuvista_agent.observation import Observation, device_settings
from emuvista_tools_pki.catalog import Catalog
from emuvista_tools_pki.execution import LocalBackend
from emuvista_tools_pki.registration import register_pki_tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', help='PKI operation, or list to show all operations')
    parser.add_argument('--schema', action='store_true', help='Show the input schema for this operation')
    parser.add_argument('--args', default='{}', help='JSON arguments. Use - to read from standard input.')
    cli = parser.parse_args()
    settings = device_settings()
    catalog = Catalog()
    register_pki_tools(catalog, LocalBackend(settings['identity']))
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
    observation = Observation(settings, definition.name, arguments)
    try:
        result = catalog.call(definition.name, arguments)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result.model_dump(mode='json'))


if __name__ == '__main__':
    raise SystemExit(main())
