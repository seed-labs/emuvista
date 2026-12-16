"""Configure a resident and install the DeepSeek Harness application on a SEED host."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
from string import Template
from textwrap import indent

from seedemu.core import Scope, ScopeTier, Server
import yaml

from .AgentTemplates import (
    CONFIG, DATA, DSH_INSTALL_COMMAND, DSH_PROFILE, DSH_RESIDENT_INSTRUCTIONS, LOG,
    MODEL_API_KEY_OPTION, ROOT, DshAgentFileTemplates, build_system_prompt,
)
from .tools.clients.redaction import Redactor


class AgentServer(Server):
    """Common configuration for resident servers."""

    def __init__(self, packages, clock, model_settings=None):
        super().__init__()
        self._packages = packages
        self._clock = clock
        self._persona = {}
        self.vnode = None
        self._tools = None
        self._model_settings = os.environ if model_settings is None else model_settings

    def setPersona(self, persona):
        self._persona = persona
        return self

    def setTools(self, tools):
        if not isinstance(tools, (list, tuple)) or any(not isinstance(name, str) for name in tools):
            raise TypeError('tools must be a list of registered tool names')
        self._tools = list(dict.fromkeys(tools))
        return self


class DshAgentServer(AgentServer):
    def __init__(self, packages, clock, model_settings=None):
        super().__init__(packages, clock, model_settings)
        self.setBaseSystem(DSH_PROFILE)

    def install(self, node):
        node.setOption(MODEL_API_KEY_OPTION, Scope(ScopeTier.Global))
        # Let DSH resolve catalog models. Describe the route only for a custom endpoint.
        model = self._model_settings.get('LLM_MODEL')
        base_url = self._model_settings.get('LLM_BASE_URL')
        provider = self._model_settings.get('LLM_PROVIDER') or ('emuvista' if base_url else 'openai')
        if not model and provider != 'deepseek-official':
            raise ValueError('Set LLM_MODEL before compiling a DSH agent')
        if provider == 'emuvista' and not base_url:
            raise ValueError('Set LLM_BASE_URL for a custom DSH model endpoint')

        route = {'apiKeyEnv': 'LLM_API_KEY'}
        if base_url:
            route['baseURL'] = base_url
        if provider == 'emuvista':
            route.update(api='openai-completions', models=[{'id': model}])
        if provider == 'deepseek-official':
            model_plugin, model_config = 'llm-deepseek', route
        else:
            model_plugin, model_config = 'llm-pi-ai', {'providers': {provider: route}}
        config = self._dshConfiguration()
        self._installSkills(node, config)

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
        state_directory = DATA + '/dsh'
        state_parent = Path(LOG).parent
        node.addBuildCommandAtEnd(f'chown node:node {state_parent} {CONFIG}')
        redactor = Redactor(config)
        model_key = self._model_settings.get('LLM_API_KEY')
        if model_key:
            redactor.secrets.add(model_key)
        prompt = build_system_prompt(config['persona'], redactor.clean,
                                     encode_template_braces=True, show_logins=True).rstrip('\n')
        prompt += DSH_RESIDENT_INSTRUCTIONS
        scalar = yaml.safe_dump(prompt, allow_unicode=True, default_style='|').rstrip('\n')
        first_line, newline, body = scalar.partition('\n')
        template_values = {
            'persona_prefix': first_line + newline + indent(body, '    '),
            'model_plugin': model_plugin,
            'model_config': indent(yaml.safe_dump(model_config, sort_keys=False).rstrip(), '    '),
            'llm_provider': json.dumps(provider),
            'llm_model': json.dumps(model) if model else 'undefined',
        }
        for filename, contents in DshAgentFileTemplates.items():
            node.setFile(directory + '/' + filename, Template(contents).substitute(template_values))
        node.addBuildCommandAtEnd(
            'ln -s /usr/local/lib/node_modules ' + ROOT + '/node_modules')

        # Keep the native DSH session identity stable across container rebuilds.
        session_id = 'resident-' + sha256(config['identity'].encode('utf-8')).hexdigest()
        command = ['/usr/local/bin/node', entrypoint]
        config['framework'] = {
            'name': 'dsh',
            'entrypoint': entrypoint,
            'state_directory': state_directory,
            'session_id': session_id,
            'log_path': LOG,
            'notifications': {name: self._packages[name].notifications['entrypoint']
                              for name in config['tool_config'] if self._packages[name].notifications},
        }
        node.setFile(CONFIG, json.dumps(config, indent=2, allow_nan=False) + '\n')
        shell = 'cd "$HOME" && exec ' + shlex.join(command) + f' >> {LOG} 2>&1'
        launch = shlex.join([
            'env', 'DSH_AGENTS_HOME=' + ROOT + '/.agents',
            'DSH_PERMISSION_MODE=danger-full-access', 'runuser', '-u', 'node', '--', 'sh', '-c', shell,
        ])
        # Saved DSH sessions can be bind-mounted from an earlier root-run image.
        node.appendStartCommand(f'install -d -m 700 -o node -g node {state_directory}'
                                f' && chown node:node {DATA}'
                                f' && chown -hR node:node {state_directory}'
                                f' && {launch}', fork=True)

    def _dshConfiguration(self):
        available = {name: package for name, package in self._packages.items()
                     if (package.source / package.skill / 'SKILL.md').is_file()}
        skills = list(available) if self._tools is None else self._tools
        if set(skills) - available.keys():
            raise ValueError('Skills are not installed: ' + ', '.join(sorted(set(skills) - available.keys())))
        return {
            'identity': self._persona['id'],
            'root': ROOT,
            'clock': self._clock.getURL(),
            'skills': skills,
            'tool_config': {name: package.configuration for name, package in self._packages.items()
                            if name in skills or (package.notifications or {}).get('background')},
            'persona': self._persona,
        }

    def _installSkills(self, node, config):
        """Copy service-authored Skills and their libraries into the device."""
        python = ROOT + '/venv/bin/python'
        node.addSoftware('python3 ca-certificates')
        node.addBuildCommand('install -d -m 700 ' + DATA)
        # Skills under tools/skills/ use the device's Python clients.
        skills = [self._packages[name] for name in config['skills']]
        needs_clients = any(package.skill.parent.name == 'skills' for package in skills)
        if needs_clients or any(package.requirements for package in skills):
            node.addSoftware('python3-venv')
            node.addBuildCommand('python3 -m venv ' + ROOT + '/venv')
        if needs_clients:
            node.addBuildCommand(shlex.join([python, '-c',
                'from pathlib import Path; from site import getsitepackages; '
                f'Path(getsitepackages()[0], "emuvista.pth").write_text({ROOT!r} + "\\n")']))
            for path in (Path(__file__).parent / 'tools/clients').glob('*.py'):
                node.importFile(str(path.resolve()), ROOT + '/emuvista_agent/' + path.name)
        node.importFile(str(Path(__file__).parent / 'tools/clients/notifications.mjs'),
                        ROOT + '/packages/notifications.mjs')
        requirements = []
        npm_requirements = []
        for name in config['tool_config']:
            package = self._packages[name]
            enabled = name in config['skills']
            if enabled:
                requirements.extend(package.requirements)
                if package.software:
                    node.addSoftware(' '.join(package.software))
            receiver = package.notifications or {}
            npm_requirements.extend(receiver.get('npm_requirements', ()))
            for path, relative in package.files():
                if relative.is_relative_to(package.skill):
                    if not enabled:
                        continue
                    item = relative.relative_to(package.skill)
                    target = f'{ROOT}/.agents/skills/{name}/{item.as_posix()}'
                    node.importFile(str(path), target)
                    if item.parts[0] == 'scripts':
                        node.addBuildCommandAtEnd(shlex.join(['chmod', '755', target]))
                elif relative.name == receiver.get('entrypoint'):
                    node.importFile(str(path), f'{ROOT}/packages/{name}/{relative.as_posix()}')
                elif enabled and relative.suffix == '.py' and relative.parts[0] != 'skills' and relative.name != 'handlers.py':
                    node.importFile(str(path), f'{ROOT}/emuvista_tools_{name}/{relative.as_posix()}')
        if requirements:
            node.addBuildCommand(python + ' -m pip install ' + shlex.join(dict.fromkeys(requirements)))
        if npm_requirements:
            node.addBuildCommand('npm install --global ' + shlex.join(dict.fromkeys(npm_requirements)))
        node.addBuildCommandAtEnd('chmod -R go-w ' + ROOT + ' /etc/emuvista-agent')
        node.addBuildCommandAtEnd('chmod 600 ' + CONFIG)
        node.setLabel('org.emuvista.agent.id', self._persona['id'])
        node.setLabel('org.emuvista.agent.state-directory', DATA)
