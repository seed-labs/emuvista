"""The company website and the separate wallet on the isolated Internet."""

from ipaddress import IPv4Address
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


# Count requests from the actual peer, including the host gateway when used.
# The two sites run on separate nodes and each has its own rate limit.
WEB_PROTECTION = """limit_req_zone $binary_remote_addr zone=company_clients:1m rate=60r/s;
limit_req zone=company_clients burst=120 nodelay;
limit_req_status 429;
client_max_body_size 16k;
server_tokens off;
add_header X-Content-Type-Options nosniff always;
add_header X-Frame-Options DENY always;
add_header Referrer-Policy same-origin always;
proxy_hide_header X-Content-Type-Options;
proxy_hide_header X-Frame-Options;

# Classify local decisions only. Keep application errors separate.
map "$server_name:$status:$upstream_status" $company_rule {
    default pass;
    ~^_: host;
    ~:405:$ method;
    ~:413:$ body_size;
    ~:429:$ rate;
}
log_format company_web escape=json
    '{"method":"$request_method","status":$status,"client":"$remote_addr","rule":"$company_rule"}';
"""


def _serve(node, names, locations, security_sensor):
    node.addSoftware('nginx')
    policy, access, methods = [], [], []
    if security_sensor is not None:
        policy = [WEB_PROTECTION]
        methods = ['    if ($request_method !~ ^(GET|HEAD|POST)$) { return 405; }']
        # Override the distribution's combined access log in both vhosts.
        access = [f'    access_log syslog:server={IPv4Address(security_sensor)}:1516,tag=company_web company_web;',
                  '    error_log /var/log/nginx/error.log crit;']
    node.setFile('/etc/nginx/sites-enabled/default', '\n'.join([
        *policy,
        'server {', '    listen 80 default_server;', '    server_name _;',
        *access, '    return 404;', '}',
        'server {', '    listen 80;', f'    server_name {names};', *access, *methods,
        '    absolute_redirect off;', *locations, '}', '',
    ]))
    node.appendStartCommand('nginx', isPostConfigCommand=True)


def install_sites(website, payments, host_port, wallet, *, security_sensor=None):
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
    _serve(website, names, locations, security_sensor)

    sites = {'www': website}
    if payments:
        _serve(payments, 'wallet.' + COMPANY_DOMAIN, [
            f'    location = /services {{ return 302 http://www.{COMPANY_DOMAIN}/alipay/; }}',
            _proxy('/', wallet, 'personal'),
        ], security_sensor)
        sites['wallet'] = payments
    return sites
