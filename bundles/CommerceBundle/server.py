"""Public wallet and private SSO desk use separate listeners and disjoint permissions."""

import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
from threading import RLock, Thread
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from integrations import Unavailable
from operations import Operations, Problem, PROVIDER, require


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

    def user(self):
        if self.server.staff:
            require(hmac.compare_digest(self.headers.get('X-Company-SSO', ''), service.cfg['secret']),
                    '请通过员工门户登录', 403)
            return self.headers.get('Remote-User', '').lower()
        cookies = SimpleCookie(self.headers.get('Cookie', ''))
        sid = cookies.get('h98_wallet')
        if sid and sid.value in sessions:
            actor, expiry = sessions[sid.value]
            if expiry > time.monotonic():
                return actor
        raise Problem('请选择演示钱包', 401)

    def dispatch(self):
        path = self.path.partition('?')[0]
        staff = self.server.staff
        if self.command == 'GET':
            if path == '/ready':
                return self.reply({'ready': True})
            if path == '/stores' and not staff:
                with lock:
                    return self.reply({'stores': service.catalog()})
            if staff:
                self.user()
            if path == '/' or re.fullmatch(r'/assets/[a-zA-Z0-9_-]+\.(js|css)', path):
                resource = ('/desk.html' if staff else '/wallet.html') if path == '/' else path
                with urlopen(service.cfg['ledger'] + resource, timeout=12) as response:
                    return self.reply(response.read(), mime=response.headers['Content-Type'])
            if path == '/profiles' and not staff:
                profiles = [{'key': k, 'name': w['name'], 'type': w['type']}
                            for k, w in service.wallets.items()]
                return self.reply(profiles + [{'key': 'provider', 'name': PROVIDER, 'type': 'provider'}])
            require(path == '/state', '未找到页面', 404)
            with lock:
                return self.reply(service.snapshot(self.user(), staff))
        require(self.headers.get('X-H98-Action') == '1', '无效请求', 403)
        size = int(self.headers.get('Content-Length', 0))
        require(0 < size < 16000, '请求长度无效', 400)
        body = json.loads(self.rfile.read(size))
        require(isinstance(body, dict), '请求格式无效', 400)
        with lock:
            if path == '/session' and not staff:
                actor = body.get('account')
                require(actor == 'provider' or actor in service.wallets, '请选择演示账号', 400)
                now = time.monotonic()
                for key, (_, expiry) in list(sessions.items()):
                    if expiry <= now:
                        del sessions[key]
                if len(sessions) >= 1024:
                    del sessions[next(iter(sessions))]
                token = secrets.token_urlsafe(32)
                sessions[token] = (actor, now + 3600)
                return self.reply({'actor': actor}, cookie=f'h98_wallet={token}; Path=/wallet/; HttpOnly; SameSite=Strict')
            require(path.startswith('/actions/'), '未知操作', 404)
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
                mid = service.peers.notify(row['channel'], f"{row['action']} · {row['reference']}")
            except (OSError, Unavailable) as error:
                print('Notification deferred:', type(error).__name__, flush=True)
                break
            with lock:
                service.db.execute('UPDATE events SET message=? WHERE id=?', (mid, row['id']))


if __name__ == '__main__':
    sessions = {}
    lock = RLock()
    service = Operations(json.loads(Path('/run/commerce.json').read_text()), '/records/company.db')
    public = ThreadingHTTPServer(('0.0.0.0', 8090), Handler)
    private = ThreadingHTTPServer(('0.0.0.0', 8091), Handler)
    public.staff, private.staff = False, True
    Thread(target=notifications, daemon=True).start()
    Thread(target=private.serve_forever, daemon=True).start()
    public.serve_forever()
