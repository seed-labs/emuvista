"""Read-only employee monitoring on the real commerce schema, without Docker."""

import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments.E98_virtual_company_with_agents import monitor


SCHEMA = Path(__file__).resolve().parents[2] / 'emuvista/bundles/CommerceBundle'
NOW = 1_800_000_000
DAY = 86400


class StaffMonitorTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        for filename in ('schema.sql', 'intranet.sql'):
            self.db.executescript((SCHEMA / filename).read_text())
        self.db.executescript((monitor.HERE / 'workforce.sql').read_text())
        self.people = [
            dict(id='cz0001', name='林若宁', title='总监', manager=None),
            dict(id='cz0002', name='周远航', title='专员', manager='cz0001'),
        ]
        for person in self.people:
            person.update(team='operations', department='商家运营', email=person['id'] + '@internal.test')
            self.db.execute("""INSERT INTO employees(id,name,email,department,active)
                               VALUES(:id,:name,:email,:department,1)""", person)

    def event(self, kind, ref, at, actor='cz0002', decision='dsh', summary='门店资料核对'):
        self.db.execute("""INSERT INTO staff_activity(actor,kind,action,summary,reference,decision,created)
                           VALUES(?,?,'办理',?,?,?,datetime(?,'unixepoch'))""",
                        (actor, kind, summary, ref, decision, at))

    def task(self, ref, at, status='已受理', title='门店资料核对'):
        self.db.execute("""INSERT INTO tasks(id,kind,title,details,owner,assignee,status,created,updated)
                           VALUES(?,'request',?,'{"note":"private-data"}','cz0002','cz0001',?,
                                  datetime(?,'unixepoch'),datetime(?,'unixepoch'))""",
                        (ref, title, status, at, at))

    def snapshot(self, runtime='running'):
        self.db.commit()
        self.db.execute('PRAGMA query_only=ON')
        return monitor.snapshot(self.db, self.people, runtime, NOW)

    def test_no_activity_yet(self):
        state = self.snapshot()
        self.assertIsNone(state['latest'])
        self.assertEqual([], state['events'])
        self.assertEqual({p['id'] for p in state['people']}, {'cz0001', 'cz0002'})

    def test_case_totals_include_wallet_and_scripted_customers_once(self):
        # Older manual cases have no matching staff_activity record.
        self.db.executemany("""INSERT INTO cases(id,owner,message,reply,created)
            VALUES(?,'lin','private question',?,datetime(?,'unixepoch'))""", [
            (1, None, NOW - DAY - 1), (2, 'answered', NOW - 3),
            (3, None, NOW - 2), (4, 'answered', NOW - 1)])
        self.event('case', 3, NOW - 2, actor='lin', decision='customer')
        self.event('case', 4, NOW - 1, actor='lin', decision='wallet')
        state = self.snapshot()
        self.assertEqual({'total': 3, 'answered': 2}, state['cases'])
        self.assertEqual(['customer', 'customer'], [e['decision'] for e in state['events']])
        self.assertNotIn('private question', json.dumps(state))

    def test_stopped_clock_preserves_the_last_day_of_events(self):
        last = NOW - 3 * DAY
        self.event('report', 1, last - DAY - 1)
        self.event('report', 2, last - DAY + 1)
        self.event('case', 3, last, actor='lin', decision='customer')
        stopped = self.snapshot('stopped')
        self.assertEqual('stopped', stopped['runtime'])
        self.assertEqual(last, stopped['asOf'])
        self.assertEqual(last, stopped['latest'])
        self.assertEqual({2, 3}, {e['reference'] for e in stopped['events']})
        self.assertEqual(['customer', 'dsh'], [e['decision'] for e in stopped['events']])
        self.assertTrue(any(e['decision'] == 'customer' and e['at'] == last for e in stopped['events']))
        running = self.snapshot()
        self.assertEqual(NOW, running['asOf'])
        self.assertEqual([], running['events'])

    def test_open_backlog_survives_window_and_reference_collisions(self):
        old = NOW - 2 * DAY
        self.task(1, old)
        self.event('task', 1, old)
        self.task(2, NOW - 100)  # Manually submitted task with the same ID as an unrelated mail.
        self.event('report', 2, NOW - 80)
        self.task(3, NOW - 100, '已办结')
        self.event('task', 3, NOW - 100)
        self.event('step', 3, NOW - 50, 'cz0001', 'workflow')
        self.event('step', 3, NOW - 20, 'cz0001', 'workflow')
        tasks = self.snapshot()['tasks']
        self.assertCountEqual([1, 3], [t['id'] for t in tasks])
        self.assertEqual([(1, old)], [(t['id'], t['created']) for t in tasks if t['open']])
        self.assertEqual('legacy', self.snapshot()['events'][0]['decision'])

    def test_snapshot_hides_private_fields_and_embedded_recruitment_addresses(self):
        title = '招聘材料归档 · candidate-123@recruit.test'
        self.task(4, NOW, title=title)
        self.event('task', 4, NOW, summary=title)
        payload = json.dumps(self.snapshot(), ensure_ascii=False)
        self.assertIn('招聘材料归档', payload)
        for private in ('@internal.test', 'candidate-123@recruit.test', 'private-data'):
            self.assertNotIn(private, payload)

    def test_static_company_has_no_employee_monitor(self):
        with TemporaryDirectory() as temp:
            output = Path(temp)
            services = {'company-commerce-api': {'volumes': ['./records:/records']}}
            (output / 'docker-compose.yml').write_text(json.dumps(dict(name='h98', services=services)))
            with self.assertRaisesRegex(ValueError, 'Static H98.*virtual_company_with_agents.py'):
                monitor.Observer(output)

    def test_generation_filter_for_e98_and_legacy_h98(self):
        with TemporaryDirectory() as temp:
            output = Path(temp)
            (output / 'company-commerce').mkdir()
            (output / 'company-commerce/workforce.json').write_text(json.dumps(self.people))
            for project in ('e98', 'h98'):
                label = f'org.emuvista.{project}.generation'
                services = {'company-commerce-api': {'volumes': ['./records:/records'], 'labels': {label: 'abc'}}}
                (output / 'docker-compose.yml').write_text(json.dumps(dict(name=project, services=services)))
                observer = monitor.Observer(output)
                with self.subTest(project=project), patch.object(monitor.subprocess, 'run') as run:
                    run.return_value.stdout = 'company-commerce-api|running\n'
                    states = monitor.service_states(observer.output, observer.generation)
                    self.assertEqual({'company-commerce-api': 'running'}, states)
                    self.assertIn(f'label={label}=abc', run.call_args.args[0])
                    self.assertIn(f'label=com.docker.compose.project.working_dir={output.resolve()}',
                                  run.call_args.args[0])

    def test_dsh_and_office_are_independent(self):
        with TemporaryDirectory() as temp:
            output = Path(temp)
            (output / 'company-commerce').mkdir()
            (output / 'company-commerce/workforce.json').write_text(json.dumps(self.people))
            services = {
                'company-commerce-api': {'volumes': ['./records:/records']},
                'agent_2': {'labels': {monitor.AGENT_ID: 'cz0002'},
                            'volumes': [{'source': 'relay.env', 'target': '/home/node/.env', 'read_only': True},
                                        './agent/agent.log:/home/node/emuvista/agent.log']},
                'agent_1': {'labels': {monitor.AGENT_ID: 'cz0001'},
                            'volumes': [f'{output}/legacy:/var/lib/emuvista-agent']},
            }
            (output / 'docker-compose.yml').write_text(json.dumps(dict(services=services)))
            (output / 'records').mkdir()
            db = sqlite3.connect(output / 'records/company.db')
            self.db.commit()
            self.db.backup(db)
            db.close()
            (output / 'agent').mkdir()
            log = output / 'agent/agent.log'
            previous = dict(agent='cz0002', run_id='previous', timestamp='2026-12-22T13:15:05Z')
            current = dict(previous, run_id='current', timestamp='2026-12-24T13:15:07.506+00:00')
            events = [dict(previous, event='run_failed'), dict(current, event='run_started'),
                      dict(current, event='tool_started', tool='office.send', arguments={'token':'hidden'}),
                      dict(current, event='tool_failed', tool='office.send', duration_ms=67,
                           error='hidden', result={'body':'hidden'}),
                      dict(current, event='moment_completed', message='hidden'),
                      dict(current, event='resting'), dict(current, event='run_failed', agent='cz0001')]
            log.write_text('diagnostic\n' + '\n'.join(json.dumps(e) for e in events) + '\n{')
            (output / 'legacy').mkdir()
            (output / 'legacy/agent.log').write_text(json.dumps(dict(
                current, agent='cz0001', event='resting')))
            states = {'company-commerce-api': 'running', 'agent_1': 'running', 'agent_2': 'running'}
            with patch.object(monitor, 'service_states', return_value=states):
                result = monitor.Observer(output).state()
            self.assertEqual([], result['events'])
            self.assertEqual('waiting', result['agents']['cz0001']['state'])
            agent = result['agents']['cz0002']
            self.assertEqual('waiting', agent['state'])
            self.assertEqual(5, len(agent['events']))
            self.assertEqual('tool_failed', agent['events'][2]['event'])
            self.assertEqual(67, agent['events'][2]['ms'])
            self.assertEqual('office.send', agent['events'][2]['tool'])
            self.assertNotIn('hidden', json.dumps(result))
            self.assertEqual('stopped', monitor.agent_status('cz0002', log, 'stopped')['state'])
            self.assertEqual('unknown', monitor.agent_status('cz0002', log, 'unknown')['state'])
            log.unlink()
            self.assertEqual('starting', monitor.agent_status('cz0002', log, 'running')['state'])
