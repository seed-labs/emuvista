"""Additional public business checks, executed only by check_demo inside H98."""

from datetime import date, timedelta
import json
import sys
from time import monotonic, sleep
from urllib.parse import quote
from uuid import uuid4

from commerce_workflow import ACCOUNTS, Session, check_hosts
from leave_workflow import Employee


def model_workflow():
    guest, other = Session(None), Session(None)
    for scene, prompt in [('models', '请概括：茶铺下午三点开始营业。'), ('help', '怎么查退款？')]:
        assert guest.call(scene)['history'] == []
        turn = guest.call(scene, {'prompt': prompt})['history'][0]
        assert turn['answer'] and turn['tokens'] > 0 and turn['prompt'] == prompt
        assert guest.call(scene)['history'] == [turn]
        assert not other.call(scene)['history']
        print('PASS: local model, history and visitor isolation', scene, turn['tokens'], flush=True)
    buyer = Session('lin')
    before = buyer.state()['balance']
    turn = buyer.act('assistant', prompt='如何转账？')['history'][0]
    assert turn['answer'] and turn['tokens'] > 0
    after = buyer.state()
    assert after['assistant']['history'][0] == turn and after['balance'] == before
    assert not any(t['id'] == turn['id'] for t in Session('yu').state()['assistant']['history'])
    print('PASS: wallet assistant, account isolation and unchanged balance', turn['tokens'], flush=True)


def public_workflow():
    buyer, peer, shop = Session('lin'), Session('yu'), Session('tea')
    manager, finance = Session('EMP0001'), Session('EMP0003')
    fresh = str(uuid4())[:8]

    def advance(person, tid, step):
        task = next(t for t in person.call('office-state')['tasks'] if t['id'] == tid)
        person.act('office/advance', id=tid, step=step, status=task['status'], note='对外业务验收')

    def apply(person, kind, **values):
        return person.act('request', kind=kind, id=str(uuid4()), **values)['id']

    def life(person, action, **values):
        return person.act('life', id=str(uuid4()), action=action, **values).get('id')

    def product(action):
        item = next(
            i for rows in buyer.state()['life']['catalog'].values() for a, i, _ in rows if a == action
        )
        return life(buyer, action, item=item)

    def bank(action, **values):
        return buyer.act('bank', id=str(uuid4()), action=action, **values)

    def balance():
        return buyer.state()['balance'], peer.state()['balance'], shop.state()['balance']

    def grant(category, institution):
        active = next(
            (
                r
                for r in buyer.state()['requests']
                if r['kind'] == 'account'
                and r['details']['类型'] == category
                and r['details']['机构'] == institution
                and r['status'] in ('待审批', '生效')
            ),
            None,
        )
        if not active or active['status'] == '待审批':
            tid = (
                active['id']
                if active
                else apply(buyer, 'account', category=category, institution=institution)
            )
            advance(manager, tid, '批准')

    applicant = Session(None)
    jobs = applicant.call('jobs')
    job = jobs['openings'][0]['name']
    payload = dict(opening=job, profile=next(iter(jobs['profiles'])))
    row = applicant.call('jobs', payload)['applications'][0]
    assert row['opening'] == job
    assert row['applicant'] == applicant.call('jobs', payload)['applications'][0]['applicant']
    assert any(row['applicant'] in letter['body'] for letter in finance.call('office-state')['mail'])
    assert not Session(None).call('jobs')['applications']
    verify_recruitment(applicant, row, jobs['openings'][0])
    print('PASS: recruitment, HR notice, duplicate handling, interview and offer', flush=True)

    start = balance()
    gift = life(buyer, '发红包', item='yu', amount=100)
    life(peer, '领取红包', parent=gift)
    aa = life(buyer, 'AA收款', item='yu', amount=100)
    life(peer, '支付AA', parent=aa)
    assert balance() == start
    order = product('点餐')
    assert any(r['id'] == order and r['state'] == '待取餐' for r in shop.state()['orders'])
    life(buyer, '取消订单', parent=order)
    assert balance() == start
    ref = product('挂号')
    life(buyer, '门诊缴费', parent=ref)
    life(buyer, '退号', parent=ref)
    buyer.act('life', 409, id=str(uuid4()), action='退号', parent=ref)
    for name in buyer.state()['life']['products']:
        ref = life(buyer, '申购', item=name, amount=1000)
        life(buyer, '赎回', parent=ref)
    assert balance() == start
    print(
        'PASS: gift, AA, merchant cancellation, registration refund, fund redemption and wallet balances',
        flush=True,
    )

    grant('仿真卡关联', buyer.state()['cards'][0])

    def card():
        return next(c['balance'] for c in bank('查询')['cards'] if c['product'] == 'CARD')

    original = card()
    for direction, expected in [('充值', original - 100), ('提现', original)]:
        tid = apply(buyer, 'cash', direction=direction, amount=100)
        advance(finance, tid, '入账')
        assert card() == expected
    assert balance() == start
    loans = bank('借呗', amount=3000, months=3)
    loan = loans['orders'][0]
    assert len(loan['detail']['periods']) == 3 and loan['detail']['balance'] == 3000
    assert buyer.state()['balance'] == start[0] + 3000
    after = bank('还款', amount=3000, original=loan['id'])
    assert next(r for r in after['orders'] if r['id'] == loan['id'])['detail']['balance'] == 0
    assert balance() == start
    print('PASS: Fineract savings, deposit, withdrawal, loan and repayment across both ledgers', flush=True)

    def household(person):
        return next(r for r in person.state()['life']['shared'] if r['owner'] == 'lin')

    if 'yu' not in buyer.state()['life']['members']:
        life(buyer, '偏好', category='小荷包', item='yu')
    before = balance()
    pocket = household(buyer)['balance']
    life(peer, '存入小荷包', item='lin', amount=100)
    assert household(buyer)['balance'] == pocket + 100
    life(buyer, '小荷包支出', item='lin', amount=100)
    assert household(peer)['balance'] == pocket
    assert balance() == (before[0], before[1] - 100, before[2] + 100)

    data = buyer.state()
    member = next(row for row in data['offers'] if row['details']['类型'] == '会员卡')
    if not any(a['campaignId'] == member['id'] for a in data['awards']):
        apply(buyer, 'award', product=member['id'])
    assert any(a['campaignId'] == member['id'] for a in buyer.state()['awards'])
    for category, item in [('收藏', 'tea'), ('关注', '云城生活号')]:
        life(buyer, '偏好', category=category, item=item)
        life(buyer, '偏好', category=category, item=item)
    assert any(row['details']['栏目'] == '生活号' for row in buyer.state()['articles'])
    print('PASS: shared pocket balances, member card and subscription preferences', flush=True)

    announcement = manager.act(
        'office/create',
        title='公告验收' + fresh,
        kind='article',
        assignee='emp0001',
        details={'栏目': '公告', '正文': '演示门店活动'},
    )['id']
    for step, visible in [('发布', True), ('下架', False)]:
        advance(manager, announcement, step)
        assert (
            any(r['title'] == '公告验收' + fresh for r in applicant.call('articles')['articles']) == visible
        )
    print('PASS: public announcement publication and removal', flush=True)

    sid = shop.act('platform/register', store='tea', category='第三方应用', name='点单验收' + fresh)['id']
    args = dict(store='tea', app=sid)
    shop.act('platform/capability', capability='门店目录', **args)
    assert shop.act('platform/trial', **args)['result'] == buyer.state()['shops']
    tid = shop.act('platform/submit', version='1.0', **args)['id']
    for step in ('通过', '发布', '下架'):
        advance(manager, tid, step)
    apps = shop.state()['merchants'][0]['apps']
    assert next(a for a in apps if a['id'] == sid)['versions'][0]['status'] == '已下架'
    print(
        'PASS: third-party application, capability, sandbox trial, review, publication and removal',
        flush=True,
    )

    code = buyer.act('code', operation='出码')['code']
    shop.act('code', operation='收款', code=code, amount=1080)
    before = balance()
    peer.act('code', 403, operation='付款', code=code)
    assert balance() == before
    sale = buyer.act('code', operation='付款', code=code)
    assert balance() == (before[0] - 1080, before[1], before[2] + 1080)
    invoice = apply(buyer, 'invoice', original=sale['id'], amount=1080)
    advance(finance, invoice, '开具')
    fee = apply(shop, 'fee', original=sale['id'])
    advance(finance, fee, '扣费并开票')
    assert shop.state()['requests'][0]['status'] == '已开票'
    assert buyer.state()['requests'][0]['status'] == '已开票'
    split = apply(shop, 'split', original=sale['id'], recipient='yu', amount=80)
    advance(finance, split, '入账')
    assert peer.state()['balance'] == before[1] + 80
    print('PASS: cashier confirmation, invoice, fee settlement and split', flush=True)

    provider = Session('provider')
    if not provider.state()['qualified']:
        admission = provider.act('platform/join')['id']
        advance(manager, admission, '批准')
    if shop.state()['stores'][0]['provider']:
        shop.act('revoke')
    shop.act('grant', scopes=['维护门店', '营销活动', '应用管理'])
    details = dict(store='tea', branch='湖畔茶铺总店', clerk='店长', channel='门店与线上')
    provider.act('platform/outlet', **details)
    assert shop.state()['merchants'][0]['outlet']['clerk'] == '店长'
    campaign = provider.act('platform/coupon', store='tea', amount=200, quantity=5, title='试营业券' + fresh)[
        'id'
    ]
    advance(manager, campaign, '发布')
    award = apply(buyer, 'award', product=str(campaign))
    before = balance()
    points = buyer.state()['total']
    sale = buyer.act(
        'checkout',
        payee='tea',
        id=str(uuid4()),
        method='碰一下',
        amount=3200,
        award=award,
        description='会员消费',
    )
    assert sale['amount'] == 3000 and buyer.state()['total'] == points + 30
    ref = buyer.act('refund', original=sale['id'], id=str(uuid4()), amount=3000, description='全退')
    shop.act('aftersale', id=ref['id'], approve=True)
    assert next(a for a in buyer.state()['awards'] if a['id'] == award)['status'] == '已发放'
    assert buyer.state()['total'] == points and balance() == before
    shop.act('revoke')
    provider.act('platform/outlet', 403, **details)
    assert not provider.state()['merchants']
    print('PASS: provider delegation, coupon, payment, full reversal, points and revoked access', flush=True)

    for action in ('水费', '电费', '燃气费'):
        if action not in buyer.state()['life']['bills']:
            product(action)
        item = next(
            i for rows in buyer.state()['life']['catalog'].values() for a, i, _ in rows if a == action
        )
        buyer.act('life', 409, id=str(uuid4()), action=action, item=item)
    for action in ('停车缴费', '话费充值', '境外商户付款'):
        product(action)
    for action in ('到店预约', '政务预约'):
        life(buyer, '取消订单', parent=product(action))
    if not any(p['category'] == '乘车码' for p in buyer.state()['life']['preferences']):
        life(buyer, '偏好', category='乘车码', item='云城公交')
    life(buyer, '领取能量', parent=product('公交乘车'))
    life(buyer, '公益捐赠', item='沙地植树')
    grant('第三方授权', buyer.state()['credit'])
    life(buyer, '归还', parent=product('免押租借'))
    policy = product('投保')
    claim = life(buyer, '理赔申请', parent=policy)
    task = next(
        t
        for t in manager.call('office-state')['tasks']
        if t['kind'] == 'claim' and t['details']['保单'] == policy
    )
    advance(manager, task['id'], '批准')
    life(buyer, '领取赔款', parent=claim)
    print('PASS: utilities, mobile, transport, cross-border, bookings, energy, credit and claim', flush=True)
    grant('仿真卡关联', buyer.state()['cards'][1])
    bank('境外卡消费', amount=720, shop='tea')
    bank('转账到银行卡', amount=100, recipient='yu')
    bank('信用卡还款', amount=100)
    for action in ('花呗', '小微经营贷款'):
        response = bank(action, months=3, amount=300, shop='tea')['orders'][0]
        if response['task']:
            advance(manager, response['task'], '批准')
            response = buyer.act('bank', id=response['id'], action='继续办理')['orders'][0]
        assert response['detail']['balance'] == 300
        bank('还款', amount=300, original=response['id'])
    print('PASS: foreign card, bank transfer, card payment, instalments and business loan', flush=True)


def verify_recruitment(applicant, row, job):
    hr = Employee('carol@company.com')
    candidate = row['applicant']

    def create(kind, **data):
        return hr.request('/api/resource/' + quote(kind), data)['data']

    skill = 'Customer workflow review'
    round_name = 'Customer workflow interview'
    if not hr.request('/api/resource/Skill?filters=' + quote(json.dumps({'name': skill})))['data']:
        create('Skill', skill_name=skill)
    if not hr.request('/api/resource/Interview%20Round?filters=' + quote(json.dumps({'name': round_name})))[
        'data'
    ]:
        create('Interview Round', round_name=round_name, expected_skill_set=[{'skill': skill}])
    create(
        'Interview',
        job_applicant=candidate,
        job_opening=job['name'],
        designation=job['designation'],
        interview_round=round_name,
        status='Pending',
        scheduled_on=(date.today() + timedelta(days=2)).isoformat(),
        from_time='09:00:00',
        to_time='09:30:00',
    )

    def notified(title):
        return any(title in msg for msg in applicant.call('jobs')['applications'][0]['notices'])

    assert notified('面试通知')
    company = hr.request('/api/resource/Employee/EMP0003')['data']['company']
    offer = create(
        'Job Offer',
        job_applicant=candidate,
        applicant_name=row['profile'],
        designation=job['designation'],
        company=company,
        offer_date=date.today().isoformat(),
        status='Accepted',
    )
    assert not notified('录用通知')
    hr.request('/api/method/frappe.client.submit', {'doc': offer})
    assert notified('录用通知')
    if '--onboard' in sys.argv:
        onboard(hr, create, row, job, company, offer)


def onboard(hr, create, row, job, company, offer):
    def get(kind, name):
        return hr.request('/api/resource/' + quote(kind) + '/' + quote(name, safe=''))['data']

    day = date.today().isoformat()
    department = get('Employee', 'EMP0001')['department']
    draft = create(
        'Employee Onboarding',
        job_applicant=row['applicant'],
        job_offer=offer['name'],
        employee_name=row['profile'],
        date_of_joining=day,
        boarding_begins_on=day,
        holiday_list='Company Holidays ' + str(date.today().year),
        company=company,
        department=department,
        designation=job['designation'],
        activities=[
            {
                'activity_name': '核对仿真档案',
                'required_for_employee_creation': 1,
                'user': 'alice@company.com',
                'duration': 1,
            }
        ],
    )
    onboarding = hr.request('/api/method/frappe.client.submit', {'doc': draft})['message']
    task = get('Employee Onboarding', onboarding['name'])['activities'][0]['task']
    alice = Employee('alice@company.com')
    alice.request(
        '/api/method/frappe.client.set_value',
        dict(doctype='Task', name=task, fieldname='status', value='Completed'),
    )
    employee = hr.request(
        '/api/method/hrms.hr.doctype.employee_onboarding.employee_onboarding.make_employee',
        dict(source_name=onboarding['name']),
    )['message']
    account = 'EMP' + str(uuid4().int % 800000 + 100000)
    email = account.lower() + '@company.com'
    employee.update(
        employee_number=account,
        first_name=row['profile'][1:],
        last_name=row['profile'][0],
        gender='Female',
        date_of_birth='1999-06-21',
        status='Active',
        company=company,
        company_email=email,
        prefered_contact_email='Company Email',
        reports_to='EMP0001',
        department=department,
    )
    hr.request('/api/resource/Employee', employee)
    assert get('Employee Onboarding', onboarding['name'])['employee'] == account
    admin = Employee('Administrator', 'ERPAdminDemo123!')
    admin.request(
        '/api/method/erpnext.setup.doctype.employee.employee.create_user', dict(employee=account, email=email)
    )
    manager = Session('EMP0001')
    deadline = monotonic() + 130
    while account.lower() not in manager.call('office-state')['directory']:
        assert monotonic() < deadline, 'Employee missing from directory'
        sleep(4)
    print('PASS: HR onboarding, project task, employee creation and directory sync', account, flush=True)


if __name__ == '__main__':
    check_hosts()
    ACCOUNTS.update(json.load(sys.stdin))
    if '--public' in sys.argv:
        public_workflow()
    if '--models' in sys.argv:
        model_workflow()
