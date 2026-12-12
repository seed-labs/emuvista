"""Employee entry points to the native company applications."""

from html import escape
from pathlib import Path

from examples.H00_mini_internet import host_zone
from examples.H01_mini_internet_with_company.mini_internet_with_company import (
    COMPANY_ASN, COMPANY_DOMAIN, address,
)

PORTAL_IP = address('applications', 17)
AUDIT_COLLECTOR_IP = address('management', 22)


def install_portal(emu, groups):
    company = emu.getLayer('Base').getAutonomousSystem(COMPANY_ASN)
    portal = company.createHost('employee_portal').joinNetwork('applications', address=PORTAL_IP)
    portal.addSoftware('nginx')
    portal.setFile('/etc/nginx/sites-enabled/default', f"""server {{
    listen 80 default_server;
    server_name portal.{COMPANY_DOMAIN};
    root /srv/employee-portal;
    access_log syslog:server={AUDIT_COLLECTOR_IP}:1514,tag=company_portal combined;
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
<header><span class="brand">蚂蚁集团 <small>业务仿真</small></span>办公网 / 远程办公</header>
<main>
<h1>员工门户</h1>
<p>仅使用演示账号。各应用按岗位授权，登录时选择 Company。</p>
{''.join(sections)}
</main>
<footer>内部业务仿真 · 岗位、商户和业务记录均为虚构。</footer>
</body>
</html>
""")
    portal.appendStartCommand('nginx', isPostConfigCommand=True)
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'portal A {PORTAL_IP}')
