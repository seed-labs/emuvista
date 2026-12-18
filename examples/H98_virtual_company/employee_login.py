"""Browser-like acceptance checks for the isolated company login, run on an H98 workstation."""

from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener
import json
import socket
import sys


class LoginForm(HTMLParser):
    action = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form' and attributes.get('id') == 'kc-form-login':
            self.action = attributes['action']


def main():
    for host, address in (('portal', '10.164.20.17'), ('sso', '10.164.20.70'), ('ops', '10.164.20.121')):
        if socket.gethostbyname(host + '.alipay.com') != address:
            raise SystemExit('Run only on the simulated employee network')
    browser = build_opener(HTTPCookieProcessor(CookieJar()))
    browser.addheaders = [('User-Agent', 'Mozilla/5.0'), ('Accept', 'text/html,application/xhtml+xml')]
    portal, ops = 'http://portal.alipay.com', 'http://ops.alipay.com'

    def visit(url, submit=False):
        request = Request(url, data=b'' if submit else None, headers={'Origin': ops} if submit else {})
        with browser.open(request, timeout=25) as response:
            return response.read().decode()

    form = LoginForm()
    form.feed(visit(portal + '/'))
    assert urlsplit(form.action).hostname == 'sso.alipay.com'
    password = json.loads(sys.stdin.readline())['EMP0001']
    data = urlencode(dict(username='EMP0001', password=password, credentialId='')).encode()
    with browser.open(Request(form.action, data=data), timeout=25) as response:
        assert response.geturl() == portal + '/'
        page = response.read().decode()
    assert '<h1>员工门户</h1>' in page and '/realms/company/account/' not in page
    visit(ops + '/office')
    assert visit(ops + '/staff/me') == 'emp0001'
    assert '已退出本系统' in visit(ops + '/staff/logout?office=1', True)
    assert '已退出本系统' in visit(ops + '/office')
    assert visit(portal + '/staff/me') == 'emp0001'
    print(page)


if __name__ == '__main__':
    main()
