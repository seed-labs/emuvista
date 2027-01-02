"""Public wallet and private SSO desk use separate listeners and disjoint permissions."""

import hashlib
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import socket
from threading import RLock, Thread
import time
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError
from urllib.request import urlopen

from integrations import Unavailable
from operations import Operations, Problem, require
from intranet import Intranet
import visitors
import assistant_service
import history_orders


team = None
SITES = {'personal': ('personal',), 'store': ('store',), 'provider': ('provider',),
         'developer': ('store','provider'), 'support': ('personal','store','provider')}


class Handler(BaseHTTPRequestHandler):
    def reply(self, value, code=200, mime='application/json', cookie=None):
        raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(raw)

    def site(self):
        site = self.headers.get('X-H98-Site')
        require(site in SITES, '未知站点', 404)
        return site

    def session_id(self):
        cookies = SimpleCookie(self.headers.get('Cookie', ''))
        sid = cookies.get('h98_' + self.site())
        if not sid:
            return ''
        return self.session_key(sid.value)

    def session_key(self, value):
        site = self.site()
        return site + ':' + value if site in ('developer','support') else value

    def login(self, body):
        site = self.site()
        account = body.get('account')
        password = body.get('password')
        invalid = '账号、密码或站点不匹配'
        require(isinstance(account, str) and isinstance(password, str)
                and re.fullmatch(r'(?:[a-f0-9]{24}|H98-[a-f0-9]{20})', password), invalid, 401)
        # Only generated test accounts are valid. No caller-supplied email
        # or arbitrary credential is forwarded to an external identity service.
        wallet = service.cfg['wallets'].get(account)
        require(wallet and wallet['type'] in SITES[site], invalid, 401)
        try:
            service.ledger.authenticate(account, password)
        except HTTPError as error:
            if error.code in (400, 401, 403):
                raise Problem(invalid, 401) from None
            raise
        now = time.monotonic()
        sessions.pop(self.session_id(), None)
        for key, (_, expiry) in list(sessions.items()):
            if expiry <= now:
                del sessions[key]
        if len(sessions) >= 1024:
            del sessions[next(iter(sessions))]
        token = secrets.token_urlsafe(32)
        sessions[self.session_key(token)] = (account, now + 3600)
        return self.reply({'actor': account}, cookie=(
            f'h98_{site}={token}; Path=/; Max-Age=3600; HttpOnly; SameSite=Strict'))

    def user(self):
        if self.server.staff:
            require(hmac.compare_digest(self.headers.get('X-Company-SSO', ''), service.cfg['secret']),
                    '请通过员工门户登录', 403)
            return self.headers.get('Remote-User', '').lower()
        actor, expiry = sessions.get(self.session_id(), (None, 0))
        if expiry > time.monotonic() and service.cfg['wallets'][actor]['type'] in SITES[self.site()]:
            return actor
        raise Problem('请先登录', 401)

    def visitor(self, path, body=None):
        cookies = SimpleCookie(self.headers.get('Cookie', ''))
        token = cookies.get('h98_visit')
        value = token.value if token else ''
        cookie = None
        if not re.fullmatch('[a-f0-9]{64}', value):
            require(body is None, '请刷新页面后重试', 409)
            value = secrets.token_hex(32)
            cookie = f'h98_visit={value}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict'
        # A persistent company's candidate records outlive regenerated SSO clients.
        visitor = hashlib.sha256(value.encode()).hexdigest()
        if path in ('/models', '/help') and body is not None:
            result = assistant_service.infer(service, lock, visitor, path[1:], body)
        else:
            with lock:
                result = visitors.dispatch(service, visitor, path, body)
        return self.reply(result, cookie=cookie)

    def dispatch(self):
        path = self.path.partition('?')[0]
        staff = self.server.staff
        guest = not staff and self.headers.get('X-H98-Site') == 'visitor'
        if self.command == 'GET':
            if guest and not path.startswith('/assets/'):
                return self.visitor(path)
            if path == '/ready':
                return self.reply({'ready': True})
            if path == '/stores' and not staff:
                with lock:
                    return self.reply({'stores': service.catalog()})
            if staff:
                actor = self.user()
                if path == '/team-activity':
                    with lock:
                        require(team is not None, '暂无团队动态', 404)
                        activity = team.activity(actor)
                    return self.reply(activity)
                if path == '/history-orders':
                    params = parse_qs(urlsplit(self.path).query)
                    query = params.get('q', [''])[0].strip()
                    with lock:
                        roles = service.office.roles(actor)
                    result = history_orders.search(Path(__file__).with_name('history.sqlite'),
                        query, params.get('page', ['1'])[0], roles)
                    with lock:
                        service.handovers.lookup(query, result)
                    return self.reply(result)
                if path == '/handover':
                    params = parse_qs(urlsplit(self.path).query)
                    query = params.get('q', [''])[0].strip()
                    page = params.get('page', ['1'])[0]
                    require(len(query) <= 100 and re.fullmatch(r'[1-9][0-9]{0,6}', page), '查询条件无效', 400)
                    with lock:
                        result = service.handovers.page(actor, service.office.roles(actor), query, int(page))
                    return self.reply(result)
                if path == '/office-state':
                    with lock:
                        snapshot = service.office.snapshot(actor)
                        snapshot['teamEnabled'] = team is not None and 'manager' in snapshot['roles']
                        snapshot['handoverEnabled'] = 'employee' in snapshot['roles']
                    return self.reply(snapshot)
            if path == '/' or (staff and path == '/office') or re.fullmatch(r'/assets/[a-zA-Z0-9_-]+\.(js|css)', path):
                resource = ('/desk.html' if staff else '/wallet.html') if path in ('/', '/office') else path
                with urlopen(service.cfg['ledger'] + resource, timeout=12) as response:
                    content = response.read()
                    if path == '/' and not staff:
                        content = content.replace(b'__H98_SITE__', self.site().encode())
                    return self.reply(content, mime=response.headers['Content-Type'])
            require(path == '/state', '未找到页面', 404)
            with lock:
                actor = self.user()
                if not staff and self.site() == 'developer':
                    return self.reply(dict(actor=actor,**service.office.partners.snapshot(actor)))
                if not staff and self.site() == 'support':
                    return self.reply(service.support_view(actor))
                return self.reply(service.snapshot(actor, staff))
        agent = path == '/staff-agent'
        sync = staff and path == '/directory'
        if agent:
            require(staff and team is not None, '未知操作', 404)
            actor = team.authenticate(self.client_address[0], self.headers.get('Authorization', ''))
        elif sync:
            require(hmac.compare_digest(self.headers.get('X-Directory', ''), service.cfg['directory_key']),
                    '仅允许目录同步服务', 403)
        else:
            require(self.headers.get('X-Portal-Action', self.headers.get('X-H98-Action')) == '1', '无效请求', 403)
        size = int(self.headers.get('Content-Length', 0))
        require(0 < size < 16000, '请求长度无效', 400)
        body = json.loads(self.rfile.read(size))
        require(isinstance(body, dict), '请求格式无效', 400)
        if agent:
            with lock:
                result = team.dispatch(actor, body)
            return self.reply(result)
        if guest:
            return self.visitor(path, body)
        if not staff and path == '/actions/assistant' and self.site() == 'personal':
            with lock:
                actor = self.user()
            return self.reply(assistant_service.infer(service,lock,actor,'wallet',body))
        with lock:
            if sync:
                service.office.sync(body)
                return self.reply({'synced': True})
            if staff and path.startswith('/actions/office/'):
                return self.reply(service.office.operate(self.user(), path[len('/actions/office/'):], body))
            if path == '/session' and not staff:
                return self.login(body)
            if path == '/logout' and not staff:
                sessions.pop(self.session_id(), None)
                return self.reply({}, cookie=(
                    f'h98_{self.site()}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'))
            require(path.startswith('/actions/'), '未知操作', 404)
            if not staff and self.site() == 'developer':
                require(path[9:] in ('platform/register','platform/capability','platform/trial','platform/submit'),
                        '请通过商户或服务商平台办理',403)
            if not staff and self.site() == 'support':
                require(path[9:] == 'case' or (path[9:] == 'request' and body.get('kind') == 'appeal') or
                        (path[9:] == 'change' and service.many("SELECT id FROM tasks WHERE id=? AND kind='appeal'",
                                                              body.get('task'))), '仅限客服业务',403)
            operate = service.employee if staff else service.public
            return self.reply(operate(self.user(), path[9:], body))

    def do_GET(self):
        try:
            self.dispatch()
        except Problem as error:
            self.reply({'error': str(error)}, error.status)
        except HTTPError as error:
            print('Upstream HTTP', error.code, error.url.split('?')[0], flush=True)
            self.reply({'error': '上游未确认，请查阅记录后重试'}, 502)
        except (OSError, Unavailable) as error:
            print(type(error).__name__, flush=True)
            self.reply({'error': '服务暂时不可用，请刷新核对结果'}, 503)
        except (ValueError, TypeError):
            self.reply({'error': '输入格式无效'}, 400)

    do_POST = do_GET


def notifications():
    while True:
        time.sleep(4)
        with lock:
            pending = service.pending_notifications()
        for row in pending:
            try:
                text = f"{row['action']} · {row['reference']}"
                if row['handover']:
                    text += f" · [查看业务交接]({service.cfg['office_url']}?ref={row['handover']}#handover)"
                mid = service.peers.notify(row['channel'], text)
            except (OSError, Unavailable) as error:
                print('Notification deferred:', type(error).__name__, flush=True)
                break
            with lock:
                service.db.execute('UPDATE events SET message=? WHERE id=?', (mid, row['id']))


def monitor():
    while True:
        for name, target in service.office.services.items():
            try:
                with socket.create_connection((target['host'], target['port']), timeout=2):
                    online = True
            except OSError:
                online = False
            with lock:
                service.office.observe(name, online)
        time.sleep(30)


if __name__ == '__main__':
    sessions = {}
    lock = RLock()
    service = Operations(json.loads(Path('/run/commerce.json').read_text()), '/records/company.db')
    Intranet(service).seed(service.cfg.get('starter_tasks', []))
    roster = Path(__file__).with_name('workforce.json')
    if roster.is_file():
        from workforce import Workforce
        team = Workforce(service, json.loads(roster.read_text()),
                         json.loads(Path('/run/employee-keys.json').read_text()))
        Thread(target=team.customer_visits, args=(lock,), daemon=True).start()
    Thread(target=monitor, daemon=True).start()
    public = ThreadingHTTPServer(('0.0.0.0', 8090), Handler)
    private = ThreadingHTTPServer(('0.0.0.0', 8091), Handler)
    public.staff, private.staff = False, True
    Thread(target=notifications, daemon=True).start()
    Thread(target=service.handovers.run, args=(lock, assistant_service.draft), daemon=True).start()
    Thread(target=private.serve_forever, daemon=True).start()
    public.serve_forever()
