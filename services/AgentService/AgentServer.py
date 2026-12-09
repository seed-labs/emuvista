"""Configure a resident and install the DeepSeek Harness application on a SEED host."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
from string import Template
from textwrap import indent

from dotenv import dotenv_values
from seedemu.core import Server
import yaml

from .AgentTemplates import (
    CONFIG, DATA, DSH_INSTALL_COMMAND, DSH_PROFILE, DSH_RESIDENT_INSTRUCTIONS, ENV_FILE, LOG, ROOT,
    DshAgentFileTemplates, build_system_prompt,
)
from .tools.clients.redaction import Redactor


class AgentServer(Server):
    """Common SEED node setup for residents using service-owned tools."""

    def __init__(self, packages, clock, environment_file=None):
        super().__init__()
        self._packages = packages
        self._clock = clock
        self._persona = {}
        self.vnode = None
        self._tools = None
        self._environment_file = environment_file
        self._installed = False
        self.appendClassName('AgentService')

    def _editable(self):
        if self._installed:
            raise RuntimeError('configure the agent before rendering')

    def setPersona(self, persona):
        self._editable()
        if not isinstance(persona, dict):
            raise TypeError('persona must be a JSON object')
        value = json.loads(json.dumps(persona, allow_nan=False))
        if not isinstance(value.get('id'), str) or not value['id'].strip():
            raise ValueError('persona requires a stable, non-empty person id')
        if not isinstance(value.get('accounts', {}), dict):
            raise TypeError('persona accounts must be an object')
        self._persona = value
        self.setDisplayName(value.get('name') or 'Agent ' + value['id'])
        return self

    def setTools(self, tools):
        self._editable()
        if not isinstance(tools, (list, tuple)) or any(not isinstance(name, str) for name in tools):
            raise TypeError('tools must be a list of registered tool names')
        self._tools = list(dict.fromkeys(tools))
        return self

    def _mountEnvironment(self, node):
        node.addSharedFolder(ENV_FILE, str(self._environment_file), read_only=True,
                             bind={'create_host_path': False})

    def _writeConfig(self, node, config):
        node.setFile(CONFIG, json.dumps(config, indent=2, allow_nan=False) + '\n')


class DshAgentServer(AgentServer):
    def __init__(self, packages, clock, environment_file=None):
        super().__init__(packages, clock, environment_file)
        self.setBaseSystem(DSH_PROFILE)

    def install(self, node):
        # Let DSH resolve catalog models. Describe the route only for a custom endpoint.
        model_settings = (dotenv_values(self._environment_file, interpolate=False)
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
        model_key = model_settings.get('LLM_API_KEY')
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
                              for name in config['skills'] if self._packages[name].notifications},
        }
        self._writeConfig(node, config)
        environment_file = '/dev/null'
        if self._environment_file:
            self._mountEnvironment(node)
            environment_file = ENV_FILE
        shell = 'cd "$HOME" && exec ' + shlex.join(command) + f' >> {LOG} 2>&1'
        launch = shlex.join([
            'env', 'DSH_AGENTS_HOME=' + ROOT + '/.agents',
            'DSH_PERMISSION_MODE=danger-full-access', 'runuser', '-u', 'node', '--', 'sh', '-c', shell,
        ]) + ' < ' + shlex.quote(environment_file)
        # Saved DSH sessions can be bind-mounted from an earlier root-run image.
        node.appendStartCommand(f'install -d -m 700 -o node -g node {state_directory}'
                                f' && chown node:node {DATA}'
                                f' && chown -hR node:node {state_directory}'
                                f' && {launch}', fork=True)
        self._installed = True

    def _dshConfiguration(self):
        available = {name: package for name, package in self._packages.items()
                     if (package.source / 'skills' / name / 'SKILL.md').is_file()}
        skills = list(available) if self._tools is None else self._tools
        if set(skills) - available.keys():
            raise ValueError('Skills are not installed: ' + ', '.join(sorted(set(skills) - available.keys())))
        return {
            'identity': self._persona['id'],
            'root': ROOT,
            'clock': self._clock.getURL(),
            'skills': skills,
            'tool_config': {name: available[name].configuration for name in skills},
            'persona': self._persona,
        }

    def _installSkills(self, node, config):
        """Copy service-authored Skills and their libraries into the device."""
        python = ROOT + '/venv/bin/python'
        node.addSoftware('python3 python3-venv ca-certificates')
        node.addBuildCommand('python3 -m venv ' + ROOT + '/venv')
        node.addBuildCommand('install -d -m 700 ' + DATA)
        node.addBuildCommand(shlex.join([python, '-c',
            'from pathlib import Path; from site import getsitepackages; '
            f'Path(getsitepackages()[0], "emuvista.pth").write_text({ROOT!r} + "\\n")']))
        for path in (Path(__file__).parent / 'tools/clients').glob('*.py'):
            node.importFile(str(path.resolve()), ROOT + '/emuvista_agent/' + path.name)
        requirements = []
        npm_requirements = []
        for name in config['skills']:
            package = self._packages[name]
            requirements.extend(package.requirements)
            if package.software:
                node.addSoftware(' '.join(package.software))
            receiver = package.notifications or {}
            npm_requirements.extend(receiver.get('npm_requirements', ()))
            for path, relative in package.files():
                if relative.parts[:2] == ('skills', name):
                    target = f'{ROOT}/.agents/{relative.as_posix()}'
                    node.importFile(str(path), target)
                    if relative.parts[2] == 'scripts':
                        node.addBuildCommandAtEnd(shlex.join(['chmod', '755', target]))
                elif relative.name == receiver.get('entrypoint'):
                    node.importFile(str(path), f'{ROOT}/packages/{name}/{relative.as_posix()}')
                elif relative.suffix == '.py' and relative.parts[0] != 'skills' and relative.name != 'handlers.py':
                    node.importFile(str(path), f'{ROOT}/emuvista_tools_{name}/{relative.as_posix()}')
        if requirements:
            node.addBuildCommand(python + ' -m pip install ' + shlex.join(dict.fromkeys(requirements)))
        if npm_requirements:
            node.addBuildCommand('npm install --global ' + shlex.join(dict.fromkeys(npm_requirements)))
        node.addBuildCommandAtEnd('chmod -R go-w ' + ROOT + ' /etc/emuvista-agent')
        node.addBuildCommandAtEnd('chmod 600 ' + CONFIG)
        node.setLabel('org.emuvista.agent.id', self._persona['id'])
        node.setLabel('org.emuvista.agent.state-directory', DATA)
