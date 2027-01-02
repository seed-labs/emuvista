"""H98 and E98 use the same business records, internal permissions and local draft queue."""

from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Lock
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from examples.H98_virtual_company.history.install import install_history
from experiments.E98_virtual_company_with_agents.residents import workforce

ROOT = Path(__file__).resolve().parents[2]
COMPANY = ROOT / 'examples/H98_virtual_company'
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    import assistant_service
    import server
    from experiments.E98_virtual_company_with_agents.workforce import Workforce
    from intranet import Intranet
    from operations import Operations, Problem


class HandoverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        base = Path(folder.name)
        for sub in ('company-commerce', 'company-commerce-workspace', 'company-chat/config',
                    'company-helpdesk/config', 'company-projects/config', 'company-erp/config'):
            (base / sub).mkdir(parents=True)
        install_history(base)
        cls.root = base / 'company-commerce'

    def setUp(self):
        self.lock = Lock()
        cfg = json.loads((COMPANY / 'commerce.json').read_text())
        cfg.update(employees=json.loads((COMPANY / 'company.json').read_text())['employees'],
                   services={'商家目录': {}}, secret='staff-test', ledger='http://unused.invalid',
                   wallets={w['key']: w for w in cfg['wallets']})
        self.ops = Operations(cfg, ':memory:')
        self.addCleanup(self.ops.db.close)
        self.ops.peers = Mock()
        self.ops.peers.ticket.return_value = 501
        self.office = Intranet(self.ops)
        self.notes = self.ops.handovers
        self.notes.archive = self.root / 'history.sqlite'

    def employees(self):
        people = workforce(json.loads((COMPANY / 'initial_data/organization/employees.json').read_text()))
        return Workforce(self.ops, people, {p['id']: 'test-' + p['id'] for p in people})

    def get(self, actor='emp0001', query='', resource='handover', staff=True, page=1):
        handler = object.__new__(server.Handler)
        handler.command = 'GET'
        handler.server = Mock(staff=staff)
        handler.path = '/' + resource + '?' + urlencode(dict(q=query, page=page))
        handler.headers = {'Remote-User': actor, 'X-Company-SSO': 'staff-test'}
        handler.reply = lambda value: value
        with patch.multiple(server, service=self.ops, lock=self.lock,
                            __file__=str(self.root / 'server.py'), create=True):
            return handler.dispatch()

    def test_archive_aliases_share_one_record_and_one_model_call(self):
        for term in ('', '竹影鲜果屋', 'GD-9999-999'):
            self.get(query=term, resource='history-orders')
        self.assertEqual(0, self.get()['total'])
        for term in ('GD-2610-085', 'KB-025', 'IM-00589', 'DD2610070127'):
            result = self.get(query=term, resource='history-orders')
            self.assertEqual(result['orders'][0]['id'], 'DD2610070127')
            self.assertEqual(self.get(query=term)['total'], 1)
        first, = self.get()['items']
        self.assertEqual(first['phase'], 'pending')
        self.assertIn('48.08', first['summary'])
        self.assertIn('2026-10 订单流水.csv', [r['value'] for r in first['links']])
        advice = '建议先核实账单日期，再核对交易类型。如有差异，请对照当月流水。'
        response = {'usage': {'total_tokens': 101}, 'choices': [{'message': {'content': advice}}]}
        with patch.object(assistant_service, 'urlopen', return_value=BytesIO(json.dumps(response).encode())) as post:
            self.assertTrue(self.notes.generate_one(self.lock, assistant_service.draft))
            self.get(query='KB-025', resource='history-orders')
            self.assertFalse(self.notes.generate_one(self.lock, assistant_service.draft))
        post.assert_called_once()
        payload = json.loads(post.call_args.args[0].data)
        self.assertIn('账单日期', payload['grammar'])
        self.assertNotIn('DD2610070127', str(payload))
        self.assertEqual(self.get('emp0003')['items'][0]['advice'], advice)
        self.assertEqual(self.ops.one('SELECT tokens FROM handovers')['tokens'], 101)
        self.assertEqual(self.get('emp0002')['total'], 0)

    def test_wallet_assignment_and_reply_keep_the_same_source(self):
        team = self.employees()
        self.assertTrue(self.notes.generate_one(self.lock, lambda *args:
                        ('请先查看门店编号，再核对营业日。如有差异，请对照当月流水。', 85)))
        self.ops.public('lin', 'case', {'message': '用户咨询内容只限客服使用'})
        event, = self.ops.pending_notifications()
        self.assertEqual(event['handover'], 'GLPI-501')
        self.ops.db.execute('UPDATE events SET message=811 WHERE id=?', (event['id'],))
        advice = '请先查看咨询内容，再核对工单状态。请留意用户的后续反馈。'

        def generate(messages, grammar):
            self.assertFalse(self.lock.locked())
            self.assertNotIn('用户咨询内容', str(messages))
            with self.lock:
                team.dispatch('cz0018', dict(action='assign', id=501, agent='cz0019', note='接手'))
            return advice, 85

        self.assertTrue(self.notes.generate_one(self.lock, generate))
        self.assertIsNone(self.notes.advice('case', 501))  # assignment superseded the original event
        self.assertEqual(self.get(query='811')['items'][0]['advice'], advice)
        self.assertTrue(self.notes.generate_one(self.lock, lambda *args: (advice, 80)))
        self.assertEqual(team.dispatch('cz0019', {'action': 'desk'})['cases'][0]['reviewTip'], advice)
        team.dispatch('cz0019', dict(action='support', id=501, reply='请查阅原始账单'))
        rows = self.get('emp0002', 'GLPI-501')['items']
        self.assertEqual([r['status'] for r in rows], ['已答复', '已分派', '待分派'])
        self.ops.peers.resolve.assert_called_once_with(501, '请查阅原始账单')
        self.assertEqual(self.get('emp0003', 'GLPI-501')['total'], 0)
        wallet = self.ops.support_view('lin')
        self.assertEqual(wallet['cases'][0]['reply'], '请查阅原始账单')
        self.assertNotIn(advice, str(wallet))
        with self.assertRaises(Problem):
            self.get(staff=False)

    def test_chat_referencing_only_an_order_finds_the_related_ticket(self):
        self.assertEqual(0, self.get('emp0002', 'IM-00024')['total'])
        self.assertEqual([], self.ops.many('SELECT id FROM handovers'))
        self.assertEqual(1, self.get(query='IM-00024')['total'])
        result = self.get(query='IM-00024', resource='history-orders')
        self.assertEqual(result['orders'][0]['id'], 'DD2609120146')
        row, = self.get(query='GD-2609-004')['items']
        self.assertIn({'label': '聊天', 'value': 'IM-00024'}, row['links'])

    def test_ready_advice_notifies_staff_and_archive_cannot_overtake_new_review(self):
        team = self.employees()
        before = team.dispatch('cz0014', {'action': 'pulse'})
        tip = '请先查看门店编号，再核对营业日。如有差异，请对照当月流水。'
        self.assertTrue(self.notes.generate_one(self.lock, lambda *args: (tip, 85)))
        self.assertNotEqual(before, team.dispatch('cz0014', {'action': 'pulse'}))
        orders = team.dispatch('cz0014', {'action': 'desk'})['orders']
        self.assertEqual(orders[0]['reviewTip'], tip)
        order = orders[1]['id']
        team.dispatch('cz0014', dict(action='statement', id=order, note='已复核'))
        self.assertEqual(['已提交抽查', '历史资料'], [r['status'] for r in self.get(query=order)['items']])

    def test_task_scope_retry_and_recovery(self):
        self.office.seed(self.ops.cfg['starter_tasks'][:2])
        self.assertEqual(self.get()['total'], 2)
        self.assertEqual(self.get('emp0002')['total'], 1)
        self.assertEqual(self.get('emp0003')['total'], 1)
        with patch('builtins.print'):
            self.assertFalse(self.notes.generate_one(self.lock, lambda *args: ('审批通过', 8)))
            self.assertFalse(self.notes.generate_one(self.lock, Mock(side_effect=assistant_service.Unavailable())))
        self.assertEqual({r['phase'] for r in self.get()['items']}, {'retry'})
        self.assertFalse(self.notes.generate_one(self.lock, Mock()))
        self.ops.db.execute('UPDATE handovers SET due=0')
        tip = '请先查看申请类型，再核对办理记录。如有变更，请在原事项中记录。'
        self.assertTrue(self.notes.generate_one(self.lock, lambda *args: (tip, 72)))
        self.assertEqual(self.get('emp0002')['items'][0]['advice'], tip)
        self.assertEqual(self.ops.one('SELECT status FROM tasks WHERE id=1')['status'], '已受理')
        with self.assertRaises(Problem):
            self.get(page=0)

    def test_live_review_appends_to_historical_record_with_actual_mail_id(self):
        team = self.employees()
        order = self.get(query='GD-2610-085', resource='history-orders')['orders'][0]
        with patch.object(team, 'orders', return_value=[order]):
            mail = team.dispatch('cz0014', {'action': 'statement', 'id': order['id'], 'note': '已对照流水'})
        new, old = self.get('emp0003', 'KB-025')['items']
        self.assertEqual(new['reference'], old['reference'])
        self.assertEqual(new['status'], '已提交抽查')
        self.assertIn({'label':'抽查邮件', 'value':str(mail['id'])}, new['links'])
        self.assertNotIn('已对照流水', str(new))
        self.assertFalse(self.ops.many('SELECT * FROM payments'))

    def test_primary_reference_search_is_exact_and_role_is_checked_on_each_read(self):
        self.ops.peers.ticket.side_effect = range(1, 23)
        for _ in range(22):
            self.ops.public('yu', 'case', {'message': '咨询'})
        self.assertEqual(len(self.get('emp0002', page=2)['items']), 2)
        self.assertEqual(self.get('emp0002', 'glpi-1')['total'], 1)
        self.ops.cfg['staff']['emp0002'] = []
        self.assertEqual(self.get('emp0002')['total'], 0)
        self.ops.db.execute("UPDATE employees SET active=0 WHERE id='emp0002'")
        with self.assertRaises(Problem):
            self.get('emp0002')
