"""Files installed in DeepSeek Harness containers and their Skill directories."""

DSH_RESIDENT_INSTRUCTIONS = (
    '\n\nOpen the matching service Skill to learn its operations and run its scripts with Bash. '
    'Device notifications report observations from your apps. '
    'You may create, change, and cancel your own reminders as the device owner. '
    'Use schedule_create with target this_session to set a reminder for yourself. '
    'When you have nothing else to do, you can finish this activity and wait. '
    'Your home directory is your device workspace. '
    'Use Bash for local commands and sudo for device administration.'
)

DshAgentFileTemplates: dict[str, str] = {}

DshAgentFileTemplates['main.mjs'] = r'''import { receiver } from '../packages/notifications.mjs';
import { randomUUID } from 'node:crypto';
import { addAbortListener } from 'node:events';
import { createRequire } from 'node:module';
import { appendFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const root = join(import.meta.dirname, '..');
export const config = JSON.parse(readFileSync(join(root, 'config.json'), 'utf8'));
const runId = process.env.EMUVISTA_RUN_ID ?? randomUUID();

// Start the SDK, restore the resident's session, and connect its device notifications.
async function main() {
    const {DeepSeekHarness} = await import('@deepseek-ai/dsh-sdk-client');
    const stop = new AbortController();
    for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => stop.abort());

    const provider = process.env.LLM_PROVIDER || (process.env.LLM_BASE_URL ? 'emuvista' : 'openai');
    const model = process.env.LLM_MODEL || (provider === 'deepseek-official' ? 'deepseek-v4-flash' : '');
    if (!model) throw new Error('Set LLM_MODEL in .env');
    if (provider === 'emuvista' && !process.env.LLM_BASE_URL) throw new Error('Set LLM_BASE_URL in .env');

    await using harness = new DeepSeekHarness({
        profile: 'sdk',
        patches: [fileURLToPath(new URL('./dsh.yml', import.meta.url))],
        cwd: process.env.HOME,
        dshHome: config.framework.state_directory,
        env: {...process.env, EMUVISTA_RUN_ID: runId, EMUVISTA_AGENT_LOG: config.framework.log_path,
            LLM_PROVIDER: provider, LLM_MODEL: model,
            NODE_CALLS_PYTHON_IGNORE_SIGINT: '1'},
        provider, model,
    });
    using shutdown = addAbortListener(stop.signal, () => void harness.close().catch(() => {}));
    const sessionId = config.framework.session_id;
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
            if (error.name !== 'JsonRpcResponseError' || error.message !== `session "${sessionId}" not found`) {
                throw error;
            }
            resuming = false;
        }
        emit('resident_started', {mode: 'event-driven', memory: 'dsh-jsonl', resuming});
        // session.run creates the main agent. The SDK remains open for native wakeups.
        const lifetime = harness.client.subscribe(() => false);
        await harness.session(sessionId).run(resuming ? 'Your device restarted. Check past outcomes before acting.'
            : 'Your device is ready. Decide how to spend your time.');
        await lifetime.next();
    } catch (error) {
        if (!stop.signal.aborted) {
            emit('run_failed', {status: 'failed', error: error.message});
            process.exitCode = 1;
        }
    } finally {
        stop.abort();
        if (!process.exitCode) emit('run_finished', {status: 'complete'});
    }
}

export function textContent(message) {
    return message.content.filter(block => block.type === 'text').map(block => block.text).join('');
}

// Use the same message constructor as Schedule, from the installed SDK's dependency tree.
const sdk = createRequire(createRequire(import.meta.url).resolve('@deepseek-ai/dsh-sdk-client'));
const {createUserMessage} = await import(pathToFileURL(sdk.resolve('@deepseek-ai/dsh-llm')).href);
export function deliver(agent, text, source) {
    agent.followup(createUserMessage({content: [{type: 'text', text}], source}));
}

export const inject = ['tools', 'permissionPresets'];

export function apply(ctx) {
    let resident, stop, response = '';
    ctx.on('agent/created', ({agent}) => {
        if (agent.session.id !== config.framework.session_id) return;
        resident = agent;
        ctx.permissionPresets.set(agent.session, 'danger-full-access');
        agent.ctx.tools.restrict({allow: ['skill', 'bash', 'schedule_create', 'schedule_list',
            'schedule_view', 'schedule_edit']});
        stop = new AbortController();
        async function notify({source, type, text, event_id, person}) {
            stop.signal.throwIfAborted();
            const eventId = String(event_id ?? randomUUID());
            const origin = {kind: 'emuvista-app', app: source, eventId};
            if (person) origin.person = person;
            deliver(agent, '[' + source + '] ' + text, origin);
            emit('device_notification', {source, type, text, event_id: eventId});
            return eventId;
        }
        for (const [source, entrypoint] of Object.entries(config.framework.notifications)) {
            void listen(source, entrypoint, notify, stop.signal);
        }
    });
    ctx.on('agent/disposed', ({agent}) => { if (agent === resident) stop.abort(); });
    ctx.on('dispose', () => stop?.abort());

    ctx.on('session/event', (session, {type, data, surfaceOp}) => {
        if (session !== resident?.session) return;
        const cycle = data.turn;
        if (type === 'turn/start') {
            response = '';
            emit('waking', {cycle});
        }
        if (type === 'assistant/message' && surfaceOp === 'append') response = textContent(data.message);
        if (type === 'turn/end') {
            if (data.reason.kind === 'error') emit('moment_failed', {cycle, error: data.reason.error.message});
            else emit('moment_completed', {cycle, message: response});
            emit('resting', {cycle, reason: 'Waiting for the next observation'});
        }
    });
}

async function listen(source, entrypoint, notify, signal) {
    const reportError = error => {
        if (!signal.aborted) emit('notification_failed', {source, error: error.message});
    };
    try {
        const location = pathToFileURL(join(root, 'packages', source, entrypoint));
        const {listen} = await import(location.href);
        const account = config.persona.accounts?.[source];
        if (!account) return;
        const directory = join(config.framework.state_directory, '..');
        await listen({...receiver({source, directory, notify, reportError, signal}),
            directory, identity: config.persona.id, account, clock: config.clock,
            providers: config.tool_config[source]});
    } catch (error) {
        reportError(error);
    }
}

export function emit(event, fields = {}) {
    const observation = {...fields, agent: config.persona.id, event, run_id: runId,
        timestamp: new Date().toISOString()};
    appendFileSync(config.framework.log_path, JSON.stringify(observation) + '\n');
}

// The SDK profile imports the plugin hooks from this file without restarting the process.
if (import.meta.main) await main();
'''

DshAgentFileTemplates['agentsoul.mjs'] = r'''import py from 'node-calls-python';
import { randomUUID } from 'node:crypto';
import { globSync, readFileSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { createInterface } from 'node:readline';
import { Readable } from 'node:stream';
import { setTimeout as delay } from 'node:timers/promises';
import { config, deliver, emit, root, textContent } from './main.mjs';

// Load the same virtual environment and .pth paths as the resident's Skills.
const [packages] = globSync(root + '/venv/lib/python*/site-packages');
await py.call(await py.import('site'), 'addsitedir', packages);
const agentSoul = await py.import('emuvista.agentsoul');

async function readClock(signal) {
    const timeout = AbortSignal.timeout(15000);
    const response = await fetch(config.clock + '/time', {
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
    if (!response.ok) throw new Error('Clock HTTP ' + response.status);
    return (await response.json()).time;
}

async function watchClock(agent, advance, signal) {
    while (!signal.aborted) {
        try {
            const response = await fetch(config.clock + '/ticks', {signal});
            if (!response.ok) throw new Error('Clock HTTP ' + response.status);
            for await (const line of createInterface({input: Readable.fromWeb(response.body)})) {
                const {time} = JSON.parse(line);
                const {stimulus, needs, woke} = await advance(time);
                if (woke && !signal.aborted) {
                    deliver(agent, '我已经睡够了，自然醒来并起床了。', {kind: 'emuvista-wake'});
                    emit('soul_natural_wake', {simulation_time: time});
                } else if (stimulus && !signal.aborted && agent.status === 'idle') {
                    deliver(agent, stimulus, {kind: 'emuvista-need', needs});
                    emit('soul_stimulus', {simulation_time: time, needs});
                }
            }
        } catch (error) {
            if (!signal.aborted) emit('notification_failed', {source: 'clock', error: error.message});
        }
        await delay(5000, undefined, {signal}).catch(() => {});
    }
}

function notice(message) {
    const {kind, app, person, eventId} = message.source;
    if (kind !== 'schedule' && kind !== 'emuvista-app') return;
    const source = app ?? 'schedule';
    const text = textContent(message);
    if (kind === 'schedule') emit('reminder_received', {text, source, event_id: message.id});
    return {source, id: eventId ?? message.id, records: [
        person ? {source, person, content: text} : {source, text},
    ]};
}

function runsGame(command) {
    // A resident can combine commands or use G=…/scripts/game.py; $G command …
    return /scripts\/game\.py\s+command\b/.test(command) ||
        /\b([A-Za-z_]\w*)=["']?[^\s;]*scripts\/game\.py["']?[;\s][\s\S]*?\$\1["']?\s+command\b/.test(command);
}

function physicalEvents(result) {
    if (!config.tool_config?.game) return [];
    const events = [];
    for (let reply of typeof result === 'string' ? result.split('\n') : [result]) {
        if (typeof reply === 'string') {
            try { reply = JSON.parse(reply); } catch { continue; }
        }
        if (reply?.action_status === 'completed' && reply.physical_event) events.push(reply.physical_event);
    }
    return events;
}

// A long Bash call can return a placeholder, then deliver its real stdout as a job notice.
// Accept only the SDK's background game job, never ordinary chat, email or runtime context.
function backgroundReceipt(message) {
    if (message?.source?.kind !== 'tool-jobs' || message.source.form !== 'notice') return;
    const text = textContent(message);
    const header = text.split('\n', 1)[0];
    if (!/^background job \S+ \(bash:/.test(header) || !runsGame(header)) return;
    const physical = physicalEvents(text);
    if (physical.length) return {source: 'tool-jobs', id: message.id, physical, records: []};
}

// Forward the action name and original result, excluding shell commands and Skill instructions.
function receipt(call, message) {
    const action = {source: call.name, person: 'self', origin: 'previous_actions',
        content: '尝试执行 ' + call.name};
    let result = textContent(message);
    let gameCommand = call.name === 'game.command';
    if (call.name === 'bash') {
        let command;
        try { command = JSON.parse(call.arguments)?.command; }
        catch { return; }
        if (typeof command !== 'string') return;
        gameCommand = runsGame(command);
        const match = command.match(/scripts\/([\w-]+)\.py\s+([\w-]+)/);
        if (!match && !gameCommand) return;
        call.name = match ? match[1] + '.' + match[2] : 'game.command';
        action.source = match ? match[1] : 'game';
        action.content = '尝试执行 ' + call.name;
        try { result = JSON.parse(result); }
        catch { /* Keep the output of non-JSON commands. */ }
    }
    const physical = gameCommand && !message.isError ? physicalEvents(result) : [];
    return {source: 'tool', id: message.toolCallId, physical, records: [action,
        {tool: call.name, result: {failed: message.isError, output: result}}]};
}

export const inject = ['systemPrompt', 'tools'];

export async function apply(ctx) {
    let soul, seen;
    async function restore() {
        soul = await py.create(agentSoul, 'create', Boolean(config.tool_config?.game), config.soul?.initial_hunger ?? 0);
        const progress = await py.call(soul, 'load', config.soul);
        seen = progress.seen ?? [];
    }
    await restore();
    let resident, stop, reference = '';
    const calls = new Map();
    const pending = [];
    ctx.systemPrompt.context({
        name: 'emuvista-cognition', order: 1000, required: true, interpolate: false,
        text: ({session}) => session === resident?.session ? reference : '',
    });

    // Serialize clock ticks and steps, including the fresh clock read for each step.
    let queue = Promise.resolve();
    function run(operation) {
        const result = queue.then(operation).catch(async error => {
            // Discard partial observations and their uncommitted event IDs together.
            await restore();
            if (error instanceof Error) throw error;
            // Keep the AgentSoul call site, without exposing the Python traceback or request.
            const frames = String(error).matchAll(/File "[^"]*\/agentsoul\/([\w/]+)\.py", line \d+, in (\w+)/g);
            const stage = [...frames].findLast(([, file]) => file !== 'llm');
            const detail = stage ? ` at ${stage[1]}.${stage[2]}` : '';
            throw new Error(errorName(error) + detail);
        });
        queue = result.catch(() => {});
        return result;
    }

    function errorName(error) {
        return String(error).trim().split('\n').at(-1).split(':')[0];
    }

    // CLI output only signals that an event occurred. Consume private receipts in
    // order and keep them until the checkpoint records their deduplication keys.
    async function applyPhysical(time) {
        if (!config.tool_config?.game) return;
        const folder = join(dirname(config.soul.checkpoint), 'game-events');
        const files = globSync('*.json', {cwd: folder}).sort();
        if (!files.length) return;
        for (const file of files) {
            const event = JSON.parse(readFileSync(join(folder, file), 'utf8'));
            try {
                await py.call(soul, 'apply_physical_event', time, event);
            } catch (error) {
                if (errorName(error) !== 'ValueError') throw error;
                emit('soul_error', {error: 'Invalid physical event', event_id: event.event_id});
            }
        }
        await py.call(soul, 'save', config.soul, {seen});
        for (const file of files) rmSync(join(folder, file), {force: true});
    }

    async function update(time, events) {
        const records = [];
        for (const event of events) {
            if (seen.some(([source, id]) => source === event.source && id === event.id)) continue;
            seen.push([event.source, event.id]);
            records.push(...event.records);
        }
        seen = seen.slice(-512);
        const observe = () => py.call(soul, 'update', time, records.length ? records : null);
        let prompt, retried = false;
        try {
            prompt = await observe();
        } catch (error) {
            // An unfinished observation can only resume with the same time and input.
            if (errorName(error) !== 'ValueError') throw error;
            retried = true;
            prompt = await observe();
        }
        await py.call(soul, 'save', config.soul, {seen});
        return {time, prompt, records: records.length, retried};
    }

    // Read the live Python property, including after checkpoint restore.
    const sleeping = () => config.tool_config?.game && py.call(soul, '__getattribute__', 'sleeping');

    async function wakeResident(time, signal) {
        // Run inside the same queue as manual receipts, even while the agent is busy.
        const response = await fetch(config.tool_config.game.game.url + '/command', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({command: 'wake'}),
            signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
        });
        if (!response.ok) throw new Error('Wake HTTP ' + response.status);
        const reply = await response.json();
        const event = reply.physical_event;
        if (reply.action_status !== 'completed' || event?.type !== 'wake') return false;
        const applied = await py.call(soul, 'apply_physical_event', time, event);
        if (applied) await py.call(soul, 'save', config.soul, {seen});
        return applied;
    }

    ctx.on('agent/created', ({agent}) => {
        if (agent.session.id !== config.framework.session_id) return;
        resident = agent;
        stop = new AbortController();
        const advance = time => run(async () => {
            const state = await py.call(soul, 'advance', time, agent.status === 'idle');
            if (state.natural_wake) return {woke: await wakeResident(time, stop.signal)};
            if (state.first || state.stimulus) await py.call(soul, 'save', config.soul, {seen});
            return state;
        });
        void watchClock(agent, advance, stop.signal);
    });
    ctx.on('agent/disposed', ({agent}) => { if (agent === resident) stop.abort(); });
    ctx.on('dispose', () => stop?.abort());

    function enqueue(item) {
        if (!item) return;
        // A spliced job notice can appear again in the next step's input.
        if (item.source === 'tool-jobs' && (
            pending.some(e => e.source === item.source && e.id === item.id) ||
            seen.some(([source, id]) => source === item.source && id === item.id)
        )) return;
        pending.push(item);
        if (item.physical.length) {
            void run(async () => {
                await applyPhysical(await readClock(stop.signal));
                item.physical = [];
            }).catch(error => emit('soul_error', {error: error.message}));
        }
    }

    ctx.on('session/event', (session, {type, data, surfaceOp}) => {
        if (session !== resident?.session) return;
        if (type === 'tool/call' && data.name !== 'skill') calls.set(data.callId, data);
        if (type === 'tool/result' && surfaceOp === 'append') {
            const id = data.message.toolCallId;
            const call = calls.get(id);
            calls.delete(id);
            if (call) enqueue(receipt({...call}, data.message));
        }
        if (type === 'agent/inbox/spliced') {
            // Apply on arrival, even while idle. A redelivered event retains its event_id.
            for (const message of data.inserted ?? []) enqueue(backgroundReceipt(message));
        }
    });

    // DSH runs tool calls serially. A sleep receipt can arrive halfway through a batch.
    ctx.on('tools/pre-execute', async (exec, next) => {
        if (exec.agent !== resident || !config.tool_config?.game) return next();
        await queue;
        if (await sleeping() || pending.some(item => item.physical?.some(e => e.type === 'sleep'))) {
            return {kind: 'deny', reason: '已经入睡，本轮剩余操作已停止。'};
        }
        return next();
    });

    async function resumeQueuedTurn(agent, signal) {
        // A rejected step parks even follow-ups already queued during this turn.
        await agent.whenIdle();
        if (signal.aborted || agent.status !== 'idle') return;
        const last = agent.inbox.nextTurn.at(-1);
        if (last && agent.inbox.remove(last.id)) agent.followup(last);
    }

    // The runtime context provider is refreshed after pre-step, just before request admission.
    ctx.on('agent/pre-step', async ({agent, messages, turn, step, signal}, next) => {
        const decision = await next();
        if (agent !== resident || decision.kind === 'reject') return decision;
        signal.throwIfAborted();
        // A session restored after delivery may only see the queued message here.
        const receipts = messages.map(backgroundReceipt);
        for (const item of receipts) enqueue(item);
        // A background sleep completion may itself open a turn. It is not a wake-up.
        const sleepOnly = messages.length > 0 && receipts.every(item =>
            item?.physical.some(event => event.type === 'sleep'));
        const notices = messages.map(notice).filter(Boolean);
        // Each step owns its inputs. Later receipts belong to the next step, even on timeout.
        const events = pending.splice(0).concat(notices);
        const meta = {observation_id: randomUUID(), turn, step,
            sources: [...new Set(notices.map(item => item.source))],
            feedback_count: events.filter(item => item.source === 'tool').length};
        reference = '';
        const started = performance.now();
        let admitted = false;
        try {
            const outcome = await run(async () => {
                const time = await readClock(signal);
                // Retry unfinished handoffs before deciding whether this step may run.
                await applyPhysical(time);
                for (const event of events) {
                    if (event.physical) event.physical = [];
                }
                if (await sleeping()) {
                    if (step > 1 || sleepOnly) return null;
                    if (!await wakeResident(time, signal)) throw new Error('Game did not confirm wake');
                    reference = '你已醒来并起床。\n';
                    emit('soul_wake', {turn, simulation_time: time});
                }
                admitted = true;
                emit('soul_observing', meta);
                return update(time, events);
            });
            if (!outcome) {
                // A sleep guard blocked admission. No observation has consumed these inputs.
                pending.unshift(...events);
                void resumeQueuedTurn(agent, stop.signal).catch(error => emit('soul_error', {error: error.message}));
                return {kind: 'reject'};
            }
            const {time, prompt, records, retried} = outcome;
            reference += prompt;
            emit('soul_updated', {...meta, simulation_time: time, records, retried});
        } catch (error) {
            // Never replay a failed observation. Preserve only inputs blocked before admission.
            emit('soul_error', {...meta, error: error.message, elapsed_ms: Math.round(performance.now() - started),
                event_ids: events.map(({source, id}) => [source, id])});
            if (!admitted && config.tool_config?.game) {
                pending.unshift(...events);
                return {kind: 'reject'};
            }
        }
        return decision;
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

- id: llm-deepseek
  disabled: !!js process.env.LLM_PROVIDER !== 'deepseek-official'
  config:
    apiKeyEnv: LLM_API_KEY
    baseURL: !!js process.env.LLM_BASE_URL || undefined

- id: agent-loop
  config:
    maxParallelToolCalls: 1

- insert:
    - id: emuvista-provider
      name: '@deepseek-ai/dsh-llm-pi-ai/provider'
      disabled: !!js process.env.LLM_PROVIDER === 'deepseek-official'
      config:
        provider: !!js process.env.LLM_PROVIDER
        apiKeyEnv: LLM_API_KEY
        baseURL: !!js process.env.LLM_BASE_URL || undefined
        api: !!js "process.env.LLM_PROVIDER === 'emuvista' ? 'openai-completions' : undefined"
        models: !!js "process.env.LLM_PROVIDER === 'emuvista' ? [{id: process.env.LLM_MODEL}] : undefined"

    - id: emuvista-main
      name: ./main.mjs

    - id: agentsoul
      name: ./agentsoul.mjs
'''
