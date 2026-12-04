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
from emuvista_agent.runtime import ToolOutcomeError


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


def _request(context, service_id, path, method='GET', body=None, headers=None):
    account = context.accounts.get('cloud', {}).get(service_id)
    if account is None:
        raise ValueError('Cloud service is not configured for this agent')
    provider = context.tool_config['cloud'][service_id]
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


def _file_path(arguments, context):
    account = context.accounts['cloud'][arguments['service_id']]
    return ('/remote.php/dav/files/' + quote(account['username'], safe='')
            + _path(arguments['path']))


def storage_find(arguments, context):
    providers = context.tool_config.get('cloud', {})
    accounts = context.accounts.get('cloud', {})
    return {'services': [{'service_id': name, 'provider': 'nextcloud'}
                         for name in sorted(providers) if name in accounts]}


def file_upload(arguments, context):
    path = arguments['path']
    service_id = arguments.get('service_id')
    if service_id is None:
        services = storage_find({}, context)['services']
        if len(services) != 1:
            raise ValueError('Choose a cloud service ID from cloud.storage_find')
        service_id = services[0]['service_id']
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
    dav_path = _file_path({'service_id': service_id, 'path': path}, context)
    try:
        status, _ = _request(context, service_id, dav_path, method='PUT', body=content,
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


def file_download(arguments, context):
    status, content = _request(context, arguments['service_id'], _file_path(arguments, context))
    return {'service_id': arguments['service_id'], 'path': arguments['path'],
            'successful': True, 'http_status': status,
            'content_base64': base64.b64encode(content).decode(),
            'bytes_downloaded': len(content), 'sha256': hashlib.sha256(content).hexdigest()}


def file_share(arguments, context):
    _path(arguments['path'])
    if arguments.get('permission', 'read') != 'read':
        raise ValueError('Only read permission is supported')
    if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,128}', arguments['recipient']):
        raise ValueError('Invalid cloud recipient username')
    body = urlencode({'path': arguments['path'], 'shareType': 0,
                      'shareWith': arguments['recipient'], 'permissions': 1}).encode()
    status, content = _request(
        context, arguments['service_id'], '/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json',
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
