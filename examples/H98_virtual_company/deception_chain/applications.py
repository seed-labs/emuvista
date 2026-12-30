"""Exchange a single JSON request with a scoped handler inside the H98 application."""

import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREFIX = 'H98_RESULT '
SERVICES = {
    'ticket': 'company-helpdesk-web',
    'page': 'company-knowledge-web',
    'drive': 'as164h-Cloud_Drive-10.164.20.16',
    'chat': 'company-chat-web',
}


def run_native(service, handler, request, *, timeout=45):
    """Execute only a packaged handler. Event data travels separately over stdin."""
    cmd = ['docker', 'exec', '-i', '-u']
    if service == 'chat':
        handler = 'import json, sys\nrequest = json.load(sys.stdin)\n' + handler
        cmd += [
            'zulip',
            '-w',
            '/home/zulip/deployments/current',
            SERVICES[service],
            './manage.py',
            'shell',
            '-c',
            handler,
        ]
    else:
        cmd += ['www-data', SERVICES[service], 'php', '-r', handler.removeprefix('<?php')]
    try:
        result = subprocess.run(
            cmd,
            input=json.dumps(request, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        lines = [line[len(PREFIX) :] for line in result.stdout.splitlines() if line.startswith(PREFIX)]
        if result.returncode or len(lines) != 1:
            raise RuntimeError(f'{service} request failed or returned ambiguous output.')
        return json.loads(lines[0])
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'{service} timed out. Retry with the same request.') from None
    except (OSError, ValueError):
        raise RuntimeError(f'{service} request failed or returned invalid JSON.') from None


class Company:
    def invoke(self, service, request):
        filenames = {'chat': 'zulip.py', 'ticket': 'ticket.php', 'page': 'page.php'}
        return run_native(service, (HERE / filenames[service]).read_text(), request)

    def read(self, topic):
        return self.invoke('chat', {'op': 'read', 'topic': topic})

    def send(self, topic, sender, body):
        return self.invoke('chat', {'op': 'send', 'topic': topic, 'sender': sender, 'body': body})

    def poll(self, after):
        return self.invoke('chat', {'op': 'poll', 'after': after})['messages']

    def source(self):
        ticket = self.invoke('ticket', {'op': 'source'})
        ticket['article'] = self.invoke('page', {'op': 'source'})
        return ticket

    def document(self, service, key, body=None):
        request = {'op': 'get', 'key': key}
        if body is not None:
            request.update(op='put', body=body)
        return self.invoke(service, request)
