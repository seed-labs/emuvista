"""Expose cloud storage operations to LangChain."""

from .skills.cloud.scripts import cloud


def storage_find(arguments, context):
    providers = context.tool_config.get('cloud', {})
    accounts = context.accounts.get('cloud', {})
    return {'services': [{'service_id': name, 'provider': 'nextcloud'}
                         for name in sorted(providers) if name in accounts]}


def _connection(context, service_id):
    account = context.accounts.get('cloud', {}).get(service_id)
    if account is None:
        raise ValueError('Cloud service is not configured for this agent')
    return context.tool_config['cloud'][service_id], account


def file_upload(arguments, context):
    service_id = arguments.get('service_id')
    if service_id is None:
        services = storage_find({}, context)['services']
        if len(services) != 1:
            raise ValueError('Choose a cloud service ID from cloud.storage_find')
        service_id = services[0]['service_id']
    return cloud.file_upload({**arguments, 'service_id': service_id}, *_connection(context, service_id))


def file_download(arguments, context):
    return cloud.file_download(arguments, *_connection(context, arguments['service_id']))


def file_share(arguments, context):
    return cloud.file_share(arguments, *_connection(context, arguments['service_id']))
