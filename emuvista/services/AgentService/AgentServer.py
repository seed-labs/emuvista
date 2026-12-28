"""Configure a resident and install the DeepSeek Harness application on a SEED host."""

from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
from string import Template
from textwrap import indent

from seedemu.core import Server
import yaml

from .AgentTemplates import (
    CONFIG, DATA, DSH_INSTALL_COMMAND, DSH_PROFILE, DSH_RESIDENT_INSTRUCTIONS, LOG,
    ENV_FILE, HOME, ROOT, DshAgentFileTemplates, build_system_prompt,
)


class AgentServer(Server):
    """Common configuration for resident servers."""

    def __init__(self, apps):
        super().__init__()
        self._apps = apps

        self._persona = {}
        self._tools = None
        self._clock_url = None
        self._initial_hunger = None
        self.vnode = None

    def setPersona(self, persona):
        self._persona = persona
        return self

    def setInitialHunger(self, score):
        """Set the resident's starting need without putting it in the persona prompt."""
        if type(score) not in (int, float) or not 0 <= score <= 5:
            raise ValueError('initial hunger must be a number from 0 to 5')
        self._initial_hunger = score
        return self

    def setTools(self, tools):
        if not isinstance(tools, (list, tuple)) or any(not isinstance(name, str) for name in tools):
            raise TypeError('tools must be a list of registered tool names')
        self._tools = list(dict.fromkeys(tools))
        return self

    @staticmethod
    def _appFiles(directory):
        if directory.is_symlink():
            raise ValueError('application source must not contain symlinks')
        for path in sorted(directory.rglob('*')):
            relative = path.relative_to(directory)
            if any(p in {'__pycache__', '.git', '.venv'} for p in relative.parts):
                continue
            if path.is_symlink():
                raise ValueError('application source must not contain symlinks')
            if path.is_file():
                yield path, relative

    def _installSoul(self, node, config):
        """Keep observation and decision state local to this resident, independent of the executor."""
        service = Path(__file__).parent
        package = service.parents[1] / 'agentsoul'
        python = ROOT + '/venv/bin/python'
        node.addSoftware('python3 python3-venv ca-certificates')
        node.addBuildCommand('install -d -m 700 ' + DATA)
        node.addBuildCommand('python3 -m venv ' + ROOT + '/venv')
        # Let isolated Python processes import emuvista and installed skills.<app>.scripts.
        paths = f'{HOME}\n{ROOT}\n{HOME}/.agents\n'
        node.addBuildCommand(shlex.join([python, '-c',
            'from pathlib import Path; from site import getsitepackages; '
            f'Path(getsitepackages()[0], "emuvista.pth").write_text({paths!r})']))
        requirements = (package / 'requirements.txt').read_text().splitlines() + ['requests>=2.32,<3']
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
                node.importFile(str(path), ROOT + '/' + path.relative_to(package.parent).as_posix())
        config['soul'] = {'checkpoint': DATA + '/soul.json', 'resident': self._persona['id']}
        if self._initial_hunger is not None:
            config['soul']['initial_hunger'] = self._initial_hunger

    def _installPersona(self, node):
        """Install only this resident's linked Wiki and original interview for the framework."""
        persona = dict(self._persona)
        directory = persona.pop('interview', None)
        if directory:
            directory = Path(directory)
            for path in sorted(directory.rglob('*.md')):
                if path.is_file() and not path.is_symlink():
                    node.importFile(str(path), ROOT + '/persona/' + path.relative_to(directory).as_posix())
            persona['instructions'] = (persona.get('instructions', '') + '\n' + self._wiki_instructions).strip()
        return persona


class DshAgentServer(AgentServer):
    _wiki_instructions = (
        f'Your personal Wiki records life before this simulation. Read {ROOT}/persona/wiki/index.md '
        'using Bash and follow Markdown links relative to their page. For Q numbers, see raw/interview.md.'
    )

    def __init__(self, apps):
        super().__init__(apps)
        self.setBaseSystem(DSH_PROFILE)

    def install(self, node):
        persona = self._installPersona(node)
        # Keep the full profile for prompt rendering and only runtime fields in config.json.
        config = {
            'clock': self._clock_url,
            'persona': {key: persona[key] for key in ('id', 'name', 'background', 'accounts') if key in persona},
        }
        self._installSoul(node, config)
        config['tool_config'], notifications, npm_requirements = self._installSkills(node)

        # SeedEmu starts the device as root. Residents use the image's node account.
        node.addSoftware('procps sudo')
        sudoers = '/etc/sudoers.d/emuvista-resident'
        node.setFile(sudoers, 'node ALL=(ALL:ALL) NOPASSWD: ALL\n')
        node.addBuildCommandAtEnd(f'chmod 0440 {sudoers}')

        # Install DSH, the CPython bridge and notification dependencies together.
        node.addSoftware('python3-dev make g++')
        node.addBuildCommand(DSH_INSTALL_COMMAND + ' ' + shlex.join(npm_requirements))

        # Only the resident prompt varies between DSH installations.
        directory = ROOT + '/framework'
        entrypoint = directory + '/main.mjs'
        state_directory = DATA + '/dsh'
        prompt = build_system_prompt(persona, encode_template_braces=True, show_logins=True).rstrip('\n')
        prompt += DSH_RESIDENT_INSTRUCTIONS
        scalar = yaml.safe_dump(prompt, allow_unicode=True, default_style='|').rstrip('\n')
        first_line, newline, body = scalar.partition('\n')
        prefix = first_line + newline + indent(body, '    ')
        node.setFile(entrypoint, DshAgentFileTemplates['main.mjs'])
        node.setFile(directory + '/agentsoul.mjs', DshAgentFileTemplates['agentsoul.mjs'])
        node.setFile(directory + '/dsh.yml', Template(DshAgentFileTemplates['dsh.yml']).substitute(
            persona_prefix=prefix))

        # Keep the native DSH session identity stable across container rebuilds.
        session_id = 'resident-' + sha256(self._persona['id'].encode('utf-8')).hexdigest()
        command = ['/usr/local/bin/node', '--env-file=' + ENV_FILE, entrypoint]
        config['framework'] = {
            'name': 'dsh',
            'entrypoint': entrypoint,
            'state_directory': state_directory,
            'session_id': session_id,
            'log_path': LOG,
            'notifications': notifications,
        }
        node.setFile(CONFIG, json.dumps(config, indent=2, allow_nan=False) + '\n')
        node.addBuildCommandAtEnd(f'chown node:node {HOME} {ROOT} {CONFIG} && chmod 700 {ROOT} && chmod 600 {CONFIG}')
        node.setLabel('org.emuvista.agent.id', self._persona['id'])
        node.setLabel('org.emuvista.agent.state-directory', DATA)

        # The SDK inherits PATH. Login shells reset it in /etc/profile before loading ~/.profile.
        path = f'export PATH="{ROOT}/venv/bin:$PATH"'
        node.addBuildCommandAtEnd(f'echo {shlex.quote(path)} >> {HOME}/.profile')
        shell = f'cd "$HOME" && {path} && exec ' + shlex.join(command) + f' >> {LOG} 2>&1'
        launch = shlex.join([
            'env', 'DSH_AGENTS_HOME=' + HOME + '/.agents',
            'DSH_PERMISSION_MODE=danger-full-access', 'runuser', '-u', 'node', '--', 'sh', '-c', shell,
        ])
        # The state directory may be mounted after the image is built.
        node.appendStartCommand(f'install -d -m 700 -o node -g node {DATA} {state_directory}'
                                f' && {launch}', fork=True)

    def _installSkills(self, node):
        """Install selected apps and return connections, notification scripts and npm dependencies."""
        python = ROOT + '/venv/bin/python'
        node.importFile(str(Path(__file__).parent / 'notifications.mjs'),
                        ROOT + '/packages/notifications.mjs')
        requirements = []
        npm_requirements = set()
        providers = {}
        notifications = {}
        installed = set()
        for name, app in self._apps.items():
            directory = app.source / app.skill
            skills = list(app.configuration) if app.per_instance else [name]
            if not (directory / 'SKILL.md').is_file():
                skills = []
            if self._tools is not None:
                skills = [skill for skill in skills if skill in self._tools]
            if not skills and not app.notifications.get('background'):
                continue

            connections = app.configuration
            if app.per_instance and skills:
                connections = {skill: connections[skill] for skill in skills}
            providers[name] = connections
            if app.notifications:
                entry = app.notifications['entrypoint']
                notifications[name] = entry
                npm_requirements.update(app.notifications.get('npm_requirements', ()))
                node.importFile(str(app.source / entry), f'{ROOT}/packages/{name}/{entry}')

            if not skills:
                continue

            # Banks share a Skill template but each bank has its own installation.
            for skill in skills:
                if app.per_instance and not re.fullmatch(r'[a-z][a-z0-9-]*', skill):
                    raise ValueError('invalid instance Skill name')
                if skill in installed:
                    raise ValueError('Duplicate Skill name: ' + skill)
                installed.add(skill)
                target = f'{HOME}/.agents/skills/{skill}'
                for path, relative in self._appFiles(directory):
                    if app.per_instance and relative.name == 'SKILL.md':
                        display = connections[skill].get('name', skill)
                        node.setFile(f'{target}/{relative}', Template(path.read_text()).substitute(
                            instance=skill, display_name=' '.join(display.split())))
                    else:
                        node.importFile(str(path), f'{target}/{relative}')
                    if relative.parent == Path('scripts') and path.read_bytes().startswith(b'#!'):
                        node.addBuildCommandAtEnd(shlex.join(['chmod', '755', f'{target}/{relative}']))

            requirements.extend(app.requirements)
            if app.software:
                node.addSoftware(' '.join(app.software))

        if requirements:
            node.addBuildCommand(python + ' -m pip install ' + shlex.join(dict.fromkeys(requirements)))
        return providers, notifications, sorted(npm_requirements)
