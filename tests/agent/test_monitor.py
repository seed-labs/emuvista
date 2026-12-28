"""Offline E99 Monitor checks. No running Docker or model endpoint required."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from requests.exceptions import ReadTimeout

from emuvista.agentsoul.llm import resident_llm
from emuvista.agentsoul.observation.perception import extract_records_with_llm

E99 = Path(__file__).resolve().parents[2] / 'experiments/E99_virtual_world_with_agents'
with patch.object(sys, 'path', [str(E99), *sys.path]):
    import monitor


def bash(command, output, copies=None):
    return monitor.display_calls({
        'tool': 'bash', 'call_id': 'test', 'arguments': json.dumps({'command': command}),
        'result': output, 'status': 'success', 'duration_ms': 125,
    }, copies)


class MonitorTests(unittest.TestCase):
    def test_resident_shortcuts_and_loops(self):
        rows = bash('E="python3 -P scripts/email.py"; $E read 6; $E read 5', '{}\n{}')
        self.assertEqual([r['arguments']['message'] for r in rows], ['6', '5'])
        rows = bash('for u in alice bob; do ./scripts/cloud.py share /guide --to $u; done', '{}\n{}')
        self.assertEqual([r['arguments']['to'] for r in rows], ['alice', 'bob'])
        self.assertEqual([r['tool'] for r in rows], ['cloud.share'] * 2)
        command = 'G() { scripts/game.py command --args \'{"command":"say $1"}\'; };'
        self.assertEqual(bash(command, '')[0]['tool'], 'bash')
        self.assertEqual(bash(command + ' G hello', '{}')[0]['tool'], 'game.say')
        call, = bash('scripts/game.py --args \'{"command":"look"}\'', 'game.py: error: missing action')
        self.assertEqual((call['tool'], call['status']), ('game.look', 'error'))

    def test_local_notes_and_python_wrappers(self):
        row, = bash("cat >> notes.md <<'END'\nscripts/email.py send\nEND", '')
        self.assertEqual((row['tool'], row['arguments']['path']), ('file.append', 'notes.md'))
        code = "p='notes.md'\nopen(p, 'w').write('updated')"
        row, = bash(f"python3 - <<'EOF'\n{code}\nEOF", '')
        self.assertEqual((row['tool'], row['arguments']['path']), ('file.write', 'notes.md'))
        code = 'subprocess.run(["scripts/social.py", "post", "--args", args])'
        self.assertEqual(bash(f"python3 -c '{code}'", '{}')[0]['tool'], 'social.post')
        self.assertEqual(bash("python3 -c 'import websocket'", '')[0]['tool'], 'bash')

    def test_pipes_aliases_and_business_arguments(self):
        row, = bash("""cd ~/.agents/skills/social && echo '{"text":"A & B; hi"}' |
            python3 scripts/social.py post --args - | head""", 'Post created')
        self.assertEqual(row['tool'], 'social.post')
        self.assertEqual(row['arguments'], {'text': 'A & B; hi'})
        copies = {}
        bash('cp /skills/email/scripts/email.py /tmp/mail.py', '', copies)
        row, = bash('cd /tmp && python3 -P mail.py read --number=3', '{}', copies)
        self.assertEqual(row['tool'], 'email.read')
        self.assertEqual(row['arguments']['number'], '3')
        self.assertEqual(bash('cat scripts/chat.py', '')[0]['tool'], 'bash')
        self.assertEqual(bash('cd /tmp && python mail.py read', '')[0]['tool'], 'bash')

    def test_results_match_only_when_unambiguous(self):
        command = 'P=/venv/bin/python; $P scripts/chat.py read; echo ---; $P scripts/email.py send'
        rows = bash(command, '{"messages":[]}\n---\n{"error":"Invalid address"}')
        self.assertEqual([r['tool'] for r in rows], ['chat.read', 'email.send'])
        self.assertEqual([r['status'] for r in rows], ['success', 'error'])
        self.assertNotEqual(rows[0]['call_id'], rows[1]['call_id'])
        self.assertIsNone(rows[0]['duration_ms'])
        rows = bash(command, '{}\n{"error":"Invalid address"}\n[exit code: 1]')
        self.assertEqual([r['status'] for r in rows], ['success', 'error'])
        self.assertEqual(rows[-1]['error'], 'Invalid address')
        group, = bash(command, 'combined output')
        self.assertEqual(group['status'], 'unknown')
        self.assertEqual([op['tool'] for op in group['operations']], ['chat.read', 'email.send'])

    def test_denied_and_hidden_failures(self):
        row, = bash("""scripts/game.py command --args '{"command":"say hello"}'""",
                    '{"action_status":"denied","result":"too far"}')
        self.assertEqual((row['tool'], row['status']), ('game.say', 'denied'))
        row, = bash('cd ~/.agents/skills/south-bank && scripts/bank.py login <<EOF\nprivate\nEOF',
                    '[stderr] Traceback (most recent call last):\nImportError: missing module')
        self.assertEqual((row['tool'], row['status']), ('south-bank.login', 'error'))
        self.assertNotIn('private', str(row))

    def test_only_one_pending_read_per_container(self):
        ready, release = Event(), Event()

        def blocked(*args):
            ready.set()
            release.wait(5)
            return {}

        observer = monitor.Observer.__new__(monitor.Observer)
        observer.collectors, observer.observations = {}, {}
        observer.collect = Mock(side_effect=blocked)
        try:
            for _ in range(5):
                observer.start_collection({'service': 'alice'}, {'Id': 'one'})
                self.assertTrue(ready.wait(1))
            self.assertEqual(observer.collect.call_count, 1)
        finally:
            release.set()
        self.assertEqual(observer.collectors['one'].result(1), {})
        self.assertNotIn('if_nameindex', monitor.COLLECT)

    def test_request_telemetry(self):
        with TemporaryDirectory() as temp:
            log = Path(temp) / 'agent.log'
            log.write_text(json.dumps({'run_id': 'test', 'event': 'soul_observing', 'timestamp': '08:00',
                                       'turn': 2, 'step': 3}) + '\n')
            with patch.dict('os.environ', {'EMUVISTA_AGENT_LOG': str(log), 'EMUVISTA_RUN_ID': 'test',
                    'LLM_API_KEY': 'secret-test', 'LLM_MODEL': 'mock', 'LLM_BASE_URL': 'http://mock'}):
                model = resident_llm()
                ok = Mock(status_code=200)
                ok.json.return_value = {'choices': [{'message': {'content': '{"0":[]}'}, 'finish_reason': 'stop'}],
                                        'usage': {'prompt_tokens': 95, 'completion_tokens': 6}}
                with patch('requests.Session.post', side_effect=[ok, ReadTimeout('private-text')]):
                    extract_records_with_llm(model, [{'result': 'private-text'}])
                    with self.assertRaises(ReadTimeout):
                        extract_records_with_llm(model, [{'result': 'private-text'}])
            raw = log.read_text()
            self.assertNotIn('private-text', raw)
            self.assertNotIn('secret-test', raw)
            data = monitor.summarize({}, {}, {'log': raw})
            success, failure = data['model_requests']
            self.assertEqual(success['input_tokens'], 95)
            self.assertEqual(success['output_tokens'], 6)
            self.assertEqual(success['finish_reason'], 'stop')
            self.assertEqual(failure['error'], 'ReadTimeout')
            self.assertEqual(failure['stage'], 'observation.perception.extract_records_with_llm')
            self.assertEqual(failure['step'], 3)
            self.assertIn('elapsed_ms', failure)
            self.assertNotIn('output_tokens', failure)
