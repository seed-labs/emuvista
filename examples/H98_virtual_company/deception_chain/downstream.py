#!/usr/bin/env python3
"""Read H98 demo account status from local consumers. No HTTP, login or LDAP requests."""

import json
import subprocess

from demo_accounts import DIRECTORY, OUTPUT, ROSTER, container

CLOUD = 'as164h-Cloud_Drive-10.164.20.16'
CONSUMERS = (
    'employee-directory',
    'cloud-cloud-company-com',
    'company-chat',
    'company-projects',
    'company-knowledge',
    'company-helpdesk',
)
CODES = ('EMP0001', 'EMP0002', 'EMP0003')

MIRROR = """
import json
with open('/identity-state/profiles.json') as stream:
    consumers = json.load(stream)['consumers']
result = {}
for name in names:
    people = consumers[name]
    result[name] = {
        'inactive': sum(people.get(code, {}).get('active') is False for code in codes),
        'active_cz': sum(people.get('CZ%04d' % i, {}).get('active') is True for i in range(1, 41)),
    }
print('H98_RESULT ' + json.dumps(result))
"""

CHAT = """
import json
from zerver.models import CustomProfileFieldValue

result = []
for code in codes:
    values = CustomProfileFieldValue.objects.filter(
        field__realm__string_id='', field__name='Employee ID', value=code)
    flags = list(values.values_list('user_profile__is_active', flat=True))
    result.append(flags == [False])
print('H98_RESULT ' + json.dumps(result))
"""

PROJECTS = """
result = codes.map { |id| User.where(login: id.downcase).pluck(:status) == ["locked"] }
puts "H98_RESULT " + result.to_json
"""

HELPDESK = r"""
require '/var/www/glpi/vendor/autoload.php';
(new Glpi\Kernel\Kernel())->boot();
foreach ($codes as $code) {
    $rows = iterator_to_array($DB->request([
        'SELECT' => ['is_active', 'is_deleted'], 'FROM' => 'glpi_users',
        'WHERE' => ['name' => strtolower($code)],
    ]), false);
    $result[] = count($rows) === 1 && (string)$rows[0]['is_active'] === '0'
                                    && (string)$rows[0]['is_deleted'] === '0';
}
"""

NEXTCLOUD = r"""
define('OC_CONSOLE', true);
require '/var/www/html/lib/base.php';
$db = \OC::$server->get(\OCP\IDBConnection::class);
foreach ($codes as $code) {
    $q = $db->getQueryBuilder();
    $q->select('uid')->from('users')->where($q->expr()->eq('uid', $q->createNamedParameter($code)));
    $found = $q->executeQuery()->fetchAll();
    $q = $db->getQueryBuilder();
    $q->select('configvalue')->from('preferences')
      ->where($q->expr()->eq('userid', $q->createNamedParameter($code)))
      ->andWhere($q->expr()->eq('appid', $q->createNamedParameter('core')))
      ->andWhere($q->expr()->eq('configkey', $q->createNamedParameter('enabled')));
    $flags = $q->executeQuery()->fetchAll();
    $result[] = count($found) === 1 && $found[0]['uid'] === $code
                && count($flags) === 1 && $flags[0]['configvalue'] === 'false';
}
"""

KNOWLEDGE = r"""
require '/var/www/bookstack/vendor/autoload.php';
$app = require '/var/www/bookstack/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$columns = Illuminate\Support\Facades\Schema::getColumnListing('users');
$hasFlags = preg_grep('/active|enabled|disabled|blocked|locked|status|delet|suspend/i', $columns);
foreach ($codes as $code) {
    $result[] = getenv('AUTH_METHOD') === 'saml2' && $hasFlags === []
                && BookStack\Users\Models\User::where('external_auth_id', $code)->count() === 1;
}
"""


def cloud_container():
    # The cloud container's name and Compose service differ in SEED output.
    fields = (
        '{{.Id}} {{.State.Running}} {{.HostConfig.NetworkMode}} '
        '{{index .Config.Labels "com.docker.compose.service"}} '
        '{{index .Config.Labels "com.docker.compose.project.working_dir"}}'
    )
    parts = (
        subprocess.check_output(
            ['docker', 'inspect', '--type', 'container', '-f', fields, CLOUD],
            text=True,
            timeout=10,
            stderr=subprocess.DEVNULL,
        )
        .strip()
        .split(maxsplit=4)
    )
    if parts[1:] != ['true', 'output_net_164_applications', 'hnode_164_cloud', str(OUTPUT)]:
        raise RuntimeError('Unexpected cloud service')
    return parts[0]


def run(service, args, source, options=()):
    target = cloud_container() if service == CLOUD else container(service)
    cmd = ['docker', 'exec', '-i', *options, target, *args]
    out = subprocess.run(cmd, input=source, capture_output=True, check=True, text=True, timeout=90)
    (row,) = [line for line in out.stdout.splitlines() if line.startswith('H98_RESULT ')]
    return json.loads(row.removeprefix('H98_RESULT '))


def php(service, source):
    script = '<?php\n$codes = ' + json.dumps(CODES) + ';\n$result = [];\n' + source
    script += 'echo "H98_RESULT " . json_encode($result, JSON_THROW_ON_ERROR) . PHP_EOL;\n'
    return run(service, ['php'], script, ['-u', 'www-data'])


def main():
    if tuple(ROSTER) != CODES:
        raise SystemExit('Unexpected H98 demo roster')
    header = 'codes = ' + json.dumps(CODES) + '\n'
    checks = {
        'sync_records': lambda: run(
            DIRECTORY, ['python3', '-B', '-'], header + 'names = ' + json.dumps(CONSUMERS) + '\n' + MIRROR
        ),
        'zulip_inactive': lambda: run(
            'company-chat-web',
            ['./manage.py', 'shell', '-c', header + CHAT],
            '',
            ['-u', 'zulip', '-w', '/home/zulip/deployments/current'],
        ),
        'glpi_inactive_retained': lambda: php('company-helpdesk-web', HELPDESK),
        'nextcloud_core_disabled': lambda: php(CLOUD, NEXTCLOUD),
        'bookstack_saml_profiles_only': lambda: php('company-knowledge-web', KNOWLEDGE),
        'openproject_locked': lambda: run(
            'company-projects-web',
            ['bundle', 'exec', 'rails', 'runner', '-'],
            header + PROJECTS,
            ['-u', 'app'],
        ),
    }
    report = {'unverified': ['ldap_local_state', 'bookstack_local_disable', 'session_revocation']}
    failed = []
    for name, check in checks.items():
        try:
            result = check()
            if name == 'sync_records':
                expected = {key: {'inactive': 3, 'active_cz': 40} for key in CONSUMERS}
                report[name] = result
                if result != expected:
                    failed.append(name)
            else:
                report[name] = dict(zip(CODES, result, strict=True))
                if not all(flag is True for flag in result):
                    failed.append(name)
        except (OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError):
            # Suppress CLI tracebacks and application logs, which may include private settings.
            report[name] = 'query_failed'
            failed.append(name)
    report['failed_checks'] = failed
    print(json.dumps(report, indent=2))
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
