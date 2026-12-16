"""Service-owned tool source copied into agent nodes."""

import json
import re
from pathlib import Path


class ToolPackage:
    def __init__(self, name, source, *, requirements=(), software=(), configuration=None,
                 notifications=None, per_instance=False):
        if not re.fullmatch(r'[a-z][a-z0-9_]*', name):
            raise ValueError('invalid tool package name')
        self.name = name
        self.per_instance = per_instance
        self.source = Path(source).resolve()
        # An application owns a single Skill and keeps its LangChain files in tools/.
        self.skill = Path('skill') if (self.source / 'skill/SKILL.md').is_file() else Path('skills', name)
        self.tools = self.source / 'tools' if (self.source / 'tools/tools.json').is_file() else self.source
        self.requirements = tuple(requirements)
        self.software = tuple(software)
        self.configuration = json.loads(json.dumps(configuration or {}, allow_nan=False))
        if per_instance and any(not re.fullmatch(r'[a-z][a-z0-9-]*', key) for key in self.configuration):
            raise ValueError('invalid instance Skill name')
        self.notifications = notifications
        self._manifest = None

    @property
    def skill_names(self):
        """An app can serve every provider or have one installation per provider."""
        if not (self.source / self.skill / 'SKILL.md').is_file():
            return ()
        return tuple(self.configuration) if self.per_instance else (self.name,)

    @property
    def manifest(self):
        """Load the LangChain tool definitions when that framework needs them."""
        if self._manifest is not None:
            return self._manifest
        manifest = json.loads((self.tools / 'tools.json').read_text())
        names = set()
        for tool in manifest:
            if (not re.fullmatch(re.escape(self.name) + r'\.[a-z][a-z0-9_]*', tool['name'])
                    or tool['name'] in names
                    or not re.fullmatch(r'[a-zA-Z_]\w*:[a-zA-Z_]\w*', tool['handler'])):
                raise ValueError('invalid or duplicate tool name or handler')
            if not (self.tools / (tool['handler'].split(':')[0] + '.py')).is_file():
                raise ValueError('tool handler module not found')
            names.add(tool['name'])
        if not names:
            raise ValueError('tool package must define tools')
        self._manifest = manifest
        return manifest

    @manifest.setter
    def manifest(self, manifest):
        self._manifest = manifest

    def files(self):
        for path in sorted(self.source.rglob('*')):
            if any(p in {'__pycache__', '.git', '.venv'} for p in path.relative_to(self.source).parts):
                continue
            if path.is_symlink():
                raise ValueError('tool source must not contain symlinks')
            if path.is_file():
                yield path, path.relative_to(self.tools if path.is_relative_to(self.tools) else self.source)
