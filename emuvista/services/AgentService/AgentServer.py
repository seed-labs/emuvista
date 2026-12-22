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
    MODEL_API_KEY_OPTION, ROOT, DshAgentFileTemplates, PersonaTemplates, build_system_prompt,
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

    def _installSoul(self, node, config):
        """Keep observation and decision state local to this resident, independent of the executor."""
        service = Path(__file__).parent
        package = service.parents[1] / 'agentsoul'
        python = ROOT + '/venv/bin/python'
        node.addSoftware('python3 python3-venv ca-certificates')
        node.addBuildCommand('install -d -m 700 ' + DATA)
        node.addBuildCommand('python3 -m venv ' + ROOT + '/venv')
        requirements = (package / 'requirements.txt').read_text().splitlines()
        node.addBuildCommand(python + ' -m pip install --no-cache-dir --timeout 120 ' + shlex.join(requirements))
        # Share only the read-only encoder. Each device keeps its own episodes and indexes.
        models = ROOT + '/models'
        cache = package / '.runtime/models/models--Qdrant--bge-small-zh-v1.5'
        node.addDockerCommand(f'ENV FASTEMBED_CACHE_PATH={models} HF_HUB_OFFLINE=1')
        if any(cache.glob('snapshots/*/model_optimized.onnx')):
            node.addSharedFolder(models + '/' + cache.name, str(cache), read_only=True)
        else:
            # The simulated DNS hierarchy cannot reach Hugging Face at runtime.
            node.addBuildCommand(shlex.join([
                'env', 'HF_HUB_OFFLINE=0', 'HF_HUB_DISABLE_XET=1', 'HF_HUB_DOWNLOAD_TIMEOUT=180',
                python, '-c', 'from fastembed import TextEmbedding; '
                'TextEmbedding("BAAI/bge-small-zh-v1.5", lazy_load=True)']))
        for path in sorted(package.rglob('*.py')):
            if not any(part.startswith('.') for part in path.relative_to(package).parts):
                node.importFile(str(path), ROOT + '/emuvista/' + path.relative_to(package.parent).as_posix())
        for file in ('resident.py', 'decision.py'):
            node.importFile(str(service / 'LangChainAgentServer' / file), ROOT + '/' + file)
        node.importFile(PersonaTemplates.__file__, ROOT + '/emuvista_agent/persona.py')
        for path in sorted((service / 'tools/clients').glob('*.py')):
            node.importFile(str(path.resolve()), ROOT + '/emuvista_agent/' + path.name)
        config['soul'] = {'checkpoint': DATA + '/soul.json'}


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
        self._installSoul(node, config)
        endpoints = {'openai': 'https://api.openai.com/v1', 'groq': 'https://api.groq.com/openai/v1',
                     'deepseek-official': 'https://api.deepseek.com'}
        if not base_url and provider not in endpoints:
            raise ValueError('Set LLM_BASE_URL to a Chat Completions endpoint for AgentSoul')
        config['soul'].update(model=model or 'deepseek-v4-flash', url=base_url or endpoints[provider])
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
        # Each Skill name identifies one app on this device.
        available = {}
        for package in self._packages.values():
            for name in package.skill_names:
                if name in available:
                    raise ValueError('Duplicate Skill name: ' + name)
                available[name] = package
        skills = list(available) if self._tools is None else self._tools
        providers = {}
        for name in skills:
            if name not in available:
                raise ValueError('Unknown Skill: ' + name)
            package = available[name]
            if package.per_instance:
                providers.setdefault(package.name, {})[name] = package.configuration[name]
            else:
                providers[name] = package.configuration
        for package in self._packages.values():
            if (package.notifications or {}).get('background'):
                providers.setdefault(package.name, package.configuration)
        return {
            'identity': self._persona['id'],
            'root': ROOT,
            'clock': self._clock.getURL(),
            'skills': skills,
            'tool_config': providers,
            'persona': self._persona,
        }

    def _installSkills(self, node, config):
        """Copy service-authored Skills and their libraries into the device."""
        python = ROOT + '/venv/bin/python'
        packages = [self._packages[name] for name in config['tool_config']]
        node.addBuildCommand(shlex.join([python, '-c',
            'from pathlib import Path; from site import getsitepackages; '
            f'Path(getsitepackages()[0], "emuvista.pth").write_text({ROOT!r} + "\\n")']))
        node.importFile(str(Path(__file__).parent / 'tools/clients/notifications.mjs'),
                        ROOT + '/packages/notifications.mjs')
        requirements = []
        npm_requirements = []
        for package in packages:
            name = package.name
            apps = [app for app in package.skill_names if app in config['skills']]
            if apps:
                requirements.extend(package.requirements)
                if package.software:
                    node.addSoftware(' '.join(package.software))
            receiver = package.notifications or {}
            npm_requirements.extend(receiver.get('npm_requirements', ()))
            for path, relative in package.files():
                if relative.is_relative_to(package.skill):
                    item = relative.relative_to(package.skill)
                    for app in apps:
                        target = f'{ROOT}/.agents/skills/{app}/{item.as_posix()}'
                        if package.per_instance and item.name == 'SKILL.md':
                            display = package.configuration[app].get('name', app)
                            node.setFile(target, Template(path.read_text()).substitute(
                                instance=app, display_name=' '.join(display.split())))
                        else:
                            node.importFile(str(path), target)
                        if item.parts[0] == 'scripts':
                            node.addBuildCommandAtEnd(shlex.join(['chmod', '755', target]))
                elif relative.name == receiver.get('entrypoint'):
                    node.importFile(str(path), f'{ROOT}/packages/{name}/{relative.as_posix()}')
                elif apps and relative.suffix == '.py' and relative.parts[0] != 'skills' and relative.name != 'handlers.py':
                    node.importFile(str(path), f'{ROOT}/emuvista_tools_{name}/{relative.as_posix()}')
        if requirements:
            node.addBuildCommand(python + ' -m pip install ' + shlex.join(dict.fromkeys(requirements)))
        if npm_requirements:
            node.addBuildCommand('npm install --global ' + shlex.join(dict.fromkeys(npm_requirements)))
        node.addBuildCommandAtEnd('chmod -R go-w ' + ROOT + ' /etc/emuvista-agent')
        node.addBuildCommandAtEnd('chmod 600 ' + CONFIG)
        node.setLabel('org.emuvista.agent.id', self._persona['id'])
        node.setLabel('org.emuvista.agent.state-directory', DATA)
