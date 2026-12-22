"""Wire H98 employee logins to the existing Apache and Keycloak services."""

from html import escape
import json
from pathlib import Path
from urllib.parse import quote, urlsplit

from emuvista.bundles.IdentityBundle.gateway import apache_configuration
from examples.H98_virtual_company.portal import PORTAL_IP


def providers(folder, issuer, client_id, client):
    """Pin both issuers and client registrations. Sign-out is local to this RP."""
    folder.mkdir(exist_ok=True)
    for realm, secret in (('company', client['secret']), (client_id, client['local_secret'])):
        url = issuer + '/realms/' + realm
        base = url + '/protocol/openid-connect/'
        name = quote(url.split('://', 1)[1], safe='')
        metadata = dict(issuer=url, authorization_endpoint=base + 'auth', token_endpoint=base + 'token',
                        jwks_uri=base + 'certs', userinfo_endpoint=base + 'userinfo',
                        response_types_supported=['code'], subject_types_supported=['public'],
                        id_token_signing_alg_values_supported=['RS256'],
                        token_endpoint_auth_methods_supported=['client_secret_basic'])
        (folder / (name + '.provider')).write_text(json.dumps(metadata))
        registration = folder / (name + '.client')
        registration.touch(mode=0o600)
        registration.write_text(json.dumps(dict(client_id=client_id, client_secret=secret)))


def site(root, issuer, name, client, upstream):
    url = client['redirects'][0].removesuffix('/sso/callback')
    providers(root / name, issuer, name, client)
    identity = dict(client_id=name, client_secret=client['secret'], discovery_url=issuer)
    # Each application keeps its own cookie, including the two vhosts on the
    # operations gateway. Only native backends with credentialed APIs bypass SSO.
    native = name in ('company-projects', 'company-helpdesk')
    return apache_configuration(identity, upstream, url, name + '_sso',
                                client['secret'] if name == 'company-projects' else '',
                                staff=True, native_api=native)


def native_logins(output, services):
    """Prefer the app's own Company action once per tab, leaving direct login available."""
    for service, template, anchor in [
        ('company-erp-backend', '/home/frappe/frappe-bench/apps/frappe/frappe/www/login.html',
         'templates/includes/login/login.js'),
        ('company-chat-web', '/home/zulip/deployments/current/templates/zerver/login.html',
         'for backend in external_authentication_methods'),
    ]:
        root = output / services[service]['build']
        (root / 'company-login.html').write_text(Path(__file__).with_name('company-login.html').read_text())
        with (root / 'Dockerfile').open('a') as docker:
            docker.write(f"""
COPY company-login.html /tmp/company-login.html
RUN grep -Fq '{anchor}' {template} && sed -i '\\|{anchor}|r /tmp/company-login.html' {template}
""")
    services['company-chat-web']['environment']['SETTING_SESSION_COOKIE_AGE'] = '28800'


def install_staff_access(output, services):
    config = output / 'company-identity/config/identity.json'
    data = json.loads(config.read_text())
    clients = data['clients']
    issuer = services['company-identity-server']['environment']['KC_HOSTNAME']
    theme = output / 'staff-theme/login'
    theme.mkdir(parents=True, exist_ok=True)
    (theme / 'theme.properties').write_text('parent=keycloak.v2\n')
    footer = ['<#macro content>', '<p>企业仿真环境 · 仅限演示账号</p>',
              '<#if auth?has_content && auth.showUsername() && !auth.showResetCredentials()>',
              '<p><a href="${url.loginRestartFlowUrl}">使用其他账号登录</a></p>', '</#if>']
    for name, label in data['staff_apps'].items():
        url = clients[name]['redirects'][0].removesuffix('/sso/callback')
        footer.extend([f'<#if client?? && client.clientId == "{name}">',
                       '<#if realm.name == "company">',
                       f'<a href="{url}/staff/local">改用{escape(label)}系统账号登录</a>',
                       '<#else>', f'<a href="{url}/staff/login">返回统一身份登录</a>', '</#if>', '</#if>'])
    for name, url in [('company-erp', 'http://erp.alipay.com/login?direct=1'),
                      ('company-chat', 'https://chat.alipay.com/login/?direct=1'),
                      ('cloud-cloud-alipay-com', 'http://cloud.alipay.com/login?direct=1')]:
        footer.extend([f'<#if client?? && client.clientId == "{name}">',
                       f'<a href="{url}">改用系统账号登录</a>', '</#if>'])
    footer.append('</#macro>')
    (theme / 'footer.ftl').write_text('\n'.join(footer))
    services['company-identity-server']['volumes'].append('./staff-theme:/opt/keycloak/themes/staff:ro')

    def ip(service):
        networks = services[service]['networks']
        return next(v['ipv4_address'] for v in networks.values() if v and 'ipv4_address' in v)

    for bundle, upstream in (
        ('company-commerce', 'http://' + ip('company-commerce-api') + ':8091'),
        ('company-helpdesk', 'http://' + ip('company-helpdesk-web')),
        ('company-projects', 'http://' + ip('company-projects-web') + ':8080'),
    ):
        gateway = services[bundle + '-gateway']
        root = output / (bundle + '-login')
        root.mkdir(exist_ok=True)
        sites = {bundle: upstream}
        if bundle == 'company-commerce':
            sites['company-portal'] = 'http://' + PORTAL_IP + ':8081'
        settings = []
        hostnames = []
        for name, backend in sites.items():
            client = clients[name]
            settings.append(site(root, issuer, name, client, backend))
            host = urlsplit(client['redirects'][0]).hostname
            hostnames.append(f'["{host}"] = {{name="{name}", label="{data["staff_apps"][name]}"}}')
        handler = Path(__file__).with_name('staff.lua').read_text()
        handler = handler.replace('@HOSTS@', ',\n'.join(hostnames)).replace('@ISSUER@', issuer)
        (root / 'staff.lua').write_text(handler)
        (root / 'gateway.conf').write_text('\n'.join(settings))
        (root / 'gateway.conf').chmod(0o600)
        gateway['volumes'] = [v for v in gateway['volumes'] if 'sites-available/000-default.conf' not in v]
        gateway['volumes'].append(f'./{root.name}:/staff-config:ro')
        gateway['command'] = ['sh', '-ec', '''
a2enmod lua substitute >/dev/null
mkdir -p /run/staff
cp -R /staff-config/. /run/staff/
chown -R www-data:www-data /run/staff
cp /staff-config/gateway.conf /etc/apache2/sites-available/000-default.conf
exec apachectl -D FOREGROUND
''']
