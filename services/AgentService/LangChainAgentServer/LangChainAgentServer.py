"""Generate the LangGraph configuration for one resident."""

import json
from pathlib import Path
import shlex

from ..AgentServer import AgentServer
from ..AgentTemplates import DATA, ENV_FILE, LOG, ROOT, PersonaTemplates


class LangChainAgentServer(AgentServer):
    _python_requirements = ('langchain==1.4.9', 'langchain-openai==1.7.4',
                            'langgraph-checkpoint-sqlite==3.1.3')

    def install(self, node):
        config = self._configuration()
        self._installToolPackages(node, config, ('python-dotenv>=1,<2', *self._python_requirements))
        directory = Path(__file__).parent
        for path in (directory / 'runtime').glob('*.py'):
            node.importFile(str(path), ROOT + '/emuvista_agent/' + path.name)
        node.importFile(PersonaTemplates.__file__, ROOT + '/emuvista_agent/resident.py')

        environment = {'PYTHONPATH': ROOT, 'PYTHONDONTWRITEBYTECODE': '1',
                       'VIRTUAL_ENV': ROOT + '/venv',
                       'PATH': ROOT + '/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}
        command_prefix = ['env', *(key + '=' + value for key, value in environment.items())]
        if self._environment_file:
            self._mountEnvironment(node)
            command_prefix = ['python3', ROOT + '/emuvista_agent/launch.py', ENV_FILE,
                              json.dumps(['LLM_', 'AGENT_']), *command_prefix]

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
        self._writeConfig(node, config)
        node.appendStartCommand(shlex.join([*command_prefix, *command]) +
                                f' > {LOG} 2>&1', fork=True)
        self._installed = True
