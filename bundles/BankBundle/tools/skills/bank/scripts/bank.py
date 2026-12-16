#!/opt/emuvista-agent/venv/bin/python -I
"""Query and manage your accounts at a simulated bank."""

from emuvista_agent.http import request
from emuvista_agent.mail import mailbox
from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_tools_bank.client import login


ROUTES = {
    'accounts': 'savings',
    'cards': 'cards',
    'card_payments': 'card-payments',
    'products': 'customer-accounts/products',
    'open_account': 'customer-accounts',
    'issue_card': 'cards',
}


def account_session(settings, bank, account, email):
    provider = settings['tool_config']['bank'][bank]
    config = {**provider, 'email': account['email'], 'password': account['password']}
    mail = mailbox(settings['tool_config']['email'], email)
    opener, headers = login(config, mail, settings['identity'])
    return config, opener, headers


def main():
    operation, arguments = command_arguments('Use your bank account.', ROUTES)
    settings = device_settings()
    observation = Observation(settings, 'bank.' + operation, arguments)
    try:
        config, opener, headers = account_session(settings, arguments['bank'], arguments, arguments['mailbox'])
        path = '/api/v1/' + ROUTES[operation]
        if operation in ('open_account', 'issue_card'):
            field = 'productId' if operation == 'open_account' else 'accountId'
            result = request(config, path, method='POST', opener=opener, headers=headers,
                             body={field: arguments[field], 'id': arguments['id']})
        else:
            result = request(config, path, opener=opener, headers=headers)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
