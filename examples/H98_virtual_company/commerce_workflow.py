"""Run inside the office network. Exercises only the isolated H98 demo accounts."""

from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from time import monotonic, sleep
from uuid import uuid4


class LoginPage(HTMLParser):
    action = ''

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form' and attributes.get('id') == 'kc-form-login':
            self.action = attributes['action']


class Session:
    def __init__(self, account):
        self.browser = build_opener(HTTPCookieProcessor(CookieJar()))
        self.browser.addheaders = [('User-Agent', 'Mozilla/5.0'), ('Accept', 'text/html,application/xhtml+xml')]
        if not account.startswith('EMP'):
            self.url = 'http://www.company.com/wallet/'
            self.call('session', {'account': account})
            return
        self.url = 'http://ops.company.com/'
        login = LoginPage()
        with self.browser.open(self.url, timeout=20) as response:
            login.feed(response.read().decode())
        assert urlsplit(login.action).netloc == 'login.company.com'
        form = urlencode({'username': account, 'password': 'EmployeeDemo123!', 'credentialId': ''}).encode()
        with self.browser.open(Request(login.action, data=form), timeout=20) as response:
            assert response.geturl() == self.url
        assert self.state()['actor'] == account.lower()

    def call(self, path, body=None, expected=200):
        data = None if body is None else json.dumps(body).encode()
        req = Request(self.url + path, data=data, headers={'Content-Type':'application/json','X-H98-Action':'1'})
        try:
            with self.browser.open(req, timeout=50) as response:
                assert response.status == expected, (path, expected, response.status)
                return json.load(response)
        except HTTPError as error:
            if error.code != expected:
                raise AssertionError((path, error.code, error.read()[:160])) from None

    def state(self):
        return self.call('state')

    def act(self, action, expected=200, **kwargs):
        return self.call('actions/' + action, kwargs, expected)


def merchant_workflow(operator, buyer):
    seller, provider = Session('books'), Session('provider')
    store = seller.state()['stores'][0]
    if store['status'] in ('draft', 'returned'):
        store = seller.act('apply')
    if store['status'] == 'review':
        store = operator.act('merchant', store='books', result='approve')
    if store['status'] == 'approved':
        store = seller.act('sign')
    assert store['customer'] and store['contract']
    if store['app_status'] in ('draft', 'returned', 'offline'):
        store = seller.act('submit', app='云栖书屋小程序')
    if store['app_status'] == 'review':
        store = operator.act('application', store='books', result='approve')
    assert any(s['id'] == 'books' for s in buyer.state()['shops'])
    if not store['provider']:
        seller.act('grant')
    sale = buyer.act('pay', id=str(uuid4()), payee='books', amount=100, description='样书')
    delegated = provider.state()
    assert any(p['id'] == sale['id'] for p in delegated['payments'])
    assert all('payer' not in p for p in delegated['payments'])
    provider.act('refund', 403)
    seller.act('revoke')
    assert not any(p['id'] == sale['id'] for p in provider.state()['payments'])
    if store['provider']:
        seller.act('grant')
    print('PASS: merchant, ERP, contract, mini program, delegated read and revocation', flush=True)


def risk_workflow(operator, buyer, support):
    peer = Session('yu')
    before = buyer.state()['balance'], peer.state()['balance']
    order = dict(payee='yu', amount=50000, description='大额复核')
    risk = buyer.act('pay', id=str(uuid4()), **order)
    assert risk['status'] == 'review'
    support.act('risk', 403, id=risk['id'], approve=True)
    assert operator.act('risk', id=risk['id'], approve=False)['status'] == 'declined'
    assert buyer.state()['balance'] == before[0]
    operator.act('freeze', account='yu', reason='演示风控复核')
    try:
        assert peer.state()['frozen']
        buyer.act('pay', 409, id=str(uuid4()), **order)
    finally:
        operator.act('unfreeze', account='yu')
    assert not peer.state()['frozen']
    if before[0] >= order['amount']:
        for payer, payee in ((buyer, 'yu'), (peer, 'lin')):
            row = payer.act('pay', id=str(uuid4()), **{**order, 'payee': payee})
            assert row['status'] == 'review'
            assert operator.act('risk', id=row['id'], approve=True)['status'] == 'paid'
        assert (buyer.state()['balance'], peer.state()['balance']) == before
    print('PASS: manual review, permissions, suspension and recovery', flush=True)


def main():
    buyer, shop = Session('lin'), Session('tea')
    operator, finance, support = Session('EMP0001'), Session('EMP0003'), Session('EMP0002')
    merchant_workflow(operator, buyer)
    before, merchant = buyer.state()['balance'], shop.state()['balance']
    order = dict(id=str(uuid4()), payee='tea', amount=3200, description='湖畔点单')
    paid = buyer.act('pay', **order)
    assert paid['status'] == 'paid' and paid['receipt'] == 'committed'
    assert buyer.act('pay', **order)['id'] == paid['id']
    buyer.act('pay', 409, **{**order, 'amount': 3300})
    assert buyer.state()['balance'] == before - 3200 and shop.state()['balance'] == merchant + 3200

    refund = buyer.act('refund', id=str(uuid4()), original=paid['id'], amount=800, description='退回一杯')
    assert refund['status'] == 'requested'
    buyer.act('refund', 409, id=str(uuid4()), original=paid['id'], amount=2401, description='超额校验')
    support.act('refund', 403, id=refund['id'], approve=True)
    assert finance.act('refund', id=refund['id'], approve=True)['status'] == 'paid'
    finance.act('refund', 409, id=refund['id'], approve=True)
    assert buyer.state()['balance'] == before - 2400 and shop.state()['balance'] == merchant + 2400
    batch = finance.act('reconcile')
    assert not batch['differences']
    assert {p['id'] for p in finance.state()['payments'] if p['batch'] == batch['id']} >= {paid['id'], refund['id']}
    print('PASS: native ledger payment, replay, refund, permissions, reconciliation', paid['id'], flush=True)

    risk_workflow(operator, buyer, support)
    case = buyer.act('case', id=paid['id'], message='请核对部分退款')
    support.act('support', ticket=case['ticket'], reply='退款已入账')
    assert any(row['id']==case['ticket'] and row['reply']=='退款已入账' for row in buyer.state()['cases'])
    print('PASS: GLPI customer service and wallet reply', flush=True)
    deadline = monotonic() + 35
    while not any(event['reference'] == paid['id'] and event['message'] for event in finance.state()['events']):
        assert monotonic() < deadline, 'No payment notification in Zulip'
        sleep(2)
    print('PASS: Zulip notification', paid['id'])


if __name__ == '__main__':
    main()
