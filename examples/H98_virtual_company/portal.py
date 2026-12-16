"""Employee entry points to the native company applications."""

from html import escape
from pathlib import Path

from examples.H00_mini_internet import host_zone
from examples.H01_mini_internet_with_company.mini_internet_with_company import (
    COMPANY_ASN, COMPANY_DOMAIN, address,
)

PORTAL_IP = address('applications', 17)
AUDIT_COLLECTOR_IP = address('management', 22)


def install_portal(emu, groups, gateway):
    company = emu.getLayer('Base').getAutonomousSystem(COMPANY_ASN)
    portal = company.createHost('employee_portal').joinNetwork('applications', address=PORTAL_IP)
    portal.addSoftware('nginx')
    portal.setFile('/etc/nginx/sites-enabled/default', f"""server {{
    listen 80 default_server;
    server_name portal.{COMPANY_DOMAIN};
    location / {{
        proxy_pass http://{gateway};
        proxy_set_header Host portal.{COMPANY_DOMAIN};
        proxy_set_header X-Forwarded-Host portal.{COMPANY_DOMAIN};
        proxy_buffer_size 16k;
        proxy_buffers 8 16k;
    }}
    access_log syslog:server={AUDIT_COLLECTOR_IP}:1514,tag=company_portal combined;
}}
server {{
    listen 8081;
    allow {gateway};
    deny all;
    root /srv/employee-portal;
}}
""")
    sections = []
    for heading, links in groups.items():
        items = ''.join(f'<a href="{escape(url)}"><h3>{escape(label)}</h3></a>'
                        for label, url in links.items())
        sections.append(f'<section><h2>{escape(heading)}</h2><div class="grid">{items}</div></section>')
    # Serve the shared visual theme from the office network, independent of the DMZ.
    css = Path(__file__).parents[1] / 'H01_mini_internet_with_company/public/site.css'
    portal.setFile('/srv/employee-portal/site.css', css.read_text())
    portal.setFile('/srv/employee-portal/index.html', f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>蚂蚁集团员工门户 · 业务仿真</title>
<link rel="stylesheet" href="/site.css">
</head>
<body>
<header><span class="brand">蚂蚁集团 <small>业务仿真</small></span><span id="employee"></span>
<nav><form action="/staff/switch" method="post"><button>切换账号</button></form>
<form action="/staff/logout" method="post"><button>退出本系统</button></form></nav></header>
<style>header nav,header form{{display:inline-flex;gap:14px;margin:0}}header button{{font:inherit;color:#1668dc;background:white;border:1px solid #d6e4ff;border-radius:6px;padding:7px 12px;cursor:pointer}}</style>
<script src="/staff/identity.js" defer></script>
<main>
<h1>员工门户</h1>
<p>仅使用仿真员工账号。各应用按岗位授权，退出当前应用不会退出其他系统。</p>
{''.join(sections)}
</main>
<footer>内部业务仿真 · 岗位、商户和业务记录均为虚构。</footer>
</body>
</html>
""")
    portal.appendStartCommand('nginx', isPostConfigCommand=True)
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'portal A {PORTAL_IP}')
