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
import { randomUUID } from 'node:crypto';
import { addAbortListener } from 'node:events';
import { appendFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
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
    let sources;
    try {
        emit('run_started', {framework: 'dsh'});
        const sessionId = config.framework.session_id;
        const client = harness.client;
        const events = client.subscribe(event => event.params?.sessionId === sessionId);
        const notify = async ({source, type, text, event_id}) => {
            stop.signal.throwIfAborted();
            if (![source, type, text].every(value => typeof value === 'string' && value.trim())
                || (event_id !== undefined && typeof event_id !== 'string')) {
                throw new TypeError('A notification requires source, type and text');
            }
            text = redact(text.replace(/\s+/g, ' ')).slice(0, 320);
            const messageId = await client.prompt(sessionId, [{type: 'text',
                text: '[Device notification]\n' + JSON.stringify({source, type, text, event_id})}]);
            emit('device_notification', {source, type, text, event_id, message_id: messageId});
            return messageId;
        };

        stop.signal.throwIfAborted();
        await harness.start();
        let resuming = true;
        try {
            const session = await harness.resumeSession(sessionId);
            if ((await session.getWorkingDirectory()) !== process.env.HOME) {
                await session.setWorkingDirectory(process.env.HOME);
            }
        } catch (error) {
            // This SDK revision sends persistence errors as JSON-RPC messages.
            if (error.name !== 'JsonRpcResponseError' || error.message !== `session "$${sessionId}" not found`) {
                throw error;
            }
            resuming = false;
        }
        emit('resident_started', {mode: 'event-driven', memory: 'dsh-jsonl', resuming});
        if (!resuming) {
            await notify({source: 'device', type: 'started', text: 'Your device has finished starting up.'});
        }
        sources = Promise.all(Object.entries(config.framework.notifications).map(([source, entrypoint]) =>
            listen(source, entrypoint, notify, stop.signal)));
        await monitorSession(events);
    } catch (error) {
        if (!stop.signal.aborted) {
            emit('run_failed', {status: 'failed', error: error.message});
            process.exitCode = 1;
        }
    } finally {
        stop.abort();
        await sources;
        if (!process.exitCode) emit('run_finished', {status: 'complete'});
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

// Translate native SDK activity into E99 Monitor events.
async function monitorSession(events) {
    const waiting = {reason: 'Waiting for a device notification or a scheduled reminder'};
    let cycle = 0;
    let reply = '';
    emit('resting', waiting);
    for await (const notification of events) {
        if (notification.method === 'session.status' && notification.params.status === 'idle') {
            emit('resting', {...waiting, cycle});
        } else if (notification.method === 'session.event') {
            const {type, data} = notification.params.event;
            if (type === 'turn/start') {
                reply = '';
                emit('waking', {cycle: ++cycle});
            } else if (type === 'user/message' && data.source?.kind === 'schedule') {
                emit('reminder_received', {cycle, source: 'schedule'});
            } else if (type === 'assistant/message') {
                reply = data.message.content.filter(block => block.type === 'text')
                    .map(block => block.text).join('');
            } else if (type === 'turn/end') {
                const failure = data.reason.kind === 'error' ? data.reason.error : null;
                if (failure?.code === 'MISSING_CREDENTIAL') throw new Error(failure.message);
                if (failure) emit('moment_failed', {cycle, error: failure.message});
                else emit('moment_completed', {cycle, message: reply});
            }
        }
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
        .replace(/(\b(?:verification|security|login|one[- ]time)\s+code\s*(?:is\s*)?[:：]?\s*)([a-z0-9]{4,12})\b/gi,
            '$$1[redacted]');
}

// The SDK profile imports the plugin hooks from this file without restarting the process.
if (import.meta.main) await main();
'''

DshAgentFileTemplates['clock.mjs'] = r'''import { config, emit } from './main.mjs';

export const inject = ['systemPrompt'];

export function apply(ctx) {
    ctx.on('system-prompt/assemble', async (_assembly, scope, next) => {
        const assembly = await next();
        if (!scope.agent) return assembly;
        const response = await fetch(config.clock + '/time', {signal: AbortSignal.timeout(5000)});
        if (!response.ok) throw new Error('World clock is unavailable');
        const {time} = await response.json();
        emit('time_observed', {time});
        assembly.sections.push({name: 'emuvista:clock', order: 200, text: 'The simulation clock reads ' + time + '.',
            interpolate: false});
        return assembly;
    });
}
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
    - id: emuvista-clock
      name: ./clock.mjs
'''
