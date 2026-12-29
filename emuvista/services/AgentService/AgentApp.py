"""Application metadata supplied by a Service or Bundle at compile time."""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AgentApp:
    """Paths to the Skill, tools and notification client are relative to source."""

    name: str
    source: Path
    skill: str = 'skill'
    tools: str = 'tools'
    configuration: dict = field(default_factory=dict)
    requirements: tuple[str, ...] = ()
    software: tuple[str, ...] = ()
    notifications: dict = field(default_factory=dict)
    per_instance: bool = False
