"""The partner bank only needs BankBundle's Fineract core, database and account seed."""

import hashlib
import json
from pathlib import Path
import secrets
import shutil

from bundles.BankBundle.BankBundle import DEFAULT_IMAGES


def install_bank(output, project, generation):
    services = project['services']
    project['networks']['partner_core'] = {
        'internal': True,
        'ipam': {'config': [{'subnet': '172.30.26.0/29'}]},
    }
    api = services['company-commerce-api']
    api['networks']['partner_core'] = {'ipv4_address': '172.30.26.2'}
    records = Path(next(v.split(':')[0] for v in api['volumes'] if v.endswith(':/records')))
    base = output / records.parent / 'partner-bank'
    base.mkdir(parents=True, exist_ok=True)
    password = base / 'db-password'
    if not password.is_file():
        password.touch(mode=0o600)
        password.write_text(secrets.token_hex(24))
    key = password.read_text()
    folder = output / 'company-bank'
    folder.mkdir(exist_ok=True)
    shutil.copyfile(
        Path(__file__).resolve().parents[2] / 'bundles/BankBundle/initialize.py', folder / 'initialize.py'
    )
    (folder / 'init.sql').write_text('CREATE DATABASE fineract_default;\n')
    customers = []
    for user, first, last in [('lin', 'Yi', 'Lin'), ('yu', 'Qing', 'Yu')]:
        customers.append(
            dict(
                id=user,
                firstName=first,
                lastName=last,
                accounts=[
                    dict(id=user + '-' + product, product=product, balance=balance, name=label)
                    for product, balance, label in [
                        ('CARD', 2500, 'Yuncheng debit'),
                        ('BANK', 800, 'Merchant bank'),
                        ('INTL', 300, 'International card'),
                    ]
                ],
            )
        )
    card_product = dict(id='CARD', name='Yuncheng debit', currency='CNY')
    products = [
        card_product,
        dict(id='BANK', name='Merchant savings', currency='CNY'),
        dict(id='INTL', name='Overseas debit', currency='USD'),
    ]
    cfg = dict(
        coreOnly=True,
        coreURL='http://172.30.26.3:8080/fineract-provider/api/v1',
        coreUsername='mifos',
        corePassword='password',
        initial=dict(savingsProducts=products, customers=customers),
    )
    # A saved Fineract product still has its original name. Match only that
    # seed fingerprint; all other changes remain subject to the normal check.
    checkpoint = base / 'index/initialization.json'
    if checkpoint.is_file():
        old_seed = dict(customers=customers, savingsProducts=[{**card_product, 'name': 'Demo debit'}, *products[1:]])
        old_digest = hashlib.sha256(json.dumps(old_seed, sort_keys=True).encode()).hexdigest()
        if json.loads(checkpoint.read_text()).get('fingerprint') == old_digest:
            cfg['initial'] = old_seed
    (folder / 'config.json').write_text(json.dumps(cfg))
    (folder / 'config.json').chmod(0o600)
    # Fineract and PostgreSQL retain their own network namespaces on API restarts.
    common = dict(labels={'org.emuvista.h98.generation': generation})
    state = base / 'index'
    state.mkdir(exist_ok=True)
    mount = f'{state}:/bank-state:ro'
    if mount not in api['volumes']:
        api['volumes'].append(mount)
    settings = output / 'company-commerce/settings.json'
    connection = {k: cfg[k] for k in ('coreURL', 'coreUsername', 'corePassword')}
    settings.write_text(
        json.dumps(dict(json.loads(settings.read_text()), bank=connection), ensure_ascii=False)
    )

    def health(command):
        return dict(test=['CMD-SHELL', command], interval='6s', timeout='5s', retries=120)

    services['company-bank-db'] = dict(
        common,
        image=DEFAULT_IMAGES['database'],
        networks={'partner_core': {'ipv4_address': '172.30.26.4'}},
        restart='unless-stopped',
        environment=dict(POSTGRES_USER='fineract', POSTGRES_PASSWORD=key, POSTGRES_DB='fineract_tenants'),
        volumes=[
            f'{base}/postgres:/var/lib/postgresql/data',
            './company-bank/init.sql:/docker-entrypoint-initdb.d/01-bank.sql:ro',
        ],
        healthcheck=health('pg_isready -h 127.0.0.1 -U fineract -d fineract_tenants'),
    )
    services['company-bank-core'] = dict(
        common,
        image=DEFAULT_IMAGES['core'],
        restart='unless-stopped',
        networks={'partner_core': {'ipv4_address': '172.30.26.3'}},
        depends_on={'company-bank-db': {'condition': 'service_healthy'}},
        environment=dict(
            FINERACT_HIKARI_DRIVER_SOURCE_CLASS_NAME='org.postgresql.Driver',
            FINERACT_HIKARI_JDBC_URL='jdbc:postgresql://172.30.26.4:5432/fineract_tenants',
            FINERACT_HIKARI_USERNAME='fineract',
            FINERACT_HIKARI_PASSWORD=key,
            FINERACT_DEFAULT_TENANTDB_HOSTNAME='172.30.26.4',
            FINERACT_DEFAULT_TENANTDB_PORT='5432',
            FINERACT_DEFAULT_TENANTDB_UID='fineract',
            FINERACT_DEFAULT_TENANTDB_PWD=key,
            FINERACT_SERVER_SSL_ENABLED='false',
            FINERACT_SERVER_PORT='8080',
            JAVA_TOOL_OPTIONS='-Xmx1200m -Duser.timezone=UTC',
        ),
        healthcheck=health('wget -q --spider http://127.0.0.1:8080/fineract-provider/actuator/health'),
    )
    services['company-bank-initialize'] = dict(
        common,
        image=DEFAULT_IMAGES['runtime'],
        networks=['partner_core'],
        depends_on={'company-bank-core': {'condition': 'service_healthy'}},
        volumes=['./company-bank:/bank:ro', f'{state}:/bank-state'],
        command=['python3', '-B', '/bank/initialize.py'],
    )
