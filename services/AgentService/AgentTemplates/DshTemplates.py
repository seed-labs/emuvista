"""Files installed in DeepSeek Harness containers and their Skill directories."""

from typing import Dict

DSH_RESIDENT_INSTRUCTIONS = (
    '\n\nOpen the matching service Skill to learn its operations and run its scripts with Bash. '
    'Device notifications report observations from your apps. '
    'You may create, change, and cancel your own reminders as the device owner. '
    'Use schedule_create with target this_session to set a reminder for yourself. '
    'When you have nothing else to do, you can finish this activity and wait. '
    'Your home directory is your device workspace. '
    'Use Bash for local commands and sudo for device administration.'
)

DshAgentFileTemplates: Dict[str, str] = {}

DshAgentFileTemplates['main.mjs'] = r'''import { receiver } from '../packages/notifications.mjs';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { createInterface } from 'node:readline';
import { addAbortListener } from 'node:events';
import { appendFileSync, existsSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const config = JSON.parse(readFileSync('/etc/emuvista-agent/config.json', 'utf8'));
const runId = process.env.EMUVISTA_RUN_ID ?? randomUUID();

// Start the SDK, restore the resident's session, and connect its device notifications.
async function main() {
    const {DeepSeekHarness} = await import('@deepseek-ai/dsh-sdk-client');
    const stop = new AbortController();
    for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => stop.abort());

    await using harness = new DeepSeekHarness({
        profile: 'sdk',
        patches: [fileURLToPath(new URL('./dsh.yml', import.meta.url))],
        cwd: process.env.HOME,
        dshHome: config.framework.state_directory,
        env: {...process.env, EMUVISTA_RUN_ID: runId},
        provider: ${llm_provider},
        model: ${llm_model},
    });
    using shutdown = addAbortListener(stop.signal, () => void harness.close().catch(() => {}));
    const sessionId = config.framework.session_id;
    // A restored reminder can arrive during start(), before resumeSession returns.
    const reminders = harness.client.subscribe(event => event.params?.sessionId === sessionId
        && event.method === 'session.event' && event.params.event.type === 'agent/inbox/spliced');
    let sources, soul;
    try {
        emit('run_started', {framework: 'dsh'});
        await harness.start();
        let resuming = true;
        try {
            const session = await harness.resumeSession(sessionId);
            if ((await session.getWorkingDirectory()) !== process.env.HOME) {
                await session.setWorkingDirectory(process.env.HOME);
            }
        } catch (error) {
            if (error.name !== 'JsonRpcResponseError' || error.message !== `session "$${sessionId}" not found`) {
                throw error;
            }
            resuming = false;
        }
        emit('resident_started', {mode: 'event-driven', memory: 'dsh-jsonl', resuming});
        const session = harness.session(sessionId);
        soul = spawn(join(config.root, 'venv/bin/python'), ['-u', join(config.root, 'resident.py')],
            {stdio: ['pipe', 'pipe', 'inherit']});
        soul.on('error', () => emit('soul_error', {error: 'Could not start AgentSoul'}));
        soul.stdin.on('error', () => soul.kill());
        using terminate = addAbortListener(stop.signal, () => soul.kill());

        // Coalesce events that arrive during a decision or an action. Never overlap two activities.
        const inbox = join(config.framework.state_directory, '..', 'inbox.json');
        const pending = existsSync(inbox) ? JSON.parse(readFileSync(inbox, 'utf8')) : [];
        function saveInbox() {
            writeFileSync(inbox + '.tmp', JSON.stringify(pending), {mode: 0o600});
            renameSync(inbox + '.tmp', inbox);
        }
        let batch = 0;
        function observe() {
            if (batch || !pending.length || stop.signal.aborted) return;
            batch = pending.length;
            soul.stdin.write(JSON.stringify({events: pending}) + '\n');
        }
        async function notify({source, type, text, event_id, person}) {
            stop.signal.throwIfAborted();
            if (![source, type, text].every(value => typeof value === 'string' && value.trim())) {
                throw new TypeError('A notification requires source, type and text');
            }
            const item = {source, type, text: redact(text.replace(/\s+/g, ' ')).slice(0, 640),
                event_id: redact(String(event_id ?? randomUUID())), person: redact(person?.trim())};
            pending.push(item);
            // The app can advance its own cursor as soon as the device has accepted the message.
            saveInbox();
            emit(source === 'schedule' ? 'reminder_received' : 'device_notification', item);
            observe();
            return item.event_id;
        }
        async function receiveReminders() {
            for await (const event of reminders) {
                for (const message of event.params.event.data.inserted ?? []) {
                    if (message.source?.kind === 'schedule') {
                        await notify({source: 'schedule', type: 'due', event_id: message.id,
                            text: textContent(message)});
                    }
                }
            }
        }
        async function runDecisions() {
            let cycle = 0;
            const backoff = [5000, 15000, 60000];
            let failures = 0;
            for await (const line of createInterface({input: soul.stdout})) {
                const {event, action, retry, ...fields} = JSON.parse(line);
                if (event) {
                    emit(event, fields);
                    continue;
                }
                // Only retry an observation. Once an intention is committed, never replay it.
                if (retry) {
                    if (failures < backoff.length) {
                        await delay(backoff[failures++], undefined, {signal: stop.signal});
                    } else if (pending.length === batch) {
                        failures = batch = 0;
                        continue;
                    }
                } else {
                    failures = 0;
                    pending.splice(0, batch);
                    saveInbox();
                }
                if (action) {
                    const feedback = await execute(session, action, ++cycle);
                    soul.stdin.write(JSON.stringify(feedback) + '\n');
                    emit('resting', {cycle, reason: 'Waiting for the next observation'});
                }
                batch = 0;
                observe();
            }
        }

        await notify({source: 'device', type: 'started', text: resuming
            ? 'Your device restarted. Previous activities may already be complete.'
            : 'Your device has finished starting up.'});
        sources = Promise.all(Object.entries(config.framework.notifications).map(([source, entrypoint]) =>
            listen(source, entrypoint, notify, stop.signal)));
        await Promise.race([runDecisions(), receiveReminders()]);
        if (!stop.signal.aborted) throw new Error('AgentSoul or the DSH event stream stopped');
    } catch (error) {
        if (!stop.signal.aborted) {
            emit('run_failed', {status: 'failed', error: error.message});
            process.exitCode = 1;
        }
    } finally {
        stop.abort();
        soul?.kill();
        reminders.close();
        await sources;
        if (!process.exitCode) emit('run_finished', {status: 'complete'});
    }
}

function textContent(message) {
    return message.content.filter(block => block.type === 'text').map(block => block.text).join('');
}

// Session.run waits for this input's receipt and the following idle boundary.
async function execute(session, action, cycle) {
    emit('waking', {cycle, observation_id: action.observation_id});
    const receipts = [];
    try {
        const result = await session.run([{type: 'text', text: action.objective}]);
        const names = new Map();
        for (const {type, data} of result.events) {
            if (type === 'tool/call') names.set(data.callId, data.name);
            if (type === 'tool/result') {
                const name = names.get(data.message.toolCallId);
                if (name?.startsWith('schedule_')) {
                    receipts.push({tool: name, result: {failed: data.message.isError,
                        text: redact(textContent(data.message)).slice(0, 800)}});
                }
            }
            if (type === 'turn/end' && data.reason.kind === 'error') throw new Error(data.reason.error.message);
        }
        emit('moment_completed', {cycle, message: result.finalResponse});
        return {outcome: 'Activity ended. Only receipts confirm changes.', receipts};
    } catch (error) {
        emit('moment_failed', {cycle, error: error.message});
        return {outcome: 'Execution interrupted. Verify the outcome before retrying.', receipts};
    }
}

// Configure the DSH child before its SDK starts accepting inputs.
export const inject = ['tools', 'permissionPresets', 'shellEnv'];

export function apply(ctx) {
    ctx.shellEnv.register({
        name: 'emuvista-observation',
        variables: {DSH_EMUVISTA_RUN_ID: {description: 'Current EmuVista observation run.'}},
        resolve: () => ({DSH_EMUVISTA_RUN_ID: runId}),
    });
    // Native timers keep their schedule. Only AgentSoul may turn a reminder into an action.
    ctx.on('agent/pre-step', async ({messages}, next) => {
        const ordinary = message => message.source?.kind !== 'schedule';
        if (messages.length && !messages.some(ordinary)) return {kind: 'reject'};
        const step = await next();
        return step.kind === 'enter' ? {...step, messages: step.messages.filter(ordinary)} : step;
    });
    ctx.on('agent/created', ({agent}) => {
        // Resumed sessions may still carry the old workspace-write preset.
        ctx.permissionPresets.set(agent.session, 'danger-full-access');
        agent.ctx.tools.restrict({allow: ['skill', 'bash', 'schedule_create', 'schedule_list',
            'schedule_view', 'schedule_edit']});
    });
}

async function listen(source, entrypoint, notify, signal) {
    const reportError = error => {
        if (!signal.aborted) emit('notification_failed', {source, error: error.message});
    };
    try {
        const location = pathToFileURL(join(config.root, 'packages', source, entrypoint));
        const {listen} = await import(location.href);
        const account = config.persona.accounts?.[source];
        if (!account) return;
        const directory = join(config.framework.state_directory, '..');
        await listen({...receiver({source, directory, notify, reportError, signal}),
            directory, identity: config.identity, account, email: account.email ?? config.persona.email, clock: config.clock,
            providers: config.tool_config[source]});
    } catch (error) {
        reportError(error);
    }
}

export function emit(event, fields = {}) {
    const details = Object.fromEntries(Object.entries(fields).map(([key, value]) => [key, redact(value)]));
    const observation = {...details, agent: config.identity, event, run_id: runId,
        timestamp: new Date().toISOString()};
    appendFileSync(config.framework.log_path, JSON.stringify(observation) + '\n');
}

function secretValues(value) {
    if (!value || typeof value !== 'object') return [];
    return Object.entries(value).flatMap(([key, item]) => {
        if (/password|secret|token|api.?key/i.test(key) && typeof item === 'string') return [item];
        return secretValues(item);
    });
}

const secrets = [process.env.LLM_API_KEY, ...secretValues(config.persona),
    ...secretValues(config.tool_config)].filter(Boolean).sort((a, b) => b.length - a.length);

function redact(value) {
    if (typeof value !== 'string') return value;
    for (const secret of secrets) value = value.replaceAll(secret, '[redacted]');
    return value.replace(/\b(Bearer|Basic)\s+\S+/gi, '$$1 [redacted]')
        .replace(/((?:\b(?:verification|security|login|one[- ]time)\s+code|\botp|\bpasscode|验证码|动态码)\s*(?:is\s*|为\s*)?[:：]?\s*)([a-z0-9]{4,12})\b/gi,
            '$$1[redacted]');
}

// The SDK profile imports the plugin hooks from this file without restarting the process.
if (import.meta.main) await main();
'''

DshAgentFileTemplates['dsh.yml'] = r'''# E99 configuration for the official SDK profile.
- id: system-prompt
  config:
    includeHarnessIdentity: false
    includeRuntimeContext: false
    personaPrefix: ${persona_prefix}

- id: time-context
  disabled: true

- id: ${model_plugin}
  config:
${model_config}

- id: agent-loop
  config:
    maxParallelToolCalls: 1

- insert:
    - id: emuvista-main
      name: ./main.mjs
'''
