"""Offline resident tests. From the repository root, run

    python -m pip install -r emuvista/agentsoul/requirements.txt
    python -m unittest discover -s tests/agent -v
"""

from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
import json
from multiprocessing import get_context
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import Mock, patch


# Reproduce the imports installed by AgentServer without compiling a SEED host.
ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / 'emuvista/services/AgentService'
clients = ModuleType('emuvista_agent')
clients.__path__ = [str(SERVICE / 'LangChainAgentServer/runtime')]
paths = [ROOT, SERVICE / 'LangChainAgentServer', SERVICE, SERVICE / 'AgentTemplates']
with patch.object(sys, 'path', [*map(str, paths), *sys.path]):
    import PersonaTemplates
    from emuvista import agentsoul
    from emuvista.agentsoul.character_state.needs.model import NeedSignals
    from emuvista.agentsoul.memory.application import memory
    with patch.dict(sys.modules, {'emuvista_agent': clients, 'emuvista_agent.persona': PersonaTemplates}):
        from resident import ObservationFailed, Resident


START = {'source': 'device', 'type': 'started', 'text': 'Device ready', 'event_id': 'boot-1'}
TICK = {'source': 'device', 'type': 'elapsed', 'text': 'Time passed', 'event_id': 'tick-1'}
ACT = {'decision': 'act', 'objective': 'Check my order.'}
WAIT = {'decision': 'wait', 'objective': ''}


def generate(messages, *, response_format):
    """Echo the observed receipt through the real AgentSoul observation pipeline."""
    prompt = messages[-1]['content']
    if prompt.startswith('【本轮观察】'):
        # The current comprehension prompt renders the receipt as a quoted line.
        receipt = json.loads(prompt.split('正文', 1)[1])
        return json.dumps({'items': [receipt]})
    data = json.loads(prompt)
    if 'resident' in data:
        return json.dumps(WAIT if 'R-102' in data['situation'] else ACT)
    if '0' in data:
        receipt = data['0']['result']['result']['receipt']
        return json.dumps({'0': [{'person': 'self', 'name': None, 'time': None, 'content': receipt}]})
    if 'observations' in data:
        return json.dumps({key: row['content'] for key, row in data['observations'].items()})
    if 'beliefs' in data:
        belief, = data['beliefs']
        return json.dumps({'events': [{'event': 'Order', 'description': belief['belief'], 'source': [belief['id']]}]})
    if 'state' in data:
        return json.dumps(data['state'])
    raise AssertionError('Unexpected model request')


def reload_resident(config):
    """Start in a fresh interpreter so no resident memory can leak across the restart."""
    clock = Mock()
    with patch.object(memory, '_local_model') as model:
        model.return_value.embed.side_effect = lambda texts: [[1.0] for _ in texts]
        resident = Resident(config, generate, Mock())
        resident.observe([TICK], clock)
        return clock.call_count, resident.soul._cognition.memory.filter_events_by_person('self')


class LangChainResidentTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.log = Path(directory.name) / 'agent.log'
        self.config = {
            'persona': {'id': 'alice', 'name': 'Alice'}, 'allowed_tools': ['shop.orders'],
            'framework': {'log_path': str(self.log)},
            'soul': {'resident': 'alice', 'checkpoint': str(Path(directory.name) / 'soul.json')},
        }
        self.clock = Mock(side_effect=['2026-01-01T12:00:00+00:00', '2026-01-01T12:01:00+00:00'])
        self.emit = Mock()

    @patch.object(memory, '_local_model')
    def test_action_receipt_wait_and_restart(self, model):
        model.return_value.embed.side_effect = lambda texts: [[1.0] for _ in texts]
        resident = Resident(self.config, generate, self.emit)
        action = resident.observe([START, START], self.clock)
        self.assertEqual(action['objective'], ACT['objective'])
        self.assertIsNone(resident.observe([START], self.clock))
        self.clock.assert_called_once()

        call = {'event': 'tool_call', 'agent': 'alice', 'tool': 'shop.orders',
                'status': 'success', 'result': {'receipt': 'R-102'}}
        self.log.write_text(json.dumps(call) + '\n')
        resident.finish('Activity ended.')
        self.assertIsNone(resident.observe([TICK], self.clock))
        self.assertEqual(self.clock.call_count, 2)
        self.assertEqual([c.kwargs['decision'] for c in self.emit.call_args_list
                          if c.args[0] == 'soul_decision'], ['act', 'wait'])

        with ProcessPoolExecutor(max_workers=1, mp_context=get_context('spawn')) as pool:
            reads, history = pool.submit(reload_resident, self.config).result()
        self.assertEqual(reads, 0)
        self.assertEqual(history['self'][0]['description'], 'R-102')

    def test_invalid_decision_does_not_dispatch_or_consume_event(self):
        model = Mock(return_value='{"decision":"act","objective":""}')
        resident = Resident(self.config, model, self.emit)
        with self.assertRaises(ObservationFailed):
            resident.observe([START], self.clock)
        self.assertEqual([c.args[0] for c in self.emit.call_args_list], ['soul_observing', 'soul_error'])
        self.clock.assert_called_once()
        model.return_value = json.dumps(ACT)
        self.assertEqual(resident.observe([START], self.clock)['objective'], ACT['objective'])

    def test_interrupted_activity_is_unconfirmed_and_private(self):
        self.config['persona']['accounts'] = {'shop': {'password': 'test-private-value'}}
        model = Mock(side_effect=[json.dumps(ACT), json.dumps(WAIT)])
        Resident(self.config, model, self.emit).observe([START], self.clock)
        # The process stopped before the framework confirmed any tool calls.
        restarted = Resident(self.config, model, self.emit)
        self.assertIsNone(restarted.observe([TICK], self.clock))
        self.assertIn('Outcome unconfirmed', str(model.call_args))
        self.assertNotIn('test-private-value', str(model.call_args_list))
        self.assertNotIn('test-private-value', Path(self.config['soul']['checkpoint']).read_text())
        self.config['soul']['resident'] = 'bob'
        with self.assertRaisesRegex(ValueError, 'another resident'):
            Resident(self.config, model, self.emit)

    def test_clock_failure_keeps_the_event_and_does_not_call_the_model(self):
        clock = Mock(side_effect=[TimeoutError, '2026-01-01T12:00:00+00:00'])
        model = Mock(return_value=json.dumps(WAIT))
        resident = Resident(self.config, model, self.emit)
        with self.assertRaises(ObservationFailed):
            resident.observe([START], clock)
        model.assert_not_called()
        self.assertIsNone(resident.observe([START], clock))
        model.assert_called_once()
        self.assertIn('2026-01-01T12:00:00', str(model.call_args))


class AgentSoulTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = {'resident': 'alice', 'checkpoint': str(Path(directory.name) / 'soul.json')}
        self.resident = agentsoul.create()
        self.assertIs(type(self.resident), agentsoul.AgentSoul)
        self.assertEqual(self.resident.load(self.settings), {})

    def test_idle_clock_and_wake(self):
        resident = self.resident
        with patch('requests.Session.request', side_effect=AssertionError('unexpected request')):
            self.assertFalse(resident.advance('2026-01-01T08:00:00+00:00', True)['needs'])
            self.assertEqual(resident.advance('2026-01-01T13:00:00+00:00', True)['needs'], ['hunger'])
            self.assertEqual(resident.advance('2026-01-01T12:59:00+00:00', True), {})
            resident.save(self.settings, {})
            restarted = agentsoul.create()
            restarted.load(self.settings)
            self.assertFalse(restarted.advance('2026-01-01T13:01:00+00:00', True)['needs'])
            self.assertFalse(restarted.advance('2026-01-01T13:30:00+00:00', False)['needs'])
            self.assertEqual(restarted.advance('2026-01-01T13:31:00+00:00', True)['needs'], ['hunger'])
            update = restarted.update('2026-01-01T13:31:01+00:00', None)
        self.assertIn('饿', update)

    def test_relief_rearms_need(self):
        needs = NeedSignals()
        now = datetime.fromisoformat('2026-01-01T08:00:00')
        for score, expected in [(3, ['hunger']), (4, []), (1, []), (3, ['hunger'])]:
            self.assertEqual(needs.check(now, {'hunger': score}, True), expected)

    @patch.object(memory, '_local_model')
    def test_failed_step_can_restore_last_saved_state(self, model):
        model.return_value.embed.side_effect = lambda texts: [[1.0] for _ in texts]
        self.resident.advance('08:00')
        self.resident.save(self.settings, {'seen': [['chat', 'message1']]})
        with patch('requests.Session.request', side_effect=ValueError), patch.dict('os.environ', {
                'LLM_BASE_URL': 'http://model', 'LLM_API_KEY': 'unused', 'LLM_MODEL': 'mock'}):
            with self.assertRaises(ValueError):
                self.resident.update('08:01', [{'person': 'Bob', 'source': 'chat', 'content': 'R-102'}])
        restored = agentsoul.create()
        self.assertEqual(restored.load(self.settings), {'seen': [['chat', 'message1']]})
        self.assertNotIn('R-102', restored.update('08:02', None))

    @patch.object(memory, '_local_model')
    def test_clock_ticks_do_not_consume_residency_or_repeat_events(self, model):
        model.return_value.embed.side_effect = lambda texts: [[1.0] for _ in texts]
        resident = self.resident
        notice = {'source': 'chat', 'id': 'message1', 'records': [
            {'person': 'Bob', 'source': 'chat', 'content': 'R-102'}]}

        def request(method, url, **kwargs):
            self.assertEqual(method, 'POST')
            self.assertEqual(url, 'http://model/chat/completions')
            self.assertEqual(kwargs['json']['model'], 'mock')
            self.assertEqual(kwargs['headers']['Authorization'], 'Bearer mock')
            messages = kwargs['json']['messages']
            self.assertNotIn('居民背景', str(messages))
            self.assertNotIn('test-private', str(messages))
            return Mock(json=lambda: {'choices': [{'message': {'content': generate(messages, response_format=None)}}]})

        times = iter(['2026-01-01T08:00:00+00:00', '2026-01-01T08:10:00+00:00'])
        settings = {'LLM_API_KEY': 'mock', 'LLM_MODEL': 'mock', 'LLM_BASE_URL': 'http://model'}
        with patch.dict('os.environ', settings), patch('requests.Session.request', side_effect=request):
            self.assertIn('R-102', resident.update(next(times), notice['records']))
            for minute in range(1, 8):
                resident.advance(f'2026-01-01T08:0{minute}:00+00:00', True)
            resident.save(self.settings, {'seen': [['chat', 'message1']]})
            restored = agentsoul.create()
            self.assertEqual(restored.load(self.settings)['seen'], [['chat', 'message1']])
            update = restored.update(next(times), None)
        self.assertIn('R-102', update)
