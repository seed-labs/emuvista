"""Exercise the actual DSH office script and notification policy without starting a company."""

from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from emuvista.services.AgentService.skill_calls import SkillReceipts


ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / 'experiments/E98_virtual_company_with_agents/tools/office'
spec = spec_from_file_location('office', TOOLS / 'skills/office/scripts/office.py')
office = module_from_spec(spec)
spec.loader.exec_module(office)


class OfficeSkillTest(unittest.TestCase):
    def setUp(self):
        self.account = dict(id='cz0002', token='employee-test-credential')
        self.settings = dict(persona={'id': self.account['id'], 'accounts': {'office': self.account}},
                             tool_config={'office': {'company': {'url': 'http://office.invalid/staff-agent'}}})

    def test_skill_uses_bound_identity_and_records_redacted_business_observations(self):
        with TemporaryDirectory() as folder:
            log = Path(folder) / 'agent.log'
            self.settings['framework'] = {'log_path': str(log)}
            result = dict(tasks=[{'title': '招聘材料归档 · candidate-123@recruit.test', 'id': 1,
                                  'note': self.account['token'], 'password': 'test-only-password'}],
                          directory=[{'name': '其他同事'}])
            (Path(folder) / 'emuvista').mkdir()
            (Path(folder) / 'emuvista/config.json').write_text(json.dumps(self.settings))
            with patch.dict(os.environ, EMUVISTA_RUN_ID='office-test', HOME=folder), \
                    patch.object(office, 'request', return_value=result) as request, \
                    patch.object(sys, 'argv', ['office.py', 'desk', '--args', '-']), \
                    patch.object(sys, 'stdin', StringIO('{"fields":["tasks"]}')), redirect_stdout(StringIO()) as out:
                self.assertEqual(office.main(), 0)
            self.assertEqual(request.call_args.kwargs['body'], {'action': 'desk'})
            self.assertEqual(request.call_args.kwargs['headers']['Authorization'], 'Bearer ' + self.account['token'])
            text = log.read_text()
            records = [json.loads(r) for r in text.splitlines()]
            self.assertEqual([r['event'] for r in records], ['tool_started', 'tool_finished'])
            self.assertEqual(records[-1]['tool'], 'office.desk')
            self.assertEqual(records[-1]['agent'], self.account['id'])
            self.assertEqual(records[-1]['run_id'], 'office-test')
            self.assertNotIn('result', records[-1])
            call = dict(call_id='test', tool='bash', status='success', result=out.getvalue(),
                        arguments=json.dumps({'command': 'scripts/office.py desk'}))
            observed, = SkillReceipts().observations([call])
            self.assertEqual(observed['records'][-1]['tool'], 'office.desk')
            self.assertEqual(observed['records'][-1]['result']['output'], json.loads(out.getvalue()))
            for private in (self.account['token'], 'test-only-password', 'candidate-123', 'directory'):
                self.assertNotIn(private, text + out.getvalue())

    def test_no_identity_override_or_automatic_retry_after_lost_write(self):
        with patch.object(office, 'request', side_effect=TimeoutError()) as request:
            for key in ['actor', 'url', 'action', 'token']:
                with self.assertRaises(ValueError):
                    office.execute(self.settings, 'send', {key: 'other'})
            with self.assertRaises(office.ToolOutcomeError) as result:
                office.execute(self.settings, 'send', dict(recipient='cz0001', subject='进展', body='等待交接'))
            self.assertEqual(result.exception.result['outcome'], 'unknown')
            self.assertFalse(result.exception.result['retryable'])
            request.assert_called_once()

    @unittest.skipUnless(shutil.which('node'), 'requires Node.js')
    def test_shift_boundaries_and_notification_deduplication(self):
        subprocess.run(['node', '--input-type=module', '-e', """
            import assert from 'node:assert/strict';
            import {shift,notice} from './notify.mjs';
            const at = h => Date.parse('2026-12-27T' + h + ':00+08:00');
            const pulse = {revision: 'a', pending: 1};
            const last = JSON.parse(JSON.stringify({...pulse, at: at('09:00'), shift: shift(at('09:00'))}));
            assert.equal(shift(at('08:59')), null);
            assert.equal(notice(at('09:01'), last, {...pulse, revision:'b'}), undefined);
            assert.equal(notice(at('09:15'), last, pulse), undefined);
            assert.equal(notice(at('09:15'), last, {...pulse, revision:'b'}).type, 'desk_changed');
            assert.equal(notice(at('10:00'), last, pulse).type, 'shift_check');
            assert.equal(notice(at('12:00'), last), undefined);
            assert.equal(notice(at('13:29'), last), undefined);
            assert.equal(notice(at('13:30'), last, pulse).type, 'shift_started');
            assert.equal(notice(at('18:00'), last), undefined);
        """], cwd=TOOLS, check=True, timeout=10)
