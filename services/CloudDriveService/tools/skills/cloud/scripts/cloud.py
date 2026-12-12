#!/opt/emuvista-agent/venv/bin/python -I
"""WebDAV and OCS requests issued from the agent's own execution environment."""

import base64
import binascii
import hashlib
import json
from pathlib import PurePosixPath
import re
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from emuvista_agent.http import ServiceHTTPError, basic
from emuvista_agent.outcome import ToolOutcomeError
from emuvista_agent.observation import Observation, command_arguments, device_settings


MAX_TRANSFER_BYTES = 256 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


def _path(value):
    parts = value.split('/')
    if (not value.startswith('/') or value == '/' or '\x00' in value
            or any(part in {'.', '..'} for part in parts)):
        raise ValueError('Cloud path must be absolute and contain no dot segments')
    return '/' + '/'.join(quote(part, safe='') for part in parts[1:])


def _request(provider, account, path, method='GET', body=None, headers=None):
    headers = {**(headers or {}),
               'Authorization': basic(account['username'], account['password'])}
    request = Request(provider['url'].rstrip('/') + path,
                      data=body, headers=headers, method=method)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            content = response.read(MAX_TRANSFER_BYTES + 1)
            status = response.status
    except HTTPError as error:
        status = error.code
        error.close()
        raise ServiceHTTPError(status) from None
    if len(content) > MAX_TRANSFER_BYTES:
        raise ValueError('Cloud response exceeds 256 KiB')
    return status, content


def _file_path(path, account):
    return ('/remote.php/dav/files/' + quote(account['username'], safe='') + _path(path))


def file_upload(arguments, provider, account):
    path = arguments['path']
    service_id = arguments['service_id']
    if path.endswith('/'):
        raise ValueError('Upload to a file path such as /notes.txt')
    if ('text' in arguments) == ('content_base64' in arguments):
        raise ValueError('Provide exactly one of text or content_base64')
    if 'text' in arguments:
        content = arguments['text'].encode('utf-8')
        media_type = 'text/plain; charset=utf-8'
    else:
        try:
            content = base64.b64decode(arguments['content_base64'], validate=True)
        except (binascii.Error, ValueError):
            raise ValueError('Use text for plain text, or supply valid Base64 in content_base64') from None
        media_type = 'application/octet-stream'
    if len(content) > MAX_TRANSFER_BYTES:
        raise ValueError('Cloud upload exceeds 256 KiB')
    dav_path = _file_path(path, account)
    try:
        status, _ = _request(provider, account, dav_path, method='PUT', body=content,
                             headers={'Content-Type': media_type})
    except ServiceHTTPError as error:
        parent = str(PurePosixPath(path).parent)
        if parent != '/' and error.status in (404, 409):
            raise ToolOutcomeError('rejected', f'Cannot upload to {path}. Check that {parent} exists, '
                                   'or choose a path in the root folder.', retryable=False,
                                   path=path, parent=parent, http_status=error.status) from None
        raise
    return {'service_id': service_id, 'path': path,
            'successful': True, 'http_status': status, 'bytes_uploaded': len(content),
            'sha256': hashlib.sha256(content).hexdigest()}


def file_download(arguments, provider, account):
    status, content = _request(provider, account, _file_path(arguments['path'], account))
    return {'service_id': arguments['service_id'], 'path': arguments['path'],
            'successful': True, 'http_status': status,
            'content_base64': base64.b64encode(content).decode(),
            'bytes_downloaded': len(content), 'sha256': hashlib.sha256(content).hexdigest()}


def file_share(arguments, provider, account):
    _path(arguments['path'])
    if arguments.get('permission', 'read') != 'read':
        raise ValueError('Only read permission is supported')
    if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,128}', arguments['recipient']):
        raise ValueError('Invalid cloud recipient username')
    body = urlencode({'path': arguments['path'], 'shareType': 0,
                      'shareWith': arguments['recipient'], 'permissions': 1}).encode()
    status, content = _request(
        provider, account, '/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json',
        method='POST', body=body,
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json',
                 'Content-Type': 'application/x-www-form-urlencoded'})
    ocs = json.loads(content)['ocs']
    if ocs['meta']['statuscode'] not in (100, 200):
        raise RuntimeError('Cloud share request was rejected')
    return {'service_id': arguments['service_id'], 'path': arguments['path'],
            'recipient': arguments['recipient'], 'successful': True,
            'http_status': status, 'share_id': str(ocs['data']['id']),
            'permission': 'read'}


COMMANDS = {
    'file_upload': file_upload,
    'file_download': file_download,
    'file_share': file_share,
}


def main():
    operation, arguments = command_arguments('Use your cloud drive.', ('storage_find', *COMMANDS))
    settings = device_settings()
    observation = Observation(settings, 'cloud.' + operation, arguments)
    try:
        providers = settings['tool_config']['cloud']
        if operation == 'storage_find':
            result = {'services': [{'service_id': name, 'provider': 'nextcloud'} for name in providers]}
        else:
            service_id = arguments.get('service_id') or next(iter(providers))
            account = {key: arguments[key] for key in ('username', 'password')}
            result = COMMANDS[operation]({**arguments, 'service_id': service_id}, providers[service_id], account)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
