"""Employee workspace, using a local ledger double and no network."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    from operations import Operations, Problem, Unavailable
    from intranet import Intranet


ALICE, BOB, CAROL = 'emp0001', 'emp0002', 'emp0003'


class OfficeTest(unittest.TestCase):
    def setUp(self):
        root = ROOT / 'examples/H98_virtual_company'
        cfg = json.loads((root / 'commerce.json').read_text())
        cfg.update(employees=json.loads((root / 'company.json').read_text())['employees'],
                   services={'门户': {'owner': ALICE}, '商家目录': {'owner': ALICE}}, ledger='http://unused.invalid',
                   wallets={w['key']: w for w in cfg['wallets']})
        self.ops = Operations(cfg, ':memory:')
        self.addCleanup(self.ops.db.close)
        self.ops.peers = Mock()
        self.ops.ledger = Mock()
        self.ops.ledger.balance.return_value = 100000
        self.ops.ledger.receipt.return_value = 'missing'
        self.ops.ledger.send.return_value = 'committed'
        self.office = Intranet(self.ops)
        self.do = self.office.operate

    def create(self, actor, kind, details, assignee=None):
        return self.do(actor, 'create', dict(kind=kind, title='测试', details=details,
                                             assignee=assignee or actor))['id']

    def step(self, actor, tid, step):
        state = self.ops.one('SELECT status FROM tasks WHERE id=?', tid)['status']
        self.do(actor, 'advance', dict(id=tid, status=state, step=step, note='测试结果'))

    def test_initial_records_survive_restart(self):
        tasks = self.ops.cfg['starter_tasks']
        self.office.seed(tasks)
        task = self.ops.one("SELECT id FROM tasks WHERE kind='release'")
        self.step(ALICE, task['id'], '同意')
        before = self.office.snapshot(ALICE)
        self.assertTrue(before['tasks'])
        restarted = Intranet(self.ops)
        restarted.seed(tasks)
        self.assertEqual(before, restarted.snapshot(ALICE))
        self.assertEqual(len(tasks), self.ops.one('SELECT count(*) n FROM tasks')['n'])

    def test_grant_then_transfer_and_exit(self):
        task = self.create(BOB, 'access', {'申请权限': '应用审核', '事由': '轮岗'}, ALICE)
        with self.assertRaises(Problem):
            self.step(BOB, task, '批准')
        self.step(ALICE, task, '批准')
        self.assertIn('application', self.ops.staff_roles(BOB))
        self.assertIn('version', self.office.snapshot(BOB)['forms'])
        person = self.ops.cfg['employees'][1]
        self.office.sync(dict(person, department='研发'))
        self.assertEqual(self.ops.staff_roles(BOB), [])
        self.assertEqual(self.office.snapshot(BOB)['tasks'][0]['status'], '已撤销')
        self.office.sync(dict(person, active=False))
        with self.assertRaises(Problem):
            self.office.snapshot(BOB)
        self.assertNotIn(BOB, self.office.directory())

    def test_employee_privacy_and_calendar(self):
        mail = self.do(BOB, 'send', dict(subject='工作', recipient=ALICE, body='周报'))
        self.assertNotIn(mail['id'], [r['id'] for r in self.office.snapshot(CAROL)['mail']])
        with self.assertRaises(Problem):
            self.do(CAROL, 'read', mail)
        self.do(ALICE, 'read', mail)
        with self.assertRaises(Problem):
            self.do(BOB, 'send', dict(subject='工作', recipient='not-staff', body='周报'))
        meeting = dict(subject='评审', starts='2030-01-01T09:00', ends='2030-01-01T10:00',
                       location='1A', guest=ALICE)
        row = self.do(BOB, 'invite', meeting)
        with self.assertRaises(Problem):
            self.do(CAROL, 'invite', meeting)
        with self.assertRaises(Problem):
            self.do(CAROL, 'respond', dict(row, result='已接受'))
        self.do(ALICE, 'respond', dict(row, result='已接受'))
        self.assertEqual(self.office.snapshot(BOB)['meetings'][0]['response'], '已接受')
        self.do(BOB, 'respond', dict(row, result='已取消'))

    def test_marketing_and_partner(self):
        with self.assertRaises(Problem):
            self.create(BOB, 'campaign', {'类型': '积分','发放总量': 2, '活动规则': '测试'})
        campaign = self.create(ALICE, 'campaign', {'类型': '积分','发放总量': 2, '活动规则': '测试'})
        award = {'活动': str(campaign), '客户': 'lin', '份数': 2}
        with self.assertRaises(Problem):
            self.create(ALICE, 'award', award)
        self.step(ALICE, campaign, '发布')
        credit = self.create(ALICE, 'award', award)
        with self.assertRaises(Problem):
            self.create(ALICE, 'award', award)
        self.step(ALICE, credit, '核销')
        self.step(ALICE, credit, '退还')
        service = self.create(ALICE, 'catalog', {'机构': '仿真合作方', '分类': '医疗', '授权事项': '挂号'})
        self.step(ALICE, service, '发布')
        item = {'服务': str(service), '客户': 'yu', '授权单号': '01', '办理事项': '挂号'}
        with self.assertRaises(Problem):
            self.create(BOB, 'external', item)
        agreement = self.create(CAROL, 'account', {'客户': 'yu', '机构': '仿真合作方',
                                                   '类型': '第三方授权', '业务编号': '01'})
        self.step(CAROL, agreement, '批准')
        with self.assertRaises(Problem):
            self.create(BOB, 'external', dict(item, 客户='lin'))
        order = self.create(BOB, 'external', item)
        self.step(BOB, order, '确认')
        self.step(BOB, order, '办结')
        pending = self.create(BOB, 'external', item)
        self.step(CAROL, agreement, '撤销')
        with self.assertRaises(Problem):
            self.step(BOB, pending, '确认')
        self.step(BOB, pending, '拒绝')
        self.assertNotIn('reports', self.office.snapshot(BOB))
        self.assertEqual(len(self.office.snapshot(CAROL)['reports']['marketing']), 1)

    def test_dispute_and_recovery(self):
        self.ops.peers.ticket.return_value = 123
        self.ops.public('yu', 'case', {'message':'咨询'})
        self.do(ALICE, 'assign', dict(id=123, agent=BOB, category='投诉', note='转交'))
        with self.assertRaises(Problem):
            self.ops.employee(ALICE, 'support', dict(ticket=123,reply='回复'))
        self.ops.employee(BOB, 'support', dict(ticket=123,reply='回复'))
        self.assertEqual(self.office.reports()['cases'][0]['status'], '已结案')
        task = self.create(ALICE, 'appeal', {'账户': 'lin', '事由': '测试'})
        self.step(ALICE, task, '挂失')
        self.assertTrue(self.ops.snapshot('lin', False)['frozen'])
        with self.assertRaises(Problem):
            self.ops.employee(ALICE, 'unfreeze', {'account': 'lin'})
        self.step(ALICE, task, '受理申诉')
        self.step(ALICE, task, '恢复')
        self.assertFalse(self.ops.snapshot('lin', False)['frozen'])

    def test_settlement_replay_and_limits(self):
        order = self.ops.public('lin','pay',dict(id=str(uuid4()),payee='tea',amount=3000,description='测试'))
        item = {'原交易': order['id'], '收款方': 'yu', '金额': 1100}
        split = self.create(CAROL, 'split', item)
        with self.assertRaises(Problem):
            self.ops.public('lin','refund',dict(id=str(uuid4()), original=order['id'], amount=2500, description='退款'))
        self.ops.ledger.send.side_effect = Unavailable()
        with self.assertRaises(Unavailable):
            self.step(CAROL, split, '入账')
        with self.assertRaises(Problem):
            self.ops.public('tea', 'retry', {'id': self.ops.one('SELECT payment FROM postings')['payment']})
        self.ops.ledger.receipt.return_value = 'committed'
        self.step(CAROL, split, '核对回执')
        self.assertEqual(self.ops.ledger.send.call_count, 2)
        with self.assertRaises(Problem):
            self.step(CAROL, split, '入账')
        with self.assertRaises(Problem):
            self.create(CAROL, 'split', dict(item, 金额=1901))
        self.assertEqual(len(self.office.reports()['transactions']), 2)
        with self.assertRaises(Problem):
            self.ops.public('lin','pay',dict(id=str(uuid4()),payee='clearing',amount=100,description='测试'))
        self.assertNotIn('clearing', self.ops.snapshot('lin',False)['names'])

    def test_release_incident_and_asset(self):
        release = self.create(ALICE, 'release', {'需求编号': 'P1', '代码仓库': 'shop', '提交版本': '123',
                                               '应用': '门户', '变更说明': '测试'})
        with self.assertRaises(Problem):
            self.step(ALICE, release, '发布')
        for step in ('同意', '记录构建', '测试通过', '发布', '回退'):
            self.step(ALICE, release, step)
        grant = self.create(BOB, 'access', {'申请权限': '研发与运维', '事由': '轮值'}, ALICE)
        self.step(ALICE, grant, '批准')
        duty = {'应用': '门户', '开始时间': '2020-01-01T09:00', '结束时间': '2099-01-01T09:00'}
        shift = self.create(ALICE, 'duty', duty, BOB)
        with self.assertRaises(Problem):
            self.create(ALICE, 'duty', duty)
        self.office.observe('门户', True)
        self.office.observe('门户', False)
        self.office.observe('门户', False)
        incidents = [t for t in self.office.snapshot(ALICE)['tasks'] if t['kind']=='incident']
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]['assignee'], BOB)
        self.step(BOB, shift, '交班')
        for step in ('接单', '恢复', '复盘归档'):
            self.step(BOB, incidents[0]['id'], step)
        asset = {'资产编号': 'A1', '设备': '电脑'}
        request = self.create(BOB, 'asset', asset, ALICE)
        self.step(ALICE, request, '发放')
        with self.assertRaises(Problem):
            self.create(BOB, 'asset', asset, ALICE)
        self.step(ALICE, request, '归还')

    def test_finance_and_partner_history(self):
        sale = self.ops.public('lin', 'pay', dict(id=str(uuid4()), payee='tea', amount=300, description='茶'))
        details = {'原交易': sale['id'], '发票抬头': '仿真客户', '金额': 300}
        invoice = self.create(CAROL, 'invoice', details)
        self.step(CAROL, invoice, '开具')
        with self.assertRaises(Problem):
            self.create(CAROL, 'invoice', details)
        self.step(CAROL, invoice, '冲红')
        self.create(CAROL, 'invoice', details)
        book = self.create(CAROL, 'shared', {'账本': '聚餐', '成员': 'lin', '方向': '支出', '金额': 300})
        self.step(CAROL, book, '登记')
        record = {'主体': 'provider', '门店': 'tea', '资质编号': 'A', '合同编号': 'B',
                  '店员': '店长', '委托事项': '对账'}
        first = self.create(ALICE, 'partner', record)
        self.step(ALICE, first, '批准')
        second = self.create(ALICE, 'partner', dict(record, 合同编号='C'))
        self.step(ALICE, second, '批准')
        self.assertEqual(self.ops.one('SELECT status FROM tasks WHERE id=?', first)['status'], '已替换')
        self.step(ALICE, second, '撤销')
        self.assertFalse(self.ops.snapshot('provider', False)['stores'])

    def test_catalog_publication(self):
        version = self.create(ALICE, 'version', {'门店': 'tea', '开发者': '团队', '版本': '1.1', '申请能力': '门店目录'})
        self.step(ALICE, version, '通过')
        self.step(ALICE, version, '发布')
        self.assertEqual(self.do(ALICE, 'sandbox', {})['stores'], self.ops.catalog())
        self.step(ALICE, version, '下架')
        self.assertEqual(self.ops.catalog(), [])
        with self.assertRaises(Problem):
            self.do(BOB, 'sandbox', {})
