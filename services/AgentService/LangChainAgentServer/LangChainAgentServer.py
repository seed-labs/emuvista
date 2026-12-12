"""Generate the LangGraph configuration for one resident."""

import json
from pathlib import Path
import shlex

from seedemu.core import Scope, ScopeTier

from ..AgentServer import AgentServer
from ..AgentTemplates import CONFIG, DATA, LOG, MODEL_API_KEY_OPTION, ROOT, PersonaTemplates


class LangChainAgentServer(AgentServer):
    _python_requirements = ('langchain==1.4.9', 'langchain-openai==1.7.4',
                            'langgraph-checkpoint-sqlite==3.1.3')

    def install(self, node):
        node.setOption(MODEL_API_KEY_OPTION, Scope(ScopeTier.Global))
        config = self._configuration()
        self._installToolPackages(node, config)
        directory = Path(__file__).parent
        for path in (directory / 'runtime').glob('*.py'):
            node.importFile(str(path), ROOT + '/emuvista_agent/' + path.name)
        node.importFile(PersonaTemplates.__file__, ROOT + '/emuvista_agent/resident.py')

        environment = {'PYTHONPATH': ROOT, 'PYTHONDONTWRITEBYTECODE': '1',
                       'VIRTUAL_ENV': ROOT + '/venv',
                       'PATH': ROOT + '/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}
        settings = ('LLM_MODEL', 'LLM_BASE_URL', 'AGENT_MAX_STEPS', 'AGENT_MAX_CYCLES',
                    'AGENT_DEFAULT_REST_SECONDS', 'AGENT_START_DELAY_SECONDS')
        environment.update((key, self._model_settings[key]) for key in settings
                           if self._model_settings.get(key) is not None)
        command_prefix = ['env', *(f'{key}={value}' for key, value in environment.items())]

        # Add the LangGraph application and its native checkpoint settings.
        entrypoint = ROOT + '/framework/main.py'
        node.setFile(entrypoint, Path(__file__).with_name('application.py').read_text())
        command = [ROOT + '/venv/bin/python', '-u', entrypoint]
        config['framework'] = {
            'name': 'langchain',
            'entrypoint': entrypoint,
            'state_directory': DATA,
            'checkpoint': DATA + '/langgraph.sqlite',
            'thread_id': config['identity'],
            'tool_aliases': {name: name.replace('.', '__') for name in config['allowed_tools']},
        }
        node.setFile(CONFIG, json.dumps(config, indent=2, allow_nan=False) + '\n')
        node.appendStartCommand(shlex.join([*command_prefix, *command]) +
                                f' > {LOG} 2>&1', fork=True)

    def _configuration(self):
        # Select the resident's callable tools.
        names = {tool['name'] for package in self._packages.values() for tool in package.manifest}
        selected = sorted(names) if self._tools is None else self._tools
        if not set(selected) <= names:
            raise ValueError('tools are not installed: ' + str(sorted(set(selected) - names)))
        return {
            'identity': self._persona['id'],
            'root': ROOT,
            'clock': self._clock.getURL(),
            'packages': list(self._packages),
            'allowed_tools': selected,
            'tool_config': {name: package.configuration for name, package in self._packages.items()},
            'persona': self._persona,
        }

    def _installToolPackages(self, node, config):
        """Stage installed service tools and their client libraries."""
        node.addSoftware('python3 python3-venv ca-certificates')
        node.addBuildCommand('python3 -m venv ' + ROOT + '/venv')
        node.addBuildCommand('install -d -m 700 ' + DATA)
        for path in (Path(__file__).parents[1] / 'tools/clients').glob('*.py'):
            node.importFile(str(path.resolve()), ROOT + '/emuvista_agent/' + path.name)

        # Copy service tools and resolve their Python dependencies together.
        requirements = ['jsonschema>=4.23,<5', *self._python_requirements]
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
