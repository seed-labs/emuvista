"""Run inside the office network. Exercises only the isolated H98 demo accounts."""

from html.parser import HTMLParser
from datetime import datetime, timedelta
from http.cookiejar import CookieJar
import json
import socket
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from time import monotonic, sleep
from uuid import uuid4


ACCOUNTS = {}
EMPLOYEE_PASSWORDS = {}
SITES = {
    'personal': 'http://wallet.alipay.com/',
    'store': 'http://www.alipay.com/merchant/console/',
    'provider': 'http://www.alipay.com/partner/console/',
}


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
        if account is None:
            self.url = 'http://www.alipay.com/visitor/'
            return
        if not account.startswith('EMP'):
            profile = ACCOUNTS[account]
            self.url = SITES[profile['type']]
            self.call('session', {'account': account, 'password': profile['password']})
            return
        self.url = 'http://ops.alipay.com/'
        login = LoginPage()
        with self.browser.open(self.url, timeout=20) as response:
            login.feed(response.read().decode())
        assert urlsplit(login.action).netloc == 'sso.alipay.com'
        form = urlencode({'username': account, 'password': EMPLOYEE_PASSWORDS[account], 'credentialId': ''}).encode()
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

    def act(self, operation, /, expected=200, **kwargs):
        return self.call('actions/' + operation, kwargs, expected)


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
    operator.act('freeze', account='yu', reason='交易风控复核')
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


def check_login():
    user = Session('lin')
    assert user.state()['actor'] == 'lin'
    user.call('logout', {})
    user.call('state', expected=401)
    user.call('session', {'account': 'lin'}, 401)
    user.call('session', {'account': 'lin', 'password': ACCOUNTS['yu']['password']}, 401)
    user.call('session', {'account': 'tea', 'password': ACCOUNTS['tea']['password']}, 401)
    user.call('state', expected=401)
    print('PASS: native login, logout, password validation and separate sites', flush=True)


def office_workflow(manager, finance, employee, buyer, ticket, sale):
    def state(session):
        return session.call('office-state')

    def create(session, kind, owner, details):
        return session.act('office/create', title='内部流程验收', kind=kind,
                           assignee=owner, details=details)['id']

    def advance(session, task, status, step):
        session.act('office/advance', id=task, step=step, status=status, note='内部验收')

    dashboard = state(manager)
    assert {'release', 'article', 'request', 'catalog'} <= {row['kind'] for row in dashboard['tasks']}
    assert 'checks' not in state(employee)
    deadline = monotonic() + 70
    while True:
        checks = {row['service']: row['status'] for row in state(manager)['checks']}
        if checks.keys() == dashboard['options']['service'].keys() and set(checks.values()) == {'在线'}:
            break
        assert monotonic() < deadline, checks
        sleep(3)
    print('PASS: initial tasks and live application status in both data centers', flush=True)

    release = create(manager, 'release', 'emp0001', {
        '应用': '商家目录', '需求编号': 'SHOP-TEST', '代码仓库': 'merchant/catalog',
        '提交版本': str(uuid4())[:8], '变更说明': '更新目录查询与回退说明'})
    for status, step in [('待评审', '同意'), ('待构建', '记录构建'), ('待测试', '测试通过'),
                         ('待发布', '发布'), ('已发布', '回退')]:
        advance(manager, release, status, step)
    asset = create(employee, 'asset', 'emp0001', {'资产编号': str(uuid4())[:8], '设备': '办公电脑'})
    advance(manager, asset, '待发放', '发放')
    repair = create(employee, 'request', 'emp0001', {'类型': '故障报修', '说明': '办公电脑外接显示器无法显示'})
    advance(manager, repair, '已受理', '确认')
    advance(manager, repair, '办理中', '办结')
    advance(manager, asset, '使用中', '归还')
    records = {row['id']: row['status'] for row in state(manager)['tasks']}
    assert (records[release], records[asset], records[repair]) == ('已回退', '已归还', '已办结')
    print('PASS: simulated release and rollback, asset handover, repair and return', flush=True)

    message = employee.act('office/send', recipient='emp0001', subject='接入进度', body='请确认接入时间')
    assert any(item['id'] == message['id'] for item in state(manager)['mail'])
    assert not any(item['id'] == message['id'] for item in state(finance)['mail'])
    manager.act('office/read', **message)
    start = datetime.utcnow() + timedelta(days=1, hours=8)
    invite = manager.act('office/invite', guest='emp0002', subject='应用评审', location='远程会议室',
                         starts=start.isoformat(timespec='minutes'),
                         ends=(start + timedelta(minutes=30)).isoformat(timespec='minutes'))
    employee.act('office/respond', result='已接受', **invite)
    assert any(m['id'] == invite['id'] and m['response'] == '已接受' for m in state(manager)['meetings'])
    manager.act('office/respond', result='已取消', **invite)
    grant = create(employee, 'access', 'emp0001', {'申请权限': '运营统计', '事由': '报表验收'})
    assert 'reports' not in state(employee)
    advance(manager, grant, '待审批', '批准')
    assert 'reports' in state(employee)
    advance(manager, grant, '生效', '撤销')
    assert 'reports' not in state(employee)
    manager.act('office/assign', id=ticket, agent='emp0002', category='交易争议', note='请核对流水')
    assert any(r['id'] == ticket and r['agent'] == 'emp0002' for r in state(employee)['tickets'])
    print('PASS: private mail, meeting responses, role grant/revocation and support assignment', flush=True)
    campaign = create(manager, 'campaign', 'emp0001', {'类型': '积分', '发放总量': 3, '活动规则': '每个会员账户限领一次'})
    advance(manager, campaign, '草稿', '发布')
    award = create(manager, 'award', 'emp0001', {'活动': str(campaign), '客户': 'lin', '份数': 3})
    advance(manager, award, '已发放', '核销')
    assert any(r['id'] == award and r['status'] == '已使用' for r in state(finance)['reports']['marketing'])
    advance(manager, campaign, '已发布', '下架')
    assert manager.act('office/sandbox')['stores'] == buyer.state()['shops']
    print('PASS: campaign issuance, redemption, reports and sandbox', flush=True)
    service = create(manager, 'catalog', 'emp0001',
                     {'机构': '云城交通', '分类': '交通出行', '授权事项': '查询乘车记录'})
    advance(manager, service, '草稿', '发布')
    agreement = create(finance, 'account', 'emp0003',
                       {'客户': 'yu', '机构': '云城交通', '类型': '第三方授权', '业务编号': 'BUS-001'})
    advance(finance, agreement, '待审批', '批准')
    order = create(employee, 'external', 'emp0002',
                   {'服务': str(service), '客户': 'yu', '授权单号': 'BUS-001', '办理事项': '行程查询'})
    advance(employee, order, '已受理', '确认')
    advance(employee, order, '办理中', '办结')
    advance(finance, agreement, '生效', '撤销')
    advance(manager, service, '已发布', '下架')
    assert str(service) not in state(employee)['options']['catalog']
    assert any(r['id'] == order and r['status'] == '已办结' for r in state(employee)['tasks'])
    print('PASS: partner catalog, service orders and delisting', flush=True)
    before = buyer.state()['balance']
    for direction, delta in [('充值', 100), ('提现', 0)]:
        task = create(finance, 'cash', 'emp0003', {'账户': 'lin', '方向': direction, '金额': 100})
        advance(finance, task, '待复核', '入账')
        assert buyer.state()['balance'] == before + delta
    split = create(finance, 'split', 'emp0003', {'原交易': sale, '收款方': 'yu', '金额': 100})
    advance(finance, split, '待复核', '入账')
    assert not finance.act('reconcile')['differences']
    rows = state(finance)['reports']['transactions']
    assert any(p['kind'] == 'split' and p['original'] == sale and p['batch'] and
               p['receipt'] == 'committed' for p in rows)
    print('PASS: native clearing, deposit, withdrawal, split and ledger receipts', flush=True)


def main():
    check_login()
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
    office_workflow(operator, finance, support, buyer, case['ticket'], paid['id'])
    support.act('support', ticket=case['ticket'], reply='退款已入账')
    assert any(row['id']==case['ticket'] and row['reply']=='退款已入账' for row in buyer.state()['cases'])
    print('PASS: GLPI customer service and wallet reply', flush=True)
    deadline = monotonic() + 35
    while not any(event['reference'] == paid['id'] and event['message'] for event in finance.state()['events']):
        assert monotonic() < deadline, 'No payment notification in Zulip'
        sleep(2)
    print('PASS: Zulip notification', paid['id'])


def check_hosts():
    for host, target in (('ops', '10.164.20.121'), ('sso', '10.164.20.70'),
                         ('wallet', '10.164.10.11'), ('www', '10.164.10.10'),
                         ('erp', '10.164.20.60')):
        if socket.gethostbyname(host + '.alipay.com') != target:
            raise SystemExit('Run this test only inside the H98 office network')


if __name__ == '__main__':
    EMPLOYEE_PASSWORDS.update(json.loads(sys.stdin.readline()))
    check_hosts()
    ACCOUNTS.update(json.load(sys.stdin))
    main()
