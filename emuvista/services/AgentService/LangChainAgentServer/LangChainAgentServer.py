"""Generate the LangGraph configuration for one resident."""

import json
from pathlib import Path
import re
import shlex

from ..AgentApp import AgentApp
from ..AgentServer import AgentServer
from ..AgentTemplates import CONFIG, DATA, HOME, LOG, ROOT, PersonaTemplates


class LangChainAgentServer(AgentServer):
    _wiki_instructions = (
        'Your personal Wiki records life before this simulation. Use persona.read with path "wiki/index.md". '
        'To follow a link, pass its destination as path and the current page as relative_to.'
    )
    _python_requirements = ('python-dotenv>=1,<2', 'langchain==1.4.9', 'langchain-openai==1.7.4',
                            'langgraph-checkpoint-sqlite==3.1.3')

    def install(self, node):
        directory = Path(__file__).parent
        # Keep framework tools local to this resident, separate from shared service packages.
        self._apps = self._apps.copy()
        self._apps['network'] = AgentApp('network', directory / 'tools/network', tools='.')
        self._apps['life'] = AgentApp('life', directory / 'tools/life', tools='.')
        if self._persona.get('interview'):
            self._apps['persona'] = AgentApp('persona', directory / 'tools/persona', tools='.')

        config = self._configuration()
        config['persona'] = self._installPersona(node)
        self._installSoul(node, config)
        node.importFile(PersonaTemplates.__file__, ROOT + '/emuvista_agent/persona.py')
        for file in ('resident.py', 'decision.py'):
            node.importFile(str(Path(__file__).with_name(file)), ROOT + '/' + file)
        self._installApps(node)
        for path in (directory / 'runtime').glob('*.py'):
            node.importFile(str(path), ROOT + '/emuvista_agent/' + path.name)

        environment = {'HOME': HOME, 'PYTHONDONTWRITEBYTECODE': '1',
                       'VIRTUAL_ENV': ROOT + '/venv',
                       'PATH': ROOT + '/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}
        command_prefix = ['env', *(f'{key}={value}' for key, value in environment.items())]

        # Add the LangGraph application and its native checkpoint settings.
        entrypoint = ROOT + '/framework/main.py'
        node.setFile(entrypoint, Path(__file__).with_name('application.py').read_text())
        command = [ROOT + '/venv/bin/python', '-u', entrypoint]
        config['framework'] = {
            'name': 'langchain',
            'log_path': LOG,
            'entrypoint': entrypoint,
            'state_directory': DATA,
            'checkpoint': DATA + '/langgraph.sqlite',
            'thread_id': self._persona['id'],
            'tool_aliases': {name: name.replace('.', '__') for name in config['allowed_tools']},
        }
        node.setFile(CONFIG, json.dumps(config, indent=2, allow_nan=False) + '\n')
        node.appendStartCommand(shlex.join([*command_prefix, *command]) +
                                f' > {LOG} 2>&1', fork=True)

    @staticmethod
    def _toolNames(app):
        """Validate the LangChain manifest and collect its callable tools."""
        tools = app.source / app.tools
        manifest = json.loads((tools / 'tools.json').read_text())
        names = set()
        for tool in manifest:
            if (not re.fullmatch(re.escape(app.name) + r'\.[a-z][a-z0-9_]*', tool['name'])
                    or tool['name'] in names
                    or not re.fullmatch(r'[a-zA-Z_]\w*:[a-zA-Z_]\w*', tool['handler'])):
                raise ValueError('invalid or duplicate tool name or handler')
            if not (tools / (tool['handler'].split(':')[0] + '.py')).is_file():
                raise ValueError('tool handler module not found')
            names.add(tool['name'])
        if not names:
            raise ValueError('application must define LangChain tools')
        return names

    def _configuration(self):
        # Select the resident's callable tools.
        names = {name for app in self._apps.values() for name in self._toolNames(app)}
        selected = sorted(names) if self._tools is None else self._tools
        if not set(selected) <= names:
            raise ValueError('tools are not installed: ' + str(sorted(set(selected) - names)))
        return {
            'root': ROOT,
            'clock': self._clock_url,
            'packages': list(self._apps),
            'allowed_tools': selected,
            'tool_config': {name: app.configuration for name, app in self._apps.items()},
        }

    def _installApps(self, node):
        """Stage installed service tools and their client libraries."""
        # Copy service tools and resolve their Python dependencies together.
        requirements = ['jsonschema>=4.23,<5', *self._python_requirements]
        for name, app in self._apps.items():
            if app.software:
                node.addSoftware(' '.join(app.software))
            requirements.extend(app.requirements)
            tools = app.source / app.tools
            for path, relative in self._appFiles(app.source):
                if path.is_relative_to(tools):
                    relative = path.relative_to(tools)
                node.importFile(str(path), f'{ROOT}/packages/{name}/{relative.as_posix()}')
        node.addBuildCommand(ROOT + '/venv/bin/python -m pip install ' +
                             shlex.join(dict.fromkeys(requirements)))

        # Set permissions and labels for the installed application.
        node.addBuildCommandAtEnd('chmod -R go-w ' + ROOT)
        node.addBuildCommandAtEnd('chmod 600 ' + CONFIG)
        node.setLabel('org.emuvista.agent.id', self._persona['id'])
        node.setLabel('org.emuvista.agent.state-directory', DATA)
