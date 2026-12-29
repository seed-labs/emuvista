"""Exercise the employee API with real workflows and no running containers."""

from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import RLock
import unittest
from unittest.mock import Mock, patch

from experiments.E98_virtual_company_with_agents.residents import AGENT, Residents, workforce as select_employees
from emuvista.services.AgentService import AgentService
from emuvista.services.AgentService.AgentServer import DshAgentServer
from emuvista.services.AgentService.AgentTemplates import DATA, LOG
from emuvista.services.ClockService import ClockService

ROOT = Path(__file__).resolve().parents[2]
COMPANY = ROOT / 'examples/H98_virtual_company'
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    import server
    from experiments.E98_virtual_company_with_agents import workforce
    from intranet import Intranet
    from operations import Operations, Problem


class ResidentDeploymentTest(unittest.TestCase):
    @patch.dict(os.environ, {'LLM_MODEL': 'test', 'LLM_BASE_URL': 'http://model.invalid/v1',
                             'LLM_API_KEY': 'test-provider-key'})
    def test_install_adds_the_workforce_to_the_company_build(self):
        residents = Residents()
        with TemporaryDirectory() as folder:
            output = Path(folder)
            commerce = output / 'company-commerce'
            commerce.mkdir()
            services = {key: {'labels': {AGENT: key}} for key in residents.keys}
            services['company-commerce-api'] = {'volumes': [f'{output / "records"}:/records']}
            project = {'services': services, 'networks': {}}
            residents.install(output, project)
            for name in ('workforce.py', 'workforce.sql'):
                self.assertTrue((commerce / name).is_file(), name)
            self.assertEqual(json.loads((commerce / 'workforce.json').read_text()), residents.people)
            self.assertEqual(json.loads((commerce / 'employee-keys.json').read_text()), residents.keys)
            self.assertIn('company-staff-model', services)
            self.assertNotIn('test-provider-key', json.dumps(project))
            for key in residents.keys:
                path = output / 'agents' / key
                self.assertTrue((path / 'state').is_dir())
                self.assertTrue((path / 'agent.log').is_file())
                self.assertIn(f'{path}/state:{DATA}', services[key]['volumes'])
                self.assertIn(f'{path}/agent.log:{LOG}', services[key]['volumes'])
                self.assertIn('LLM_BASE_URL=http://10.164.50.78:8098/v1', services[key]['environment'])
                self.assertIn('LLM_MODEL=test', services[key]['environment'])
                self.assertIn('company-commerce-initialize', services[key]['depends_on'])

    @patch.dict(os.environ, {'LLM_MODEL': 'test', 'LLM_BASE_URL': 'http://model.invalid/v1'})
    def test_every_employee_runs_on_a_separate_dsh_device(self):
        emu = Mock()
        residents = Residents()
        residents.bind(emu)
        clock, agents = (call.args[0] for call in emu.addLayer.call_args_list)
        self.assertIsInstance(clock, ClockService)
        self.assertEqual(['agent_clock'], list(clock.getPendingTargets()))
        self.assertIsInstance(agents, AgentService)
        self.assertEqual('internal-model-relay', agents.model_settings['LLM_API_KEY'])
        workers = list(agents.getPendingTargets().values())
        self.assertEqual(len(workers), 18)
        self.assertTrue(all(isinstance(s, DshAgentServer) for s in workers))
        self.assertEqual({s.getDisplayName().split()[0].lower() for s in workers}, set(residents.keys))
        host = emu.getLayer.return_value.getAutonomousSystem.return_value.createHost.return_value
        addresses = [call.kwargs['address'] for call in host.joinNetwork.call_args_list]
        self.assertCountEqual(addresses, ['10.164.50.79', *(p['address'] for p in residents.people)])


class WorkforceTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        output = Path(folder.name)
        self.people = select_employees(json.loads((COMPANY / 'initial_data/organization/employees.json').read_text()))
        self.keys = {p['id']: 'key-' + p['id'] for p in self.people}
        self.database = output / 'company.db'
        self.start()

    def start(self):
        cfg = json.loads((COMPANY / 'commerce.json').read_text())
        cfg.update(employees=json.loads((COMPANY / 'company.json').read_text())['employees'],
                   services={'商家目录': {'owner': 'emp0001'}}, ledger='http://unused.invalid',
                   wallets={w['key']: w for w in cfg['wallets']})
        self.ops = Operations(cfg, self.database)
        self.addCleanup(self.ops.db.close)
        self.ops.peers = Mock()
        self.ops.peers.ticket.side_effect = [501, 502]
        self.office = Intranet(self.ops)
        self.team = workforce.Workforce(self.ops, self.people, self.keys)

    def call(self, actor, action, **fields):
        return self.team.dispatch(actor, dict(action=action, **fields))

    def test_private_listener_binds_credentials_to_current_workstation(self):
        def request(address, key, staff=True):
            handler = object.__new__(server.Handler)
            body = b'{"action":"desk","actor":"cz0018"}'
            handler.command, handler.path = 'POST', '/staff-agent'
            handler.server, handler.client_address = Mock(staff=staff), (address, 8070)
            handler.headers = {'Authorization': 'Bearer ' + key, 'Content-Length': str(len(body))}
            handler.rfile, handler.reply = BytesIO(body), Mock()
            with patch.object(server, 'team', self.team), patch.object(server, 'lock', RLock(), create=True):
                handler.dispatch()
            return handler.reply.call_args.args[0]

        person = self.team.people['cz0007']
        address, key = person['address'], self.keys['cz0007']
        desk = request(address, key)
        self.assertEqual('cz0007', desk['me']['id'])
        self.assertEqual(18, len(desk['directory']))
        self.assertNotIn('cases', desk)
        self.assertNotIn('address', desk['me'])
        self.assertNotIn(key, json.dumps(desk))
        for source, credential, staff in [(address, key, False), ('10.164.20.121', key, True),
                                          (address, self.keys['cz0001'], True), (address, '', True)]:
            with self.assertRaises(Problem):
                request(source, credential, staff)
        self.office.sync(dict(person, firstName=person['name'], active=False))
        with self.assertRaises(Problem):
            request(address, key)
        self.assertFalse(self.ops.many('SELECT id FROM staff_activity'))

    def test_mail_calendar_and_notifications(self):
        before = self.call('cz0007', 'pulse')
        msg = self.call('cz0008', 'report', subject='进度汇报', body='已完成联调')
        self.assertNotEqual(before['revision'], self.call('cz0007', 'pulse')['revision'])
        with self.assertRaises(Problem):
            self.call('cz0009', 'read', **msg)
        self.assertEqual('已完成联调', self.call('cz0007', 'read', **msg)['body'])
        self.assertEqual(before, self.call('cz0007', 'pulse'))
        self.call('cz0007', 'send', recipient='cz0008', subject='确认', body='请预约上线时间')
        invite = self.call('cz0008', 'invite', guest='cz0007', subject='版本交接', location='会议室',
                           starts='2030-01-02T15:00', ends='2030-01-02T16:00')
        self.call('cz0007', 'respond', **invite, result='已接受')
        self.assertEqual('已接受', self.call('cz0008', 'desk')['meetings'][0]['response'])
        self.assertEqual({'dsh'}, {e['decision'] for e in self.ops.many('SELECT decision FROM staff_activity')})

    def test_employee_actions_do_not_take_over_manual_work(self):
        manual = self.office.operate('emp0002', 'create', dict(kind='request', title='会议室',
            assignee='cz0001', details={'类型': '办公服务', '说明': '确认座位数量'}))
        with self.assertRaises(Problem):
            self.call('cz0001', 'advance', **manual, status='已受理', step='确认', note='已登记')
        self.assertEqual([], self.call('cz0001', 'desk')['tasks'])
        for action in ('pay', 'freeze', 'refund', 'create', 'access'):
            with self.assertRaises(Problem):
                self.call('cz0001', action)
        with self.assertRaises(Problem):
            self.team.activity('emp0002')
        with self.assertRaises(Problem):
            self.call('cz0002', 'release', service='商家目录', title='上线安排')

    def test_real_handoffs_resume_after_restart(self):
        ticket = self.call('cz0008', 'release', title='新增门店查询', service='商家目录',
                           requirement='MR-18', repository='platform/stores', version='1.0', description='补充查询')
        self.assertEqual(1, len(self.call('cz0007', 'desk')['tasks']))
        self.ops.db.close()
        self.start()
        for step in ('同意', '记录构建', '测试通过', '发布'):
            row = self.call('cz0007', 'desk')['tasks'][0]
            self.assertIn(step, row['steps'])
            self.assertIn('waitingMinutes', row)
            result = self.call('cz0007', 'advance', **ticket, status=row['status'], step=step, note='核对完成')
        self.assertEqual('已发布', result['status'])
        self.assertEqual(5, len(self.team.activity('emp0001')['recent']))
        self.call('cz0002', 'request', title='展台准备', description='请确认场地', assignee='cz0013')
        self.call('cz0003', 'asset', title='设备申请', code='T-431', device='平板电脑')
        self.assertEqual(['cz0001', 'cz0001'], [t['assignee'] for t in self.call('cz0001', 'desk')['tasks']])

    def test_assign_and_reply_only_to_generated_visitors(self):
        self.ops.public('lin', 'case', {'message': workforce.QUESTIONS[0]})
        self.team.customer()
        self.team.customer()
        self.assertEqual([502], [c['id'] for c in self.call('cz0018', 'desk')['cases']])
        with self.assertRaises(Problem):
            self.call('cz0018', 'assign', id=501, agent='cz0019', note='转交')
        self.call('cz0018', 'assign', id=502, agent='cz0019', note='转交')
        with self.assertRaises(Problem):
            self.call('cz0020', 'support', id=502, reply='答复')
        self.call('cz0019', 'support', id=502, reply='请在钱包打开相应账单')
        self.ops.peers.resolve.assert_called_once_with(502, '请在钱包打开相应账单')
        self.assertIsNone(self.ops.one('SELECT reply FROM cases WHERE id=501')['reply'])

    def test_candidate_filing_and_payment_sampling_are_single_use(self):
        self.ops.db.execute("""INSERT INTO applications(visitor,opening,title,profile,email,applicant)
                               VALUES('visit','job','开发工程师','CV','candidate@example.org','HR-001')""")
        application = self.call('cz0037', 'desk')['applications'][0]
        self.call('cz0037', 'file', id=application['id'])
        with self.assertRaises(Problem):
            self.call('cz0038', 'file', id=application['id'])
        self.assertEqual('招聘材料归档 · HR-001', self.call('cz0036', 'desk')['tasks'][0]['title'])
        order = dict(id='DD2609120154', name='望江食集', cents=1769, at='2026-09-12')
        with patch.object(workforce.history_orders, 'search', return_value=dict(total=1, orders=[order])):
            self.assertEqual([order], self.call('cz0014', 'desk')['orders'])
            self.call('cz0014', 'statement', id=order['id'], note='对账完成')
            with self.assertRaises(Problem):
                self.call('cz0015', 'statement', id=order['id'], note='对账完成')
        self.assertFalse(self.ops.many('SELECT id FROM payments'))
