"""The company website and the separate wallet on the isolated Internet."""

from pathlib import Path
from string import Template

COMPANY_DOMAIN = 'alipay.com'
PAGES = {
    '/': '集团首页', '/alipay/': '个人服务', '/merchant/': '商家平台',
    '/open/': '开放平台', '/partner/': '服务商', '/help/': '服务大厅',
    '/models/': '大模型平台', '/jobs/': '招聘',
}
CONSOLES = {'/merchant/': 'store', '/partner/': 'provider', '/open/': 'developer', '/help/': 'support'}


def _proxy(prefix, backend, role):
    # Pin the role at the gateway. Keep the merchant and provider cookies
    # scoped to their own consoles now that they share a host.
    return f"""    location {prefix} {{
        proxy_pass http://{backend}:8090/;
        proxy_set_header X-H98-Site {role};
        proxy_cookie_path / {prefix};
        proxy_read_timeout 90s;
        client_max_body_size 16k;
    }}"""


def _serve(node, names, locations):
    node.addSoftware('nginx')
    node.setFile('/etc/nginx/sites-enabled/default', '\n'.join([
        'server { listen 80 default_server; server_name _; return 404; }',
        'server {', '    listen 80;', f'    server_name {names};',
        '    absolute_redirect off;', *locations, '}', '',
    ]))
    node.appendStartCommand('nginx', isPostConfigCommand=True)


def install_sites(website, payments, host_port, wallet):
    public = Path(__file__).with_name('public')
    layout = Template((public / 'layout.html').read_text())
    locations = ['    root /srv/company-public;', '    index index.html;',
                 '    location / { try_files $uri $uri/ =404; }']
    if wallet:
        locations.append(_proxy('/visitor/', wallet, 'visitor'))
    for path, title in PAGES.items():
        navigation = ''.join(
            f'<a href="{url}"' + (' aria-current="page"' if path == url else '') + f'>{label}</a>'
            for url, label in PAGES.items())
        content = (public / path.strip('/') / 'index.html').read_text()
        if wallet and path in ('/', '/help/', '/jobs/', '/models/'):
            if path == '/jobs/':
                content = '<section class="hero"><span>蚂蚁集团 / 招聘</span><h1>加入蚂蚁</h1>' \
                          '<p>从候选人列表选择一份简历投递。请用同一浏览器查看面试和录用通知，记录保留 30 天。</p></section>'
            content += '<div id="visitor"></div><script type="module" src="/visitor/assets/visitor.js"></script>'
        if wallet and path in CONSOLES:
            prefix = path + 'console/'
            link = f'<a class="action" href="{prefix}">登录{title}</a>'
            content = content.replace('</section>', link + '</section>', 1)
            locations.append(_proxy(prefix, wallet, CONSOLES[path]))
        if path != '/':
            locations.append(f'    location = {path[:-1]} {{ return 302 {path}; }}')
        website.setFile(f'/srv/company-public{path}index.html',
                        layout.substitute(title=title, navigation=navigation, content=content))
    website.setFile('/srv/company-public/site.css', (public / 'site.css').read_text())
    names = f'www.{COMPANY_DOMAIN} {COMPANY_DOMAIN}'
    if host_port is not None:
        names += ' 127.0.0.1 localhost'
        website.addPort(f'127.0.0.1:{host_port}', 80)
    if wallet:
        locations.append('    location = /services { return 302 /alipay/; }')
    _serve(website, names, locations)

    sites = {'www': website}
    if payments:
        _serve(payments, 'wallet.' + COMPANY_DOMAIN, [
            f'    location = /services {{ return 302 http://www.{COMPANY_DOMAIN}/alipay/; }}',
            _proxy('/', wallet, 'personal'),
        ])
        sites['wallet'] = payments
    return sites
