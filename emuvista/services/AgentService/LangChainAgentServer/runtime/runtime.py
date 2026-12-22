"""LangChain tool discovery, argument validation and per-agent authorization."""

import importlib
import json
from pathlib import Path
import re
import sys
import time
import types
import uuid
from .clock import ClockClient
from .outcome import ToolOutcomeError


class AgentContext:
    def __init__(self, config):
        self.identity = config['identity']
        self.config = config
        self.persona = config['persona']
        self.id = self.persona['id']
        self.name = self.persona.get('name', self.id)
        self.background = self.persona.get('background', '')
        self.accounts = self.persona.setdefault('accounts', {})
        self.knowledge = self.persona.setdefault('knowledge', {})
        self.possessions = self.persona.setdefault('possessions', {})
        self.tool_config = config.get('tool_config', {})
        self.clock = ClockClient(config['clock'])
        self.observer = None
        self.tools = ToolRegistry(self)

    @classmethod
    def load(cls, path='/etc/emuvista-agent/config.json'):
        return cls(json.loads(Path(path).read_text()))

    def emit(self, event, **fields):
        if self.observer is not None:
            self.observer(event, **fields)


class ToolRegistry:
    def __init__(self, context):
        from jsonschema import Draft202012Validator

        self.context = context
        self.allowed = frozenset(context.config['allowed_tools'])
        self.definitions = {}
        self.paths = {}
        self.validators = {}
        for package in context.config['packages']:
            if not re.fullmatch(r'[a-z][a-z0-9_]*', package):
                raise ValueError('invalid tool package')
            path = Path(context.config['root']) / 'packages' / package
            for definition in json.loads((path / 'tools.json').read_text()):
                name = definition['name']
                if name in self.definitions or not name.startswith(package + '.'):
                    raise ValueError('duplicate or invalid tool definition')
                self.definitions[name] = definition
                self.paths[name] = (package, path)
                self.validators[name] = Draft202012Validator(definition['input_schema'])
        if self.allowed - set(self.definitions):
            raise ValueError('policy grants tools that are not installed')

    def list(self):
        return [{key: definition[key] for key in ('name', 'description', 'input_schema')}
                for name, definition in sorted(self.definitions.items()) if name in self.allowed]

    def invoke(self, name, arguments, *, source='agent'):
        started = time.monotonic()
        call = {'tool': name, 'call_id': uuid.uuid4().hex, 'source': source, 'arguments': arguments}
        try:
            result = self._invoke(name, arguments)
        except Exception as error:
            result = error.result if isinstance(error, ToolOutcomeError) else {'error': str(error)}
            denied = isinstance(error, PermissionError) or result.get('outcome') == 'rejected'
            self.context.emit('tool_call', **call, status='denied' if denied else 'error',
                              duration_ms=round((time.monotonic() - started) * 1000),
                              error=str(error), result=result)
            raise
        self.context.emit('tool_call', **call, status='success', result=result,
                          duration_ms=round((time.monotonic() - started) * 1000))
        return result

    def _invoke(self, name, arguments):
        from jsonschema import ValidationError

        # Check before importing or executing any handler, including nested calls.
        if name not in self.allowed:
            raise PermissionError('tool is not authorized: ' + name)
        definition = self.definitions[name]
        try:
            self.validators[name].validate(arguments)
        except ValidationError as error:
            field = '.'.join(map(str, error.absolute_path)) or 'arguments'
            raise ValueError(f'Invalid {field} ({error.validator})') from None
        package, path = self.paths[name]
        namespace = 'emuvista_tools_' + package
        if namespace not in sys.modules:
            module = types.ModuleType(namespace)
            module.__path__ = [str(path)]
            sys.modules[namespace] = module
        module, handler = definition['handler'].split(':')
        function = getattr(importlib.import_module('.' + module, namespace), handler)
        return function(arguments, self.context)
