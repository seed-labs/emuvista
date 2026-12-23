"""Native SEED service for container-local agents."""

from pathlib import Path
import re

from dotenv import dotenv_values
from seedemu.core import Service
from .AgentServer import DshAgentServer
from .AgentTemplates import DSH_DOCKER_IMAGES, ENV_FILE
from .LangChainAgentServer import LangChainAgentServer

DEFAULT_FRAMEWORK = 'dsh'
SERVER_TYPES = {'dsh': DshAgentServer, 'langchain': LangChainAgentServer}


class AgentService(Service):
    DOCKER_IMAGES = DSH_DOCKER_IMAGES

    def __init__(self, env_file='.env'):
        super().__init__()
        self.addDependency('Base', False, False)
        self.addDependency('Routing', False, False)
        self._clock = None
        self._apps = {}
        self._person_ids = set()
        self._env_file = Path(env_file).resolve(strict=True)
        self.model_settings = dotenv_values(self._env_file, interpolate=False)

    def setClock(self, clock):
        self._clock = clock
        return self

    def addToolsFrom(self, system):
        """Register the application once and combine its service instances."""
        app = system.getAgentTools()
        if app is None:
            return self
        if not re.fullmatch(r'[a-z][a-z0-9_]*', app.name):
            raise ValueError('invalid application name')
        if app.name in self._apps:
            self._apps[app.name].configuration.update(app.configuration)
        else:
            self._apps[app.name] = app
        return self

    def install(self, vnode, *, framework=DEFAULT_FRAMEWORK):
        if not isinstance(vnode, str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,49}', vnode):
            raise ValueError('invalid agent virtual node name')
        if vnode not in self._pending_targets:
            server = self._createServer(framework)
            server.vnode = vnode
            self._pending_targets[vnode] = server
        return self._pending_targets[vnode]

    def createagent(self, config, *, framework=DEFAULT_FRAMEWORK):
        """Create one person's agent; normal SEED bindings select its host."""
        index = 1
        while f'agent_{index}' in self._pending_targets:
            index += 1
        return self.install(f'agent_{index}', framework=framework).setPersona(config)

    def _createServer(self, framework):
        return SERVER_TYPES[framework](self._apps)

    def _doConfigure(self, node, server):
        persona = server._persona
        if persona['id'] in self._person_ids:
            raise ValueError('duplicate person id: ' + persona['id'])
        self._person_ids.add(persona['id'])
        server.setDisplayName(persona['name'])

    def _doInstall(self, node, server):
        # All layers have resolved their node bindings by the install phase.
        server._clock_url = self._clock.getURL()
        node.addSharedFolder(ENV_FILE, str(self._env_file), read_only=True)
        super()._doInstall(node, server)

    def getName(self):
        return 'AgentService'

    def print(self, indent):
        return ' ' * indent + 'AgentService layer\n'
