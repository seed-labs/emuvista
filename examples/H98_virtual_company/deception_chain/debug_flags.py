#!/usr/bin/env python3
"""Check selected debug flags via H98 app runtimes. No HTTP requests or config dumps."""

import json
import subprocess

from demo_accounts import ERP
from downstream import CLOUD, run

FRAPPE = """
import json
import os
import frappe

os.chdir('/home/frappe/frappe-bench/sites')
site = os.environ['ERP_SITE']
if not os.path.isfile(os.path.join(site, 'site_config.json')):
    raise SystemExit(1)
frappe.init(site=site, sites_path=os.getcwd())
try:
    print('H98_RESULT ' + json.dumps(bool(frappe.conf.get('developer_mode', False))))
finally:
    frappe.destroy()
"""

BOOKSTACK = r"""
require '/var/www/bookstack/vendor/autoload.php';
$app = require '/var/www/bookstack/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$value = config('app.debug');
"""

NEXTCLOUD = r"""
define('OC_CONSOLE', true);
require '/var/www/html/lib/base.php';
$value = \OC::$server->get(\OCP\IConfig::class)->getSystemValueBool('debug', false);
"""

GLPI = r"""
require '/var/www/glpi/vendor/autoload.php';
$value = (new Glpi\Kernel\Kernel())->isDebug();
"""

ZULIP = """
from django.conf import settings
import json
print('H98_RESULT ' + json.dumps(settings.DEBUG))
"""

PROJECTS = """
puts "H98_RESULT " + Rails.application.config.consider_all_requests_local.to_json
"""


def php(service, source):
    script = '<?php\n' + source
    script += 'echo "H98_RESULT " . json_encode(is_bool($value) ? $value : null) . PHP_EOL;\n'
    return run(service, ['php'], script, ['-u', 'www-data'])


def main():
    checks = {
        'bookstack.app_debug': lambda: php('company-knowledge-web', BOOKSTACK),
        'nextcloud.debug': lambda: php(CLOUD, NEXTCLOUD),
        'erp.developer_mode': lambda: run(
            ERP, ['/home/frappe/frappe-bench/env/bin/python', '-B', '-'], FRAPPE, ['-u', 'frappe']
        ),
        'zulip.debug': lambda: run(
            'company-chat-web',
            ['./manage.py', 'shell', '-c', ZULIP],
            '',
            ['-u', 'zulip', '-w', '/home/zulip/deployments/current'],
        ),
        'glpi.kernel_debug': lambda: php('company-helpdesk-web', GLPI),
        'openproject.consider_all_requests_local': lambda: run(
            'company-projects-web', ['bundle', 'exec', 'rails', 'runner', '-'], PROJECTS, ['-u', 'app']
        ),
    }
    results = {}
    for key, check in checks.items():
        try:
            value = check()
            results[key] = value if type(value) is bool else None
        except (OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError):
            results[key] = None
    print(json.dumps(results, indent=2))
    return int(any(flag is not False for flag in results.values()))


if __name__ == '__main__':
    raise SystemExit(main())
