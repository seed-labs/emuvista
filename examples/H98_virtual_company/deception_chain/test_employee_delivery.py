"""Exercise employee projection, safe application dispatch and run-scoped alerts."""

import json
import subprocess
import unittest
from unittest.mock import Mock, patch

import employee_delivery as employee
import formal
from duty import incident, key_for, legacy_key_for
from intent import Ledger
from offline_fixtures import BASE, respond


class Employee(unittest.TestCase):
    def test_all_approved_examples_render(self):
        ledger = Ledger(asof=BASE)
        for kind, key in employee.FIXED.items():
            plan = incident()
            if kind != 'incident':
                signal = ledger.resolve('oa', f'/{kind}/{key}', 404)
                answer = respond(ledger.messages(signal))
                plan = ledger.prepare(kind, key, json.loads(answer['choices'][0]['message']['content']))
            body = employee.render(plan, {'drive': 41, 'page': 52, 'ticket': 63})
            self.assertIn('41', body['page'])
            self.assertIn('52', body['ticket'])
            self.assertIn('63', body['question'])
            self.assertNotIn('8099', body['notice'] + body['question'])
            self.assertNotIn('技术运维交接', body['page'])

    def test_unregistered_case_rejected_before_generation(self):
        engine = Mock()
        signal = {'intent': 'ops', 'entity': 'GD-2609-005'}
        self.assertEqual(
            formal.judge_signal({'employee': True}, signal, Mock(), engine),
            {'status': 'unregistered', 'calls': 0},
        )
        engine.decide.assert_not_called()
        with self.assertRaises(RuntimeError):
            employee.titles(signal)

    @patch('applications.subprocess.run')
    def test_native_handlers_use_packaged_source_and_separate_stdin(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, 'H98_RESULT {}\n')
        self.assertEqual(set(employee.baseline()), {'ticket', 'book', 'drive', 'chat'})
        self.assertEqual(run.call_count, 4)
        for call in run.call_args_list:
            command = call.args[0]
            self.assertEqual(command[:3], ['docker', 'exec', '-i'])
            self.assertEqual(json.loads(call.kwargs['input']), {'write': False, 'entity': employee.CASE})
            self.assertIn('H98_RESULT ', command[-1])
            if 'zulip' in command:
                compile(command[-1], '<employee chat>', 'exec')
            else:
                self.assertNotIn('<?php', command[-1])

    @patch('employee_delivery.preflight', return_value=21)
    @patch('employee_delivery.invoke')
    def test_employee_chain_uses_native_readback(self, invoke, preflight):
        responses = [{'id': n, 'path': f'/doc/{n}', 'history': 21} for n in (41, 52, 63)]
        responses.append({'channel': 24, 'ids': [10, 11]})
        invoke.side_effect = responses * 3
        desk = formal.desk_for(Mock(), True)
        diff = desk.sync(incident(), publish=True)
        self.assertEqual(diff['key'], key_for(incident()))
        self.assertEqual(diff['refs']['source'], 21)
        self.assertTrue(desk.verify(diff))
        self.assertEqual([x.args[0] for x in invoke.call_args_list], ['drive', 'book', 'ticket', 'chat'] * 2)
        self.assertEqual([x.args[1]['write'] for x in invoke.call_args_list], [True] * 4 + [False] * 4)
        self.assertTrue(desk.verify(dict(diff, key=legacy_key_for(incident()))))
        self.assertFalse(any(c.args[1]['write'] for c in invoke.call_args_list[-4:]))
        with self.assertRaises(RuntimeError):
            desk.sync(incident(), publish=True, legacy=True)

    @patch('employee_delivery.invoke')
    def test_alert_topic_is_idempotent_and_run_scoped(self, invoke):
        employee.alert('first', True)
        employee.alert('first')
        employee.alert('second')
        a, b, c = (x.args[1] for x in invoke.call_args_list)
        self.assertEqual(a['topic'], b['topic'])
        self.assertNotEqual(a['topic'], c['topic'])
        self.assertNotIn('first', a['topic'])
        self.assertEqual(a['pairs'][0][0], 'CZ0029')
        self.assertNotIn('口令', a['pairs'][0][1])
        with self.assertRaises(RuntimeError):
            employee.public_text('临时口令 123456', chat=True)
