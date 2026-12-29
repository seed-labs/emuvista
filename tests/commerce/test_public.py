"""H98 customer/employee boundaries, using the same forms as the real workspace."""

from contextlib import nullcontext
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    import assistant_service
    from integrations import Unavailable
    from operations import Operations, Problem
    from intranet import Intranet
    from visitors import dispatch


class PublicTest(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'examples/H98_virtual_company'
        cfg = json.loads((folder / 'commerce.json').read_text())
        cfg.update(
            employees=json.loads((folder / 'company.json').read_text())['employees'],
            services={},
            ledger='http://unused.invalid',
            recruiters=['emp0003'],
            wallets={w['key']: w for w in cfg['wallets']},
        )
        self.ops = Operations(cfg, ':memory:')
        self.addCleanup(self.ops.db.close)
        self.ops.peers = Mock()
        self.ops.ledger = Mock()
        self.ops.ledger.balance.return_value = 100000
        self.ops.ledger.receipt.return_value = 'missing'
        self.ops.ledger.send.return_value = 'committed'
        self.office = Intranet(self.ops)

    def submit(self, actor, kind, **details):
        return self.ops.public(actor, 'request', dict(id=str(uuid4()), kind=kind, **details))['id']

    def step(self, tid, step):
        row = self.ops.one('SELECT * FROM tasks WHERE id=?', tid)
        self.office.operate(
            row['assignee'], 'advance', dict(id=tid, status=row['status'], step=step, note='内部意见')
        )

    def view(self, actor):
        return self.ops.snapshot(actor, False)['requests']

    def test_hrms_is_authoritative(self):
        rows = {
            'Job Opening': [{'name': 'JOB-1', 'job_title': '开发', 'designation': '研发'}],
            'Job Applicant': [],
            'Interview': [],
            'Job Offer': [],
        }

        def hr(kind, filters=None, fields=None, create=None):
            if create:
                self.assertEqual(create['job_title'], 'JOB-1')
                self.assertTrue(create['email_id'].endswith('@recruit.test'))
                rows[kind].append(dict(name='A', status='Open'))
                return rows[kind][0]
            if kind == 'Job Opening':
                self.assertEqual(filters, {'status': 'Open', 'publish': 1})
            if kind == 'Job Offer':
                self.assertEqual(filters['docstatus'], 1)
            return rows[kind]

        self.ops.peers.frappe.side_effect = lambda: nullcontext(hr)
        body = dict(opening='JOB-1', profile='方晓')
        for _ in range(2):
            board = dispatch(self.ops, 'first', '/jobs', body)
            self.assertEqual(len(board['applications']), 1)
        self.assertEqual(len(self.office.snapshot('emp0003')['mail']), 2)
        self.assertFalse(dispatch(self.ops, 'second', '/jobs', None)['applications'])
        rows['Interview'].append(
            dict(
                job_applicant='A',
                scheduled_on='2026-12-18',
                from_time='08:30',
                to_time='09:30',
                status='Pending',
            )
        )
        rows['Job Offer'].append(dict(job_applicant='A', offer_date='2026-12-19', status='Accepted'))
        rows['Job Opening'].clear()
        board = dispatch(self.ops, 'first', '/jobs', None)
        self.assertFalse(board['openings'])
        self.assertEqual(len(board['applications'][0]['notices']), 2)
        with self.assertRaises(Problem):
            dispatch(self.ops, 'second', '/jobs', body)

    def test_bind_cash_replay_and_revoke(self):
        deposit = dict(kind='cash', id=str(uuid4()), amount=1200, direction='充值')
        with self.assertRaises(Problem):
            self.ops.public('lin', 'request', deposit)
        card = self.submit(
            'lin',
            'account',
            category='银行卡关联',
            institution=self.office.intake.snapshot('lin')['cards'][0],
        )
        self.step(card, '批准')
        req = self.ops.public('lin', 'request', deposit)
        self.assertEqual(req, self.ops.public('lin', 'request', deposit))
        self.assertFalse(self.view('yu'))
        self.step(req['id'], '入账')
        payment = self.ops.payment(self.view('lin')[0]['payment'])
        self.assertEqual((payment['payer'], payment['payee'], payment['status']), ('clearing', 'lin', 'paid'))
        with self.assertRaises(Problem):
            self.ops.public('yu', 'change', dict(task=card))
        self.ops.public('lin', 'change', dict(task=card))
        with self.assertRaises(Problem):
            self.ops.public('lin', 'request', dict(deposit, id=str(uuid4())))

    def test_existing_card_and_mandate_survive_label_change(self):
        card = self.office.intake.snapshot('lin')['cards'][0]
        binding = self.submit('lin', 'account', category='银行卡关联', institution=card)
        mandate = self.submit('lin', 'account', category='扣款协议', institution='云城水务')
        for task in (binding, mandate):
            self.step(task, '批准')
        db = self.ops.db
        db.execute("UPDATE tasks SET details=json_set(details,'$.类型','仿真卡关联') WHERE id=?", (binding,))
        db.execute("UPDATE tasks SET details=json_set(details,'$.机构','云城水务（仿真）') WHERE id=?", (mandate,))
        db.execute('DELETE FROM office_initialization WHERE version=2')

        for _ in range(2):
            office = Intranet(self.ops)
            self.assertTrue(office.intake.active('lin', '银行卡关联', card))
            self.assertTrue(office.intake.active('lin', '扣款协议', '云城水务'))
            self.assertEqual({r['id'] for r in office.intake.rows('lin')}, {binding, mandate})

    def test_freeze_and_appeal(self):
        tid = self.submit('lin', 'appeal')
        self.step(tid, '挂失')
        self.assertTrue(self.ops.snapshot('lin', False)['frozen'])
        self.ops.public('lin', 'change', dict(task=tid))
        self.step(tid, '恢复')
        self.assertFalse(self.ops.snapshot('lin', False)['frozen'])
        self.assertNotIn('内部意见', str(self.view('lin')))

    def test_cash_approval_rechecks_card_and_available_balance(self):
        bank = self.office.bank
        bank.config = {'enabled': True}
        card = self.submit(
            'lin', 'account', category='银行卡关联', institution=self.office.intake.snapshot('lin')['cards'][0]
        )
        self.step(card, '批准')
        tid = self.submit('lin', 'cash', direction='充值', amount=100)
        with patch.object(bank, 'savings', return_value=99), self.assertRaisesRegex(Problem, '余额不足'):
            self.step(tid, '入账')
        self.ops.public('lin', 'change', dict(task=card))
        with self.assertRaisesRegex(Problem, '已撤销'):
            self.step(tid, '入账')
        self.step(tid, '退回')
        self.ops.ledger.send.assert_not_called()

    def test_bank_retries_skip_completed_steps(self):
        bank = self.office.bank
        with patch.object(bank, 'api', return_value={'resourceId': 14}) as api:
            for _ in range(2):
                self.assertEqual(bank.once('order', 'apply', '/loans', {}), 14)
            api.assert_called_once()
            bank.once('order', 'approve', '/loans/14?command=approve', {})
            self.assertNotEqual(api.call_args_list[0].args[-1], api.call_args_list[1].args[-1])

    def test_conversations_have_separate_history_and_no_ledger_actions(self):
        reply = {'choices': [{'message': {'content': '请从钱包确认'}}], 'usage': {'total_tokens': 15}}
        def ask(scene, prompt):
            return assistant_service.infer(self.ops, nullcontext(), 'lin', scene, {'prompt': prompt})

        with patch.object(assistant_service, 'urlopen', side_effect=TimeoutError), self.assertRaises(Unavailable):
            ask('help', '查询订单')
        with patch.object(assistant_service, 'urlopen', side_effect=lambda *a, **kw: BytesIO(json.dumps(reply).encode())) as send:
            ask('models', '概括订单')
            turn = ask('wallet', '怎么转账')['history'][0]
            self.assertEqual(turn['tokens'], 15)
            self.assertEqual(len(json.loads(send.call_args.args[0].data)['messages']), 2)
            self.assertEqual(len(ask('wallet', '怎么查账单')['history']), 2)
            self.assertEqual(len(json.loads(send.call_args.args[0].data)['messages']), 4)
        self.assertFalse(assistant_service.history(self.ops, 'lin', 'help')['history'])
        self.assertFalse(assistant_service.history(self.ops, 'yu', 'wallet')['history'])
        self.ops.ledger.send.assert_not_called()

    def test_sale_ownership_and_reserved_split(self):
        sale = self.ops.public(
            'lin', 'pay', dict(id=str(uuid4()), payee='tea', amount=3200, description='茶饮')
        )['id']
        with self.assertRaises(Problem):
            self.submit('yu', 'invoice', original=sale, amount=100)
        tid = self.submit('lin', 'invoice', original=sale, amount=300)
        self.step(tid, '开具')
        self.assertEqual(self.view('lin')[0]['status'], '已开票')
        tid = self.submit('tea', 'split', original=sale, amount=1000, recipient='yu')
        with self.assertRaises(Problem):
            self.ops.public(
                'lin', 'refund', dict(id=str(uuid4()), original=sale, amount=2201, description='退货')
            )
        self.step(tid, '入账')
        self.assertEqual(self.ops.payment(self.view('tea')[0]['payment'])['payee'], 'yu')

    def test_dynamic_articles_only_visible_while_published(self):
        tid = self.office.operate(
            'emp0001',
            'create',
            dict(
                kind='article', assignee='emp0001', title='通知', details={'栏目': '公告', '正文': '测试公告'}
            ),
        )['id']
        self.assertFalse(dispatch(self.ops, 'x', '/articles', None)['articles'])
        self.step(tid, '发布')
        self.assertEqual(dispatch(self.ops, 'x', '/articles', None)['articles'][0]['text'], '测试公告')
        self.step(tid, '下架')
        self.assertFalse(dispatch(self.ops, 'x', '/articles', None)['articles'])

    def platform(self, actor, action, **values):
        return self.ops.public(actor, 'platform/' + action, values)

    def test_provider_delegation_and_live_removal(self):
        partner = self.platform('provider', 'join')['id']
        with self.assertRaises(Problem):
            self.ops.public('tea', 'grant', dict(scopes=['维护门店']))
        self.step(partner, '批准')
        self.ops.public('tea', 'grant', dict(scopes=['维护门店']))
        args = dict(store='tea', branch='东店', channel='仅门店', clerk='张一')
        self.platform('provider', 'outlet', **args)
        with self.assertRaises(Problem):
            self.platform('provider', 'coupon', store='tea', amount=200, title='活动', quantity=10)
        self.ops.public('tea', 'revoke', {})
        with self.assertRaises(Problem):
            self.platform('provider', 'outlet', **args)
        self.assertEqual(self.ops.snapshot('tea', False)['merchants'][0]['outlet']['branch'], '东店')
        self.assertFalse(self.ops.snapshot('provider', False)['merchants'])

    def test_developer_trial_review_publish_and_delist(self):
        ref = self.platform('tea', 'register', store='tea', category='小程序', name='预订茶饮')['id']
        args = dict(store='tea', app=ref)
        self.platform('tea', 'capability', capability='门店目录', **args)
        with self.assertRaises(Problem):
            self.platform('tea', 'submit', version='1.0', **args)
        self.assertEqual(self.platform('tea', 'trial', **args)['result'], self.ops.catalog())
        tid = self.platform('tea', 'submit', version='1.0', **args)['id']
        self.step(tid, '通过')
        self.step(tid, '发布')
        self.assertEqual(self.ops.snapshot('lin', False)['shops'][0]['app'], '预订茶饮')
        self.step(tid, '下架')
        self.assertFalse(self.ops.catalog())
        self.assertEqual(
            self.ops.snapshot('tea', False)['merchants'][0]['apps'][0]['versions'][0]['status'], '已下架'
        )

    def test_campaign_and_public_partner_order(self):
        tid = self.platform('tea', 'coupon', store='tea', amount=200, title='春季活动', quantity=1)['id']
        self.step(tid, '发布')
        self.submit('lin', 'award', product=str(tid))
        with self.assertRaises(Problem):
            self.submit('yu', 'award', product=str(tid))
        service = self.office.operate(
            'emp0001',
            'create',
            dict(
                kind='catalog',
                title='缴费查询',
                assignee='emp0001',
                details={'机构': '水务', '分类': '生活缴费', '授权事项': '查询'},
            ),
        )['id']
        self.step(service, '发布')
        auth = self.submit('lin', 'account', category='第三方授权', institution='水务')
        self.step(auth, '批准')
        tid = self.submit('lin', 'external', product=str(service))
        self.step(tid, '确认')
        self.step(tid, '办结')
        self.assertEqual(self.view('lin')[0]['status'], '已办结')

    def service(self, actor, action, **values):
        return self.ops.public(actor, 'life', dict(id=str(uuid4()), action=action, **values))

    def product(self, action):
        catalog = self.ops.snapshot('lin', False)['life']['catalog']
        item = next(i for rows in catalog.values() for a, i, p in rows if a == action)
        return self.service('lin', action, item=item)['id']

    def test_wallet_family_orders(self):
        gift = self.service('lin', '发红包', item='yu', amount=200)['id']
        with self.assertRaises(Problem):
            self.service('lin', '领取红包', parent=gift)
        self.service('yu', '领取红包', parent=gift)
        with self.assertRaises(Problem):
            self.service('lin', '退回红包', parent=gift)
        aa = self.service('lin', 'AA收款', item='yu', amount=50)['id']
        self.service('yu', '支付AA', parent=aa)
        self.service('lin', '偏好', category='小荷包', item='yu')
        self.service('yu', '存入小荷包', item='lin', amount=400)
        self.service('lin', '小荷包支出', item='lin', amount=100)
        self.assertEqual(self.office.life.pocket('lin'), 300)
        self.service('lin', '偏好', category='小荷包', item='yu')
        with self.assertRaises(Problem):
            self.service('yu', '小荷包支出', item='lin', amount=50)

    def test_health_booking_refunds_only_once(self):
        ref = self.product('挂号')
        self.service('lin', '门诊缴费', parent=ref)
        self.service('lin', '退号', parent=ref)
        with self.assertRaises(Problem):
            self.service('lin', '退号', parent=ref)
        self.assertEqual(self.ops.ledger.send.call_count, 2)
        self.assertEqual(self.office.life.rows('lin')[-1]['state'], '已退号')
        order = self.product('点餐')
        self.assertEqual(self.office.life.rows('tea')[0]['id'], order)
        self.service('lin', '取消订单', parent=order)
        self.assertEqual(self.office.life.rows('tea')[-1]['state'], '已取消')

    def test_bills_credit_travel_and_energy(self):
        for kind in ('水费', '电费', '燃气费'):
            self.product(kind)
            with self.assertRaises(Problem):
                self.product(kind)
        for kind in ('话费充值', '到店预约', '政务预约', '停车缴费', '境外商户付款'):
            self.product(kind)
        with self.assertRaises(Problem):
            self.product('免押租借')
        self.step(
            self.submit('lin', 'account', category='第三方授权', institution='芝麻信用'), '批准'
        )
        self.service('lin', '归还', parent=self.product('免押租借'))
        self.service('lin', '偏好', category='乘车码', item='云城公交')
        ride = self.product('公交乘车')
        self.service('lin', '领取能量', parent=ride)
        self.service('lin', '公益捐赠', item='沙地植树')
        self.assertEqual(self.office.life.energy('lin'), 0)
        with self.assertRaises(Problem):
            self.service('lin', '领取能量', parent=ride)

    def test_insurance_and_fund_settlement(self):
        policy = self.product('投保')
        claim = self.service('lin', '理赔申请', parent=policy)['id']
        with self.assertRaises(Problem):
            self.service('lin', '领取赔款', parent=claim)
        self.step(self.ops.one("SELECT id FROM tasks WHERE kind='claim'")['id'], '批准')
        self.service('lin', '领取赔款', parent=claim)
        self.assertEqual(self.office.life.rows('lin')[-1]['state'], '已赔付')
        for product in self.office.life.snapshot('lin')['products']:
            ref = self.service('lin', '申购', item=product, amount=10000)['id']
            self.service('lin', '赎回', parent=ref)
            with self.assertRaises(Problem):
                self.service('lin', '赎回', parent=ref)

    def test_cashier_award_partial_and_full_refund(self):
        campaign = self.platform('tea', 'coupon', store='tea', amount=200, title='折扣', quantity=3)['id']
        self.step(campaign, '发布')
        award = self.submit('lin', 'award', product=str(campaign))
        args = dict(payee='tea', award=award, method='碰一下', amount=3200, description='茶饮')

        def wallet():
            return self.ops.snapshot('lin', False)

        sale = self.ops.public('lin', 'checkout', dict(args, id=str(uuid4())))
        self.assertEqual(sale['amount'], 3000)
        self.assertEqual(wallet()['total'], 30)
        self.assertEqual(wallet()['awards'][0]['status'], '已使用')
        with self.assertRaises(Problem):
            self.ops.public('lin', 'checkout', dict(args, id=str(uuid4())))
        for refund, points, state in [(2000, 10, '已使用'), (1000, 0, '已发放')]:
            ref = str(uuid4())
            self.ops.public(
                'lin', 'refund', dict(id=ref, original=sale['id'], amount=refund, description='售后')
            )
            self.ops.public('tea', 'aftersale', dict(id=ref, approve=True))
            self.assertEqual(wallet()['total'], points)
            self.assertEqual(wallet()['awards'][0]['status'], state)
        self.ops.public('lin', 'checkout', dict(args, id=str(uuid4())))

    def test_payment_code_is_a_request_not_a_debit(self):
        def code(actor, operation, **values):
            return self.ops.public(actor, 'code', dict(operation=operation, **values))

        token = code('lin', '出码')['code']
        code('tea', '收款', code=token, amount=1080)
        with self.assertRaises(Problem):
            code('yu', '付款', code=token)
        self.ops.ledger.send.assert_not_called()
        self.assertEqual(code('lin', '付款', code=token)['amount'], 1080)
        self.ops.ledger.send.assert_called_once()
        with self.assertRaises(Problem):
            code('lin', '付款', code=token)
