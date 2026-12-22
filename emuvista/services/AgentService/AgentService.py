"""Native SEED service for container-local agents."""

import os
from pathlib import Path
import re
from seedemu.core import Service
from .ClockServer import ClockServer
from .AgentServer import DshAgentServer
from .AgentTemplates import DSH_DOCKER_IMAGES
from .LangChainAgentServer import LangChainAgentServer
from .ToolPackage import ToolPackage

DEFAULT_FRAMEWORK = 'langchain'
SERVER_TYPES = {'langchain': LangChainAgentServer, 'dsh': DshAgentServer}


class AgentService(Service):
    DOCKER_IMAGES = DSH_DOCKER_IMAGES

    def __init__(self, tools=(), model_settings=None):
        super().__init__()
        self.addDependency('Base', False, False)
        self.addDependency('Routing', False, False)
        self._packages = {}
        self._nodes = set()
        self._person_ids = set()
        self.clock = ClockServer()
        self._pending_targets[self.clock.vnode] = self.clock
        settings = os.environ if model_settings is None else model_settings
        self._model_settings = {name: value for name, value in settings.items()
                                if name.startswith(('LLM_', 'AGENT_'))}
        for package in tools:
            self.addToolPackage(package)

    def addToolPackage(self, package):
        if self._nodes:
            raise RuntimeError('add tool packages before rendering')
        if isinstance(package, dict):
            package = ToolPackage(package['name'], package['source'],
                                  configuration=package.get('configuration'),
                                  per_instance=package.get('per_instance', False),
                                  requirements=package.get('requirements', ()),
                                  software=package.get('software', ()),
                                  notifications=package.get('notifications'))
        if not isinstance(package, ToolPackage):
            raise TypeError('expected ToolPackage or tool package export')
        if package.name in self._packages:
            existing = self._packages[package.name]
            if (existing.source != package.source
                    or existing.per_instance != package.per_instance
                    or ((existing._manifest is not None or package._manifest is not None)
                        and existing.manifest != package.manifest)
                    or existing.requirements != package.requirements or existing.software != package.software
                    or existing.notifications != package.notifications):
                raise ValueError('conflicting tool package: ' + package.name)
            for instance, settings in package.configuration.items():
                if instance in existing.configuration and existing.configuration[instance] != settings:
                    raise ValueError('conflicting tool instance: ' + instance)
                existing.configuration[instance] = settings
            return self
        self._packages[package.name] = package
        return self

    def addToolsFrom(self, service):
        """A provider's getAgentTools() returns its service-owned ToolPackage."""
        return self.addToolPackage(service.getAgentTools())

    def addNetworkTools(self):
        return self.addToolPackage(ToolPackage('network', Path(__file__).parent / 'tools/network'))

    def addPkiTools(self):
        """Copy PKI tools into agents; all selected tools are available by default."""
        return self.addToolPackage(ToolPackage(
            'pki', Path(__file__).parent / 'tools/pki',
            requirements=('pydantic>=2,<3',), software=('openssl', 'coreutils'),
        ))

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
        server = self._createServer(framework).setPersona(config)
        index = 1
        while 'agent_' + str(index) in self._pending_targets:
            index += 1
        server.vnode = 'agent_' + str(index)
        self._pending_targets[server.vnode] = server
        return server

    def _createServer(self, framework=DEFAULT_FRAMEWORK):
        if not isinstance(framework, str) or framework not in SERVER_TYPES:
            raise ValueError('unknown agent framework: ' + str(framework))
        return SERVER_TYPES[framework](self._packages, self.clock, self._model_settings)

    def _doConfigure(self, node, server):
        key = (node.getAsn(), node.getName())
        if key in self._nodes:
            raise ValueError('bind each agent and the clock to separate nodes')
        if server is self.clock:
            self.clock.configure(node)
            self._nodes.add(key)
            return
        persona = server._persona
        if not isinstance(persona, dict):
            raise TypeError('persona must be a JSON object')
        person_id = persona.get('id')
        if not isinstance(person_id, str) or not person_id.strip():
            raise ValueError('persona requires a stable, non-empty person id')
        if not isinstance(persona.get('accounts', {}), dict):
            raise TypeError('persona accounts must be an object')
        if person_id in self._person_ids:
            raise ValueError('duplicate person id: ' + person_id)
        if not server.getDisplayName():
            server.setDisplayName(persona.get('name') or 'Agent ' + person_id)
        self._nodes.add(key)
        self._person_ids.add(person_id)

    def getName(self):
        return 'AgentService'

    def print(self, indent):
        return ' ' * indent + 'AgentService layer\n'
