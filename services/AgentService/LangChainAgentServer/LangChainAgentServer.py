"""Generate the LangGraph configuration for one resident."""

from pathlib import Path
import shlex

from ..AgentServer import AgentServer, DATA, LOG, ROOT


class LangChainAgentServer(AgentServer):
    _python_requirements = ('langchain==1.4.9', 'langchain-openai==1.7.4',
                            'langgraph-checkpoint-sqlite==3.1.3')

    def install(self, node):
        config, command_prefix = super().install(node, python_requirements=self._python_requirements)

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
