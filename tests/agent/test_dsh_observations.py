"""Exercise the generated DSH hooks offline with a failing Python bridge."""

from pathlib import Path
from runpy import run_path
from shutil import which
from subprocess import check_output, run
import unittest


@unittest.skipUnless(which('node') and int(check_output(
    ['node', '-p', 'process.versions.node.split(".")[0]'])) >= 24, 'Requires Node.js 24')
class DshObservationTests(unittest.TestCase):
    def test_timeout_isolated_to_one_step(self):
        templates = Path(__file__).resolve().parents[2] / 'emuvista/services/AgentService/AgentTemplates'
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
