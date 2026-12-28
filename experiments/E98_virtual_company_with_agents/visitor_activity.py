"""Public-site visitors on the external LAN, using only the website's guest API."""

from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.cookies import SimpleCookie
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import random
import sys
from tempfile import NamedTemporaryFile
import time


APPLICATION_INTERVAL = 6 * 60 * 60
PAGES = ('/', '/alipay/', '/open/', '/merchant/', '/partner/', '/help/', '/models/')


def replace_file(path, text, mode):
    with NamedTemporaryFile('w', dir=path.parent, delete=False) as temporary:
        os.fchmod(temporary.fileno(), mode)
        temporary.write(text)
    os.replace(temporary.name, path)


def install_visitors(output, project):
    """Use the existing external workstation's routes and no employee credentials."""
    services = project['services']
    site = services['hnode_164_website']['networks']['net_164_dmz']['ipv4_address']
    commerce = services['company-commerce-api']
    records = next(Path(v.split(':')[0]) for v in commerce['volumes'] if v.endswith(':/records'))
    visits = records.parent / 'visits'
    if visits.is_symlink():
        raise ValueError('The visitor state directory cannot be a symlink')
    visits.mkdir(exist_ok=True, mode=0o700)
    replace_file(output / 'visitor_activity.py', Path(__file__).read_text(), 0o644)
    services['company-public-visitors'] = {
        'image': 'python:3.12-alpine',
        'network_mode': 'service:hnode_163_visitor',
        'depends_on': {'hnode_163_visitor': {'condition': 'service_started'},
                       'company-erp-frontend': {'condition': 'service_healthy'},
                       'company-commerce-api': {'condition': 'service_healthy'}},
        'cap_drop': ['ALL'],
        'cap_add': ['CHOWN', 'SETGID', 'SETUID'],
        'volumes': ['./visitor_activity.py:/visitor_activity.py:ro', f'{visits}:/visits'],
        'command': ['python3', '-Bu', '/visitor_activity.py', site],
        'restart': 'unless-stopped',
    }


class Website:
    def __init__(self, address):
        # Use only the simulated DMZ, even if the host has a public resolver or proxy.
        if IPv4Address(address) not in IPv4Network('10.164.10.0/24'):
            raise ValueError('Expected the simulated company website address')
        self.address = address

    def visit(self, path, cookie='', body=None):
        headers = {'Host': 'www.alipay.com'}
        if cookie:
            headers['Cookie'] = 'h98_visit=' + cookie
        if body is not None:
            headers.update({'X-Portal-Action': '1', 'Content-Type': 'application/json'})
            body = json.dumps(body).encode()
        with closing(HTTPConnection(self.address, timeout=45)) as connection:
            connection.request('POST' if body else 'GET', path, body, headers)
            response = connection.getresponse()
            content = response.read()
            if response.status != 200:
                raise HTTPException(f'{path} returned HTTP {response.status}')
            if path == '/visitor/jobs':
                cookies = SimpleCookie(response.getheader('Set-Cookie', ''))
                if 'h98_visit' in cookies:
                    cookie = cookies['h98_visit'].value
                if not cookie:
                    raise HTTPException('Missing recruitment session')
                return cookie, json.loads(content)


def use_visitor_account(directory):
    # The bind mount can belong to a different user than the compiler.
    # Drop privileges before making requests or reading any visitor data.
    if os.geteuid() == 0:
        owner = directory.stat()
        uid, gid = owner.st_uid or 65534, owner.st_gid or 65534
        if owner.st_uid == 0:
            os.chown(directory, uid, gid, follow_symlinks=False)
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    if not os.access(directory, os.W_OK | os.X_OK):
        raise PermissionError(f'Cannot save visitor state in {directory}')


def save(path, state):
    replace_file(path, json.dumps(state, ensure_ascii=False), 0o600)


def visit(site, path, now):
    state = json.loads(path.read_text()) if path.exists() else {}
    if state.get('next', 0) > now and random.choice((True, False)):
        site.visit(random.choice(PAGES))
        return

    site.visit('/jobs/')
    if 0 < state.get('next', 0) <= now:
        state = {}
    cookie, board = site.visit('/visitor/jobs', state.get('cookie', ''))
    if 'next' in state:
        for application in board['applications']:
            print('回访招聘进度', application['applicant'], application['status'], *application['notices'])
        return

    if 'opening' not in state:
        if not board['openings'] or not board['profiles']:
            return
        opening = random.choice(board['openings'])
        profiles = board['profiles']
        matches = [name for name, details in profiles.items()
                   if any(word in details and word in opening['job_title'] for word in ('研发', '运营', '模型'))]
        state = {'cookie': cookie, 'opening': opening['name'], 'profile': random.choice(matches or list(profiles))}
        # The server deduplicates by visitor and job, so save both before submitting.
        save(path, state)

    if not board['applications'] and any(job['name'] == state['opening'] for job in board['openings']):
        payload = {'opening': state['opening'], 'profile': state['profile']}
        _, board = site.visit('/visitor/jobs', state['cookie'], payload)
    for application in board['applications']:
        print('官网投递', application['profile'], application['title'], application['applicant'])
    state['next'] = now + APPLICATION_INTERVAL
    save(path, state)


def main():
    path = Path('/visits/visitor.json')
    use_visitor_account(path.parent)
    site = Website(sys.argv[1])
    while True:
        try:
            visit(site, path, time.time())
        except (HTTPException, OSError, ValueError, KeyError) as error:
            print('官网访问稍后重试', error)
            time.sleep(30)
        else:
            time.sleep(random.randint(180, 300))


if __name__ == '__main__':
    main()
