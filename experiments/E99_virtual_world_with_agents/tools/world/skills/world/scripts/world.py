#!/opt/emuvista-agent/venv/bin/python -I
"""Discover installed services and check their availability."""

import ssl
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler

from emuvista_agent.http import client
from emuvista_agent.observation import Observation, command_arguments, device_settings


def probe(name, config):
    try:
        transport = client(config)
        if config.get('certificate'):
            transport.add_handler(HTTPSHandler(
                context=ssl.create_default_context(cadata=config['certificate'])))
        with transport.open(config['url'], timeout=8) as response:
            return {'service': name, 'reachable': True, 'ready': response.status < 500, 'status': response.status}
    except HTTPError as error:
        return {'service': name, 'reachable': True, 'ready': error.code < 500, 'status': error.code}
    except (OSError, URLError):
        return {'service': name, 'reachable': False, 'error': 'Service is unreachable'}


def main():
    operation, arguments = command_arguments('Observe the world.', ('catalog', 'probe'))
    settings = device_settings()
    observation = Observation(settings, 'world.' + operation, arguments)
    try:
        services = {name: info for providers in settings['tool_config'].values() for name, info in providers.items()}
        if operation == 'probe':
            name = arguments['service']
            result = probe(name, services[name])
        else:
            result = {'services': {name: {'name': info.get('name', name)} for name, info in services.items()}}
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
