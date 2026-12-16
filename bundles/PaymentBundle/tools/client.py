"""Payment customer API client, also used by world-level authorization workflows."""

from emuvista_agent.http import request


def configuration(context):
    account = context.accounts['payment']
    providers = context.tool_config['payment']
    instance = account.get('instance') or next(iter(providers))
    email = account.get('email', context.accounts['email']['email'])
    return wallet({**providers[instance], **account}, {**account, 'email': email})


def wallet(provider, account):
    """Resolve wallet API endpoints and the account ID for the supplied login."""
    email = account['email']
    wallets = provider['wallets'][account['group']]
    config = {**provider, 'email': email, 'password': account['password'], 'group': account['group'],
              'account': wallets[email], 'recipients': wallets}
    origin = config['url'].rstrip('/')
    config.setdefault('authURL', origin + ':2026')
    config.setdefault('accountingURL', origin + ':2025/' + config.get('group', 'SEED'))
    return config


def connection(context):
    return login(configuration(context))


def login(config):
    token = request({**config, 'url': config['authURL']}, '/token', method='POST', form=True,
                    body={'grant_type': 'password', 'client_id': 'komunitin-app', 'username': config['email'],
                          'password': config['password'], 'scope': 'email accounting:read accounting:write'})['access_token']
    return config, {'Authorization': 'Bearer ' + token}


def bank_request(context, path, body=None):
    return banking(*connection(context), path, body)


def banking(config, headers, path, body=None):
    return request({**config, 'url': config['accountingURL']}, '/bank' + path,
                   method='GET' if body is None else 'POST', body=body, headers=headers)


def recipient(context, email):
    return recipient_id(configuration(context), email)


def recipient_id(config, email):
    account = config['recipients'].get(email)
    if not account:
        raise ValueError('Recipient is not in the world directory')
    if account == config['account']:
        raise ValueError('Choose a different destination account')
    return account
