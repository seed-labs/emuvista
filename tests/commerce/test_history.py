import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import RLock
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from examples.H98_virtual_company.history.install import employee_roster, install_history

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    import history_orders
    import server
    from examples.H98_virtual_company.history import collaboration
    from operations import Problem


class HistoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.output = Path(directory.name)
        for name in ('company-commerce', 'company-commerce-workspace', 'company-chat/config',
                     'company-projects/config', 'company-helpdesk/config', 'company-erp/config'):
            (cls.output / name).mkdir(parents=True)
        install_history(cls.output)
        cls.db = cls.output / 'company-commerce/history.sqlite'

    def test_ant_roster_is_shared_and_the_checked_snapshot_is_unchanged(self):
        source = ROOT / 'examples/H98_virtual_company/initial_data'
        original = json.loads((source / 'organization/employees.json').read_text())
        expected = [dict(person, email=person['id'].lower() + '@alipay.example') for person in original]
        imports = list(self.output.glob('**/history/employees.json'))
        self.assertEqual(len(imports), 5)
        for roster in imports:
            self.assertEqual(json.loads(roster.read_text()), expected, roster)
        self.assertEqual(employee_roster(expected), expected)
        self.assertTrue(all(p['email'].endswith('@chengzhan.example') for p in original))
        files = self.output / 'company-commerce-workspace/history/files'
        guide = (files / '00 对账总览.md').read_text()
        self.assertIn('蚂蚁集团 · 支付宝', guide)
        self.assertNotIn('澄栈', guide)
        sources = (files / '数据来源.md').read_text()
        self.assertIn('10.5281/zenodo.8025855', sources)
        self.assertIn('@alipay.example', sources)
        self.assertNotIn('chengzhan.example', sources)
        for table in (source / 'collaboration/files').glob('*.csv'):
            self.assertEqual((files / table.name).read_bytes(), table.read_bytes())

    @patch.object(collaboration, 'urlopen')
    def test_reuse_existing_report_folder_on_persistent_cloud(self, open_url):
        root = 'http://cloud.invalid/remote.php/dav/files/owner'
        self.assertEqual(collaboration.report_folder(root, {}), '/澄栈业务对账')
        self.assertEqual(open_url.call_args.args[0].get_method(), 'HEAD')
        open_url.side_effect = HTTPError(root, 404, 'Not Found', {}, None)
        self.assertEqual(collaboration.report_folder(root, {}), '/支付宝业务对账')
        open_url.side_effect = HTTPError(root, 503, 'Unavailable', {}, None)
        with self.assertRaises(HTTPError):
            collaboration.report_folder(root, {})

    def test_history_alone_keeps_staff_agents_disabled(self):
        for name in ('workforce.json', 'employee-keys.json', 'workforce.py', 'workforce.sql'):
            self.assertFalse((self.db.parent / name).exists(), name)
        handler = object.__new__(server.Handler)
        handler.command, handler.path = 'POST', '/staff-agent'
        handler.server = Mock(staff=True)
        with patch.object(server, 'team', None), self.assertRaises(Problem) as rejected:
            handler.dispatch()
        self.assertEqual(rejected.exception.status, 404)

    def test_case_matches_the_files_used_by_native_apps(self):
        case = history_orders.search(self.db, 'GD-2609-001', '1', {'reconcile'})
        self.assertEqual(case['total'], 1)
        order = case['orders'][0]
        self.assertEqual((order['id'], order['name'], order['cents']), ('DD2609120154', '望江食集', 1769))
        for filename in ('company-helpdesk/config/history/tickets.json', 'company-chat/config/history/messages.json',
                         'company-projects/config/history/tasks.json', 'company-commerce-workspace/history/knowledge.json',
                         'company-commerce-workspace/history/files/01 工单与订单索引.csv'):
            self.assertIn('GD-2609-001', (self.output / filename).read_text())

    def test_complete_archive_and_literal_search(self):
        result = history_orders.search(self.db, '', '1', {'reports'})
        self.assertEqual(result['total'], 34629)
        self.assertEqual(len(result['orders']), 25)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT sum(cents) FROM orders').fetchone()[0], 151011613)
        for query in ('DD2609120154', '望江', 'SH0038'):
            self.assertGreater(history_orders.search(self.db, query, '1', {'reports'})['total'], 0)
        self.assertEqual(history_orders.search(self.db, '%', '1', {'reports'})['total'], 0)
        with self.assertRaises(Problem):
            history_orders.search(self.db, '', '0', {'reports'})

    def test_private_endpoint_checks_login_and_current_role(self):
        actor = Mock()
        actor.cfg = {'secret': 'test'}
        handler = object.__new__(server.Handler)
        handler.command = 'GET'
        handler.path = '/history-orders?q=GD-2609-001'
        handler.reply = lambda value: value
        handler.server = Mock(staff=True)
        handler.headers = {'Remote-User': 'EMP0001'}
        with patch.multiple(server, service=actor, lock=RLock(), create=True), \
                patch.object(server, '__file__', str(self.db.with_name('server.py'))):
            with self.assertRaises(Problem):
                handler.dispatch()
            handler.headers['X-Company-SSO'] = 'test'
            actor.office.roles.return_value = {'reports'}
            self.assertEqual(handler.dispatch()['total'], 1)
            actor.office.roles.assert_called_once_with('emp0001')
            actor.office.roles.return_value = {'employee'}
            with self.assertRaises(Problem) as rejected:
                handler.dispatch()
            self.assertEqual(rejected.exception.status, 403)
            handler.server.staff = False
            with self.assertRaises(Problem) as public:
                handler.dispatch()
            self.assertEqual(public.exception.status, 404)
