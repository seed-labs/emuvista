"""LangChain's in-memory file tools use the same drive API as the on-device Skill."""

import base64
from hashlib import sha256

from .skill.scripts.cloud import Drive, remote_path


MAX_TRANSFER_BYTES = 256 * 1024


def storage_find(arguments, context):
    providers = context.tool_config.get('cloud', {})
    accounts = context.accounts.get('cloud', {})
    return {'services': [{'service_id': name, 'provider': 'nextcloud'}
                         for name in sorted(providers) if name in accounts]}


def _connection(arguments, context):
    services = storage_find({}, context)['services']
    name = arguments.get('service_id')
    if name is None and len(services) == 1:
        name = services[0]['service_id']
    if not any(item['service_id'] == name for item in services):
        raise ValueError('Choose a drive from cloud.storage_find.')
    return name, Drive(context.tool_config['cloud'][name], context.accounts['cloud'][name])


def file_upload(arguments, context):
    name, drive = _connection(arguments, context)
    path = remote_path(arguments['path'])
    if ('text' in arguments) == ('content_base64' in arguments):
        raise ValueError('Provide exactly one of text or content_base64.')
    content = (arguments['text'].encode() if 'text' in arguments
               else base64.b64decode(arguments['content_base64'], validate=True))
    if len(content) > MAX_TRANSFER_BYTES:
        raise ValueError('Cloud upload exceeds 256 KiB.')
    status = drive.put(path, content, len(content), overwrite=True)
    return {'service_id': name, 'path': path, 'successful': True, 'http_status': status,
            'bytes_uploaded': len(content), 'sha256': sha256(content).hexdigest()}


def file_download(arguments, context):
    name, drive = _connection(arguments, context)
    path = remote_path(arguments['path'])
    with drive.dav('GET', path) as response:
        content = response.read(MAX_TRANSFER_BYTES + 1)
    if len(content) > MAX_TRANSFER_BYTES:
        raise ValueError('Cloud download exceeds 256 KiB.')
    return {'service_id': name, 'path': path, 'successful': True, 'http_status': response.status,
            'content_base64': base64.b64encode(content).decode(),
            'bytes_downloaded': len(content), 'sha256': sha256(content).hexdigest()}


def file_share(arguments, context):
    name, drive = _connection(arguments, context)
    result = drive.change_share('share', remote_path(arguments['path']), arguments['recipient'], 'read')
    return {'service_id': name, 'successful': True, **result}
