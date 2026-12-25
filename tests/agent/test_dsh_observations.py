"""Exercise the generated DSH hooks offline with a failing Python bridge."""

import json
from pathlib import Path
from runpy import run_path
from shutil import which
from subprocess import check_output, run
import unittest


SERVICE = Path(__file__).resolve().parents[2] / 'emuvista/services/AgentService'
SkillReceipts = run_path(str(SERVICE / 'skill_calls.py'))['SkillReceipts']


class SkillReceiptTests(unittest.TestCase):
    def observe(self, command, result):
        return SkillReceipts().observations([{
            'call_id': 'one', 'tool': 'bash', 'status': 'success',
            'arguments': json.dumps({'command': command}), 'result': result,
        }])

    def test_one_call_can_return_several_actions(self):
        events = self.observe(
            """scripts/email.py inbox; scripts/game.py command --args '{"command":"buy bread"}'""",
            '{"messages":[]}\n{"action_status":"denied"}')
        event, = events
        self.assertEqual(event['id'], 'one')
        action, inbox, purchase, receipt = event['records']
        self.assertEqual((action['source'], purchase['source']), ('email', 'game'))
        self.assertEqual((inbox['tool'], receipt['tool']), ('email.inbox', 'game.buy'))
        self.assertEqual(inbox['result'], {'status': 'success', 'output': {'messages': []}})
        self.assertEqual(receipt['result']['status'], 'denied')

    def test_ambiguous_results_and_non_skill_commands(self):
        event, = self.observe('scripts/chat.py read && scripts/email.py send', 'partial')
        record, = event['records']
        self.assertEqual(record['result']['status'], 'unknown')
        self.assertEqual(record['result']['tools'], ['chat.read', 'email.send'])
        self.assertEqual(self.observe('cat scripts/email.py', 'script source'), [])
        self.assertEqual(self.observe('cat > notes.md', ''), [])
        self.assertNotIn('private', str(self.observe('echo private | scripts/payment.py login', '{}')))


@unittest.skipUnless(which('node') and int(check_output(
    ['node', '-p', 'process.versions.node.split(".")[0]'])) >= 24, 'Requires Node.js 24')
class DshObservationTests(unittest.TestCase):
    def test_timeout_isolated_to_one_step(self):
        templates = SERVICE / 'AgentTemplates'
        plugin = run_path(str(templates / 'DshTemplates.py'))['DshAgentFileTemplates']['agentsoul.mjs']
        plugin = plugin.replace("import py from 'node-calls-python';", '')
        plugin = plugin.replace("import { config, deliver, emit, root, textContent } from './main.mjs';", '')
        script = r"""
import assert from 'node:assert/strict';
const config = {framework: {session_id: 'test'}, clock: 'clock'};
const root = '/unused', textContent = message => message.text;
const log = [], emit = (kind, data) => log.push({kind, ...data});
const py = {
    import: () => ({}), create: () => ({}),
    call(_, method, time, records) {
        if (method === 'load') return {};
        if (method === 'observations') return time.map(call => ({
            id: call.call_id, source: 'tool', records: [{tool: call.tool, result: {output: call.result}}]
        }));
        if (method !== 'update') return;
        if (records.some(record => record.text === 'first')) {
            throw '  File "/agentsoul/observation/perception.py", line 1, in extract\nrequests.exceptions.ReadTimeout: private';
        }
        return records.at(-1).result.output;
    },
};
globalThis.fetch = async url => url.endsWith('/ticks') ? new Promise(() => {}) :
    {ok: true, json: async () => ({time: '08:01'})};
""" + plugin + r"""
const hooks = {}, agent = {session: {id: 'test'}};
let context;
await apply({on: (name, handler) => hooks[name] = handler, systemPrompt: {context: c => context = c}});
hooks['agent/created']({agent});
const step = messages => hooks['agent/pre-step'](
    {agent, messages, signal: new AbortController().signal}, async () => ({kind: 'continue'}));
const event = (type, data) => hooks['session/event'](agent.session, {type, data, surfaceOp: 'append'});
const first = step([{source: {kind: 'emuvista-app', app: 'chat', eventId: 'a'}, text: 'first'}]);
await Promise.resolve();
event('tool/call', {callId: 'b', name: 'schedule_list'});
event('tool/result', {message: {toolCallId: 'b', text: 'second'}});
assert.equal((await first).kind, 'continue');
assert.equal(log.at(-1).error, 'requests.exceptions.ReadTimeout at observation/perception.extract');
assert.deepEqual(log.at(-1).event_ids, [['chat', 'a']]);
assert.equal(context.text(agent), '');
await step([]);
assert.equal(log.at(-1).kind, 'soul_updated');
assert.equal(log.at(-1).feedback_count, 1);
assert.equal(context.text(agent), 'second');
hooks.dispose();
"""
        run(['node', '--input-type=module'], input=script, text=True, check=True, timeout=10)
