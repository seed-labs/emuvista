"""Directory adapter for the private employee workspace."""

import json
from urllib.request import Request, urlopen


def provision(person, settings):
    payload = {key: person[key] for key in ('id', 'firstName', 'lastName', 'email', 'department', 'active')}
    req = Request(settings['url'], data=json.dumps(payload).encode(),
                  headers={'Content-Type': 'application/json', 'X-Directory': settings['key']})
    with urlopen(req, timeout=8) as response:
        if not json.load(response)['synced']:
            raise ValueError('employee synchronization failed')
