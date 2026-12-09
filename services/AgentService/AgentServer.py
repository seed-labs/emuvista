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
    DshAgentFileTemplates, DshSkillTemplates, build_system_prompt,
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

    def _configuration(self, *, native_tools=()):
        self._editable()
        if 'id' not in self._persona:
            raise ValueError('setPersona with a stable person id before rendering')

        # Select the resident's callable tools.
        names = {tool['name'] for package in self._packages.values() for tool in package.manifest}
        selected = sorted(names) if self._tools is None else self._tools
        if not set(selected) <= names:
            raise ValueError('tools are not installed: ' + str(sorted(set(selected) - names)))
        packages = {name: package for name, package in self._packages.items()
                    if any(tool['name'] not in native_tools for tool in package.manifest)}
        return {
            'identity': self._persona['id'],
            'root': ROOT,
            'clock': self._clock.getURL(),
            'packages': list(packages),
            'allowed_tools': [name for name in selected if name not in native_tools],
            'tool_config': {name: package.configuration for name, package in packages.items()},
            'persona': self._persona,
        }

    def _installToolPackages(self, node, config, python_requirements=()):
        """Stage installed service tools and their client libraries."""
        node.addSoftware('python3 python3-venv ca-certificates')
        node.addBuildCommand('python3 -m venv ' + ROOT + '/venv')
        node.addBuildCommand('install -d -m 700 ' + DATA)
        for path in (Path(__file__).parent / 'tools/clients').glob('*.py'):
            node.importFile(str(path.resolve()), ROOT + '/emuvista_agent/' + path.name)

        # Copy service tools and resolve their Python dependencies together.
        requirements = ['jsonschema>=4.23,<5', *python_requirements]
        for name in config['packages']:
            package = self._packages[name]
            if package.software:
                node.addSoftware(' '.join(package.software))
            requirements.extend(package.requirements)
            for path, relative in package.files():
                if relative.as_posix() != 'tools.json':
                    node.importFile(str(path), ROOT + '/packages/' +
                                    package.name + '/' + relative.as_posix())
            node.setFile(ROOT + '/packages/' + package.name + '/tools.json',
                         json.dumps(package.manifest, indent=2) + '\n')
        node.addBuildCommand(ROOT + '/venv/bin/python -m pip install ' +
                             shlex.join(dict.fromkeys(requirements)))

        # Set permissions and labels for the installed application.
        node.addBuildCommandAtEnd('chmod -R go-w ' + ROOT + ' /etc/emuvista-agent')
        node.addBuildCommandAtEnd('chmod 600 ' + CONFIG)
        node.setLabel('org.emuvista.agent.id', self._persona['id'])
        node.setLabel('org.emuvista.agent.state-directory', DATA)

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
        config = self._configuration(native_tools=('life.rest',))
        self._installToolPackages(node, config)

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
                                     encode_template_braces=True).rstrip('\n')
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

        # Stage service Skills and notification receivers available to this resident.
        agents_home = ROOT + '/.agents'
        skills = agents_home + '/skills'
        allowed = set(config['allowed_tools'])
        notifications = {}
        npm_requirements = []
        node.addBuildCommandAtEnd(shlex.join(['mkdir', '-p', skills]))
        for name in config['packages']:
            package = self._packages[name]
            node.addBuildCommandAtEnd(shlex.join(['ln', '-s', f'{ROOT}/packages/{name}',
                                                  f'{ROOT}/emuvista_tools_{name}']))
            notification = package.notifications
            if notification and notification['requires_tool'] in allowed:
                notifications[name] = notification['entrypoint']
                npm_requirements.extend(notification.get('npm_requirements', ()))
            operations = [tool for tool in package.manifest if tool['name'] in allowed]
            if not operations:
                continue
            self._installSkill(node, skills, package, operations)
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
        environment_file = '/dev/null'
        if self._environment_file:
            self._mountEnvironment(node)
            environment_file = ENV_FILE
        shell = 'cd "$HOME" && exec ' + shlex.join(command) + f' >> {LOG} 2>&1'
        launch = shlex.join([
            'env', 'DSH_AGENTS_HOME=' + agents_home,
            'DSH_PERMISSION_MODE=danger-full-access', 'runuser', '-u', 'node', '--', 'sh', '-c', shell,
        ]) + ' < ' + shlex.quote(environment_file)
        # Saved DSH sessions can be bind-mounted from an earlier root-run image.
        node.appendStartCommand(f'install -d -m 700 -o node -g node {state_directory}'
                                f' && chown node:node {DATA}'
                                f' && chown -hR node:node {state_directory}'
                                f' && {launch}', fork=True)
        self._installed = True

    def _installSkill(self, node, skills, package, operations):
        """Publish one service command and its operation help as a DSH Skill."""
        name = package.name
        skill_name = name.replace('_', '-')
        skill_dir = f'{skills}/{skill_name}'
        script_path = f'{skill_dir}/scripts/{name}.py'
        source = package.source / 'skills'
        guide = source / skill_name / 'SKILL.md'
        installed_source = f'{ROOT}/packages/{name}/skills'

        commands = []
        for tool in operations:
            module, handler = tool['handler'].split(':')
            commands.append((tool['name'].split('.', 1)[1], tool['description'], tool['input_schema'],
                             (f'emuvista_tools_{name}.{module}', handler)))
        node.setFile(script_path, Template(DshSkillTemplates['script']).substitute(
            python=ROOT + '/venv/bin/python', root=repr(ROOT), config=repr(CONFIG), service=name,
            operations=repr(commands), prefix=repr(name + '.')))
        node.addBuildCommandAtEnd(shlex.join(['chmod', '755', script_path]))

        if guide.is_file():
            skill = guide.read_text(encoding='utf-8').rstrip()
            node.addBuildCommandAtEnd(shlex.join(['cp', '-an', f'{installed_source}/{skill_name}/.', skill_dir]))
        else:
            description = 'Use the ' + name + ' service. Operations: ' + ', '.join(row[0] for row in commands)
            metadata = yaml.safe_dump({'name': skill_name, 'description': description[:1024]}, sort_keys=False)
            skill = '---\n' + metadata + '---'
        skill += DshSkillTemplates['usage'].format(name=name)
        skill += '\n'.join(f'- `{operation}` — {description}' for operation, description, _, _ in commands)
        node.setFile(f'{skill_dir}/SKILL.md', skill + '\n')

        if source.is_dir():
            for entry in sorted(source.iterdir()):
                if entry.name == skill_name:
                    continue
                if (entry / 'SKILL.md').is_file() or (entry.is_file() and entry.suffix == '.md'):
                    node.addBuildCommandAtEnd(shlex.join(['ln', '-s', f'{installed_source}/{entry.name}',
                                                          f'{skills}/{name}_{entry.name}']))
