"""Generate the DeepSeek Harness configuration for one resident."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
from string import Template
from textwrap import indent
from typing import Dict

import yaml

from seedemu.compiler import DockerImage, Platform
from seedemu.core import BaseSystem, SystemProfile

from ..AgentServer import AgentServer, CONFIG, DATA, LOG, ROOT
from ..runtime.emuvista_agent.events import JsonEvents
from ..runtime.emuvista_agent.launch import read_environment
from ..runtime.emuvista_agent.resident import build_system_prompt

DSH_VERSION = '0.2.3-alpha.4'
DSH_INSTALL_COMMAND = (
    'npm install --global '
    '--allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,@google/genai,protobufjs '
    f'@deepseek-ai/dsh-sdk-client@{DSH_VERSION}'
)
DSH_PROFILE = SystemProfile('emuvista-dsh', subset=BaseSystem.DEFAULT)
DSH_DOCKER_IMAGES = {
    platform: {DSH_PROFILE: DockerImage('node:24.22.3-bookworm-slim', [])}
    for platform in Platform
}

DshAgentFileTemplates: Dict[str, str] = {}

DshAgentFileTemplates['main.mjs'] = r'''import { randomUUID } from 'node:crypto';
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
            const messageId = await client.prompt(sessionId, [{type: 'text',
                text: '[Device notification]\n' + JSON.stringify({source, type, text, event_id})}]);
            emit('device_notification', {source, type, event_id, message_id: messageId});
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
export const inject = ['tools', 'permissionPresets'];

export function apply(ctx) {
    ctx.on('agent/created', ({agent}) => {
        // Resumed sessions may still carry the old workspace-write preset.
        ctx.permissionPresets.set(agent.session, 'danger-full-access');
        agent.ctx.tools.restrict({allow: ['skill', 'bash', 'schedule_create', 'schedule_list',
            'schedule_view', 'schedule_edit', 'mcp__emuvista__load_tools']});
    });
}

async function listen(source, entrypoint, notify, signal) {
    const reportError = error => {
        if (!signal.aborted) emit('notification_failed', {source, error: error.message});
    };
    try {
        const location = pathToFileURL(join(config.root, 'packages', source, entrypoint));
        const receiver = await import(location.href);
        await receiver.listen({account: config.persona.accounts?.[source], providers: config.tool_config[source],
            notify, reportError, signal});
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
    - id: emuvista-tools
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: emuvista
        transport: stdio
        command: ${tool_python}
        args: [${tool_server}]
        env:
          PYTHONPATH: ${root}
          PYTHONDONTWRITEBYTECODE: '1'
          EMUVISTA_RUN_ID: !!js process.env.EMUVISTA_RUN_ID
        toolLoading: on-demand
        failOnStartupError: true
    - id: emuvista-main
      name: ./main.mjs
    - id: emuvista-clock
      name: ./clock.mjs
'''


class DshAgentServer(AgentServer):
    def __init__(self, packages, clock, environment_file=None):
        super().__init__(packages, clock, environment_file)
        self.setBaseSystem(DSH_PROFILE)

    def install(self, node):
        # Let DSH resolve catalog models. Describe the route only for a custom endpoint.
        model_settings = (read_environment(self._environment_file, ('LLM_',))
                          if self._environment_file else os.environ)
        model = model_settings.get('LLM_MODEL')
        base_url = model_settings.get('LLM_BASE_URL')
        provider = model_settings.get('LLM_PROVIDER') or ('emuvista' if base_url else 'openai')
        if not model and provider != 'deepseek-official':
            raise ValueError('Set LLM_MODEL before compiling a DSH agent')
        route = {'apiKeyEnv': 'LLM_API_KEY'}
        if base_url:
            route['baseURL'] = base_url
        if provider == 'emuvista':
            if not base_url:
                raise ValueError('Set LLM_BASE_URL for a custom DSH model endpoint')
            route.update(api='openai-completions', models=[{'id': model}])
        if provider == 'deepseek-official':
            model_plugin, model_config = 'llm-deepseek', route
        else:
            model_plugin, model_config = 'llm-pi-ai', {'providers': {provider: route}}
        config, command_prefix = super().install(node, python_requirements=('mcp==1.26.0',))

        # SeedEmu starts the device as root. Residents use the image's node account.
        node.addSoftware('procps sudo')
        sudoers = '/etc/sudoers.d/emuvista-resident'
        node.setFile(sudoers, 'node ALL=(ALL:ALL) NOPASSWD: ALL\n')
        node.addBuildCommandAtEnd(f'chmod 0440 {sudoers}')

        # The SDK brings its matching dsh launcher and runtime packages.
        node.addBuildCommand(DSH_INSTALL_COMMAND)

        # Render the DSH configuration and SDK model selection into the image.
        directory = ROOT + '/framework'
        entrypoint = directory + '/main.mjs'
        tool_server = directory + '/service_tools.py'
        node.importFile(str(Path(__file__).with_name('service_tools.py')), tool_server)
        state_directory = DATA + '/dsh'
        state_parent = Path(LOG).parent
        node.addBuildCommandAtEnd(f'chown node:node {state_parent} {CONFIG}')
        observer = JsonEvents(config['identity'], config)
        model_key = model_settings.get('LLM_API_KEY')
        if model_key:
            observer.secrets.add(model_key)
        prompt = build_system_prompt(config['persona'], observer.clean,
                                     encode_template_braces=True).rstrip('\n')
        prompt += ('\n\nUse on-demand tools to interact with services. '
                   'Use Skills for guidance on workflows. '
                   'Device notifications report observations from your apps. '
                   'You may create, change, and cancel your own reminders as the device owner. '
                   'Use schedule_create with target this_session to set a reminder for yourself. '
                   'When you have nothing else to do, you can finish this activity and wait. '
                   'Your home directory is your device workspace. '
                   'Use Bash for local commands and sudo for device administration.')
        scalar = yaml.safe_dump(prompt, allow_unicode=True, default_style='|').rstrip('\n')
        first_line, newline, body = scalar.partition('\n')
        template_values = {
            'persona_prefix': first_line + newline + indent(body, '    '),
            'model_plugin': model_plugin,
            'model_config': indent(yaml.safe_dump(model_config, sort_keys=False).rstrip(), '    '),
            'llm_provider': json.dumps(provider),
            'llm_model': json.dumps(model) if model else 'undefined',
            'tool_python': json.dumps(ROOT + '/venv/bin/python'),
            'tool_server': json.dumps(tool_server),
            'root': json.dumps(ROOT),
        }
        for filename, contents in DshAgentFileTemplates.items():
            node.setFile(directory + '/' + filename, Template(contents).substitute(template_values))
        node.addBuildCommandAtEnd(
            'ln -s /usr/local/lib/node_modules ' + ROOT + '/node_modules')

        # Stage service Skills and notification receivers available to this resident.
        agents_home = ROOT + '/.agents'
        skills = agents_home + '/skills'
        config['allowed_tools'] = [name for name in config['allowed_tools'] if name != 'life.rest']
        allowed = set(config['allowed_tools'])
        notifications = {}
        npm_requirements = []
        node.addBuildCommandAtEnd(shlex.join(['mkdir', '-p', skills]))
        for name, package in self._packages.items():
            notification = package.notifications
            if notification and notification['requires_tool'] in allowed:
                notifications[name] = notification['entrypoint']
                npm_requirements.extend(notification.get('npm_requirements', ()))
            source = package.source / 'skills'
            if not source.is_dir() or not any(tool['name'] in allowed for tool in package.manifest):
                continue
            for entry in sorted(source.iterdir()):
                if (entry / 'SKILL.md').is_file() or (entry.is_file() and entry.suffix == '.md'):
                    target = ROOT + '/packages/' + name + '/skills/' + entry.name
                    link = skills + '/' + name + '_' + entry.name
                    node.addBuildCommandAtEnd(shlex.join(['ln', '-s', target, link]))
        if npm_requirements:
            node.addBuildCommand('npm install --global ' + shlex.join(dict.fromkeys(npm_requirements)))

        # Keep the native DSH session identity stable across container rebuilds.
        session_id = 'resident-' + sha256(config['identity'].encode('utf-8')).hexdigest()
        command = ['/usr/local/bin/node', entrypoint]
        config['framework'] = {
            'name': 'dsh',
            'entrypoint': entrypoint,
            'state_directory': state_directory,
            'session_id': session_id,
            'log_path': LOG,
            'notifications': notifications,
        }
        self._writeConfig(node, config)
        shell = 'cd "$HOME" && exec ' + shlex.join(command) + f' >> {LOG} 2>&1'
        launch = shlex.join([
            *command_prefix, 'DSH_AGENTS_HOME=' + agents_home,
            'DSH_PERMISSION_MODE=danger-full-access', 'runuser', '-u', 'node', '--', 'sh', '-c', shell,
        ])
        # Saved DSH sessions can be bind-mounted from an earlier root-run image.
        node.appendStartCommand(f'install -d -m 700 -o node -g node {state_directory}'
                                f' && chown node:node {DATA}'
                                f' && chown -hR node:node {state_directory}'
                                f' && {launch}', fork=True)
        self._installed = True
