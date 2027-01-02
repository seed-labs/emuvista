"""H98 business services. PaymentBundle remains the system of record for money."""

import json
from pathlib import Path
import shutil
import secrets

from seedemu.containerBundle import ContainerBundle
from seedemu.containerBundle.ContainerBundle import PreparedContainer

from emuvista.bundles import company
from emuvista.bundles.IdentityBundle.gateway import apache_configuration


class CommerceBundle(ContainerBundle):
    def __init__(self, emulator, identity, payment, helpdesk, erp, chat, resolver, hostname,
                 settings, state=None):
        super().__init__(emulator=emulator)
        self._name = 'company-commerce'
        self._containers = {role: PreparedContainer(name=f'{self._name}-{role}', emulator=emulator)
                            for role in ('api', 'gateway', 'initialize')}
        self._identity, self._payment = identity, payment
        self._erp, self._helpdesk, self._chat = erp, helpdesk, chat
        self._resolver, self._hostname = resolver, hostname
        self._settings, self._state = settings, state

    def getURL(self):
        return 'http://' + self._hostname

    def configure(self):
        super().configure()
        self._addresses = company.assign_networks(self, ('api', 'gateway', 'initialize'), ())
        self._client = self._identity.registerClient(self._name, [self.getURL() + '/sso/callback'])
        self._directory_key = secrets.token_urlsafe(32)
        self._identity.registerEmployeeConsumer(
            self._name, Path(__file__).with_name('employee_sync.py'),
            {'url': 'http://' + self._addresses['api'] + ':8091/directory', 'key': self._directory_key})

    def install(self):
        root = Path(self._name)
        root.mkdir()
        for filename in ('server.py', 'operations.py', 'integrations.py', 'schema.sql', 'handover.py',
                         'visitors.py', 'checkout.py', 'lifestyle.py', 'bank.py', 'assistant_service.py', 'partners.py', 'intake.py', 'history_orders.py', 'intranet.py', 'workflows.py', 'intranet.sql'):
            shutil.copyfile(Path(__file__).with_name(filename), root / filename)
        state = company.state_directory(self._name, self._state, ('records', 'initialized'))
        cfg = self._settings
        wallets = {w['key']: {**w, 'id': self._payment.getInitialAccountId(cfg['code'], w['email'])}
                   for w in cfg['wallets']}
        # Host-only acceptance credentials, outside the web roots and container mounts.
        accounts = {key: {'name': w['name'], 'type': w['type'], 'password': w['password']}
                    for key, w in wallets.items() if w['type'] != 'internal'}
        login_file = Path('demo-wallet.json')
        login_file.touch(mode=0o600, exist_ok=False)
        login_file.write_text(json.dumps(accounts, indent=2, ensure_ascii=False) + '\n')
        chat = self._chat.getNotificationConnection()
        config = {
            'ledger': self._payment.getURL(), 'code': cfg['code'], 'wallets': wallets,
            'staff': cfg['staff'], 'secret': self._client['client_secret'],
            'employees': cfg['employees'], 'services': cfg['services'], 'directory_key': self._directory_key,
            'starter_tasks': cfg.get('starter_tasks', []), 'recruiters': cfg.get('recruiters', []),
            'helpdesk': self._helpdesk.getServiceConnection(),
            'erp': {'url': self._erp.getURL(), 'password': self._erp.getAdminPassword()},
            'chat': {k: chat[k] for k in ('url', 'email', 'api_key')},
            'audit': cfg['audit'], 'office_url': self.getURL() + '/office',
        }
        (root / 'settings.json').write_text(json.dumps(config, ensure_ascii=False))
        (root / 'settings.json').chmod(0o600)
        (root / 'gateway.conf').write_text(apache_configuration(
            self._client, 'http://' + self._addresses['api'] + ':8091', self.getURL(), 'commerce_sso'))
        (root / 'gateway.conf').chmod(0o600)
        api = self.getContainer('api')
        company.prepare_container(api, {
            'image': 'handsonsecurity/seedemu-base:2.0',
            'command': ['python3', '-Bu', '/commerce/server.py'], 'dns': [self._resolver],
            'volumes': [f'./{root}:/commerce:ro', f'{state / "records"}:/records',
                        f'{chat["certificates"]}:/chat-certificates:ro'],
            'restart': 'unless-stopped',
            'depends_on': {self._payment.getContainer('gateway').getHostname(): {'condition': 'service_healthy'}},
            'healthcheck': {'test': ['CMD', 'curl', '-fsS', 'http://127.0.0.1:8090/ready'],
                            'interval': '5s', 'timeout': '4s', 'retries': 60},
        }, script='''#!/bin/sh
set -eu
chown nobody /records
install -o nobody -m 400 /commerce/settings.json /run/commerce.json
if [ -f /commerce/workforce.json ]; then
    install -o nobody -m 400 /commerce/employee-keys.json /run/employee-keys.json
fi
exec runuser -u nobody -- "$@"
''', dockerfile_lines=['RUN apt-get update && apt-get install -y --no-install-recommends python3'])
        company.prepare_container(self.getContainer('gateway'), {
            'image': 'handsonsecurity/emuvista-auth-gateway:1.0',
            'command': ['apachectl', '-D', 'FOREGROUND'], 'dns': [self._resolver],
            'restart': 'unless-stopped',
            'volumes': [f'./{root}/gateway.conf:/etc/apache2/sites-available/000-default.conf:ro'],
            'depends_on': {api.getHostname(): {'condition': 'service_healthy'},
                           self._identity.getContainer('initialize').getHostname():
                               {'condition': 'service_completed_successfully'}},
        })
        # Only the one-shot job receives the collaboration apps' provisioning settings.
        workspace = Path(self._name + '-workspace')
        workspace.mkdir()
        for filename in ('workspace.py', 'integrations.py'):
            shutil.copyfile(Path(__file__).with_name(filename), workspace / filename)
        settings = {**cfg['workspace'], 'catalog': 'http://' + self._addresses['api'] + ':8090'}
        for label, name in settings.pop('consumers').items():
            settings[label] = self._identity.getEmployeeConsumerConnection(name)
        (workspace / 'settings.json').write_text(json.dumps(settings))
        (workspace / 'settings.json').chmod(0o600)
        company.prepare_container(self.getContainer('initialize'), {
            'image': 'handsonsecurity/seedemu-base:2.0',
            'labels': {'org.emuvista.component': 'initialize'},
            'command': ['python3', '-Bu', '/workspace/workspace.py'], 'dns': [self._resolver],
            'volumes': [f'./{workspace}:/workspace:ro', f'{state / "initialized"}:/initialized'],
            'restart': 'on-failure:2',
            'depends_on': {api.getHostname(): {'condition': 'service_healthy'},
                           **settings['dependencies']},
        }, dockerfile_lines=['RUN apt-get update && apt-get install -y --no-install-recommends python3'])
        return super().install()
