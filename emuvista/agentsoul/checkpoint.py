"""Save one resident at a completed observation boundary, without LLMs or indexes."""

from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path

from .character_state.state_value import StateValue
from .memory.infrastructure.store import save_json


def snapshot(soul):
    cognition = soul._cognition
    with cognition._lock:
        if cognition._unfinished is not None:
            raise RuntimeError('Cannot checkpoint an unfinished observation')
        character = cognition.character_state

        def values(group):
            return {key: {**asdict(value), 'anchor_time': value.anchor_time.isoformat()}
                    for key, value in group.items()}

        return {
            'time': cognition._time.isoformat(),
            'last_memory': cognition._scheduler.last_check.isoformat(),
            'memory': cognition.memory.snapshot(),
            'aliases': cognition.observation.aliases,
            'recent': cognition.situation._recent._entries,
            'emotions': values(character._emotions),
            'needs': values(character._needs),
            'sleeping': character._sleeping,
            'physical_world': character.physical_world,
            'physical_event_ids': sorted(cognition._physical_event_ids),
        }


def restore(soul, data):
    """Restore a fresh instance. Memory rebuilds its own search indexes."""
    def values(group):
        return {key: StateValue(**{**item, 'anchor_time': datetime.fromisoformat(item['anchor_time'])})
                for key, item in group.items()}

    cognition = soul._cognition
    cognition._start_clock(datetime.fromisoformat(data['time']))
    cognition._scheduler.last_check = datetime.fromisoformat(data['last_memory'])
    cognition.memory.restore(data['memory'])
    cognition.observation.aliases = data['aliases']
    cognition.situation._recent._entries = data['recent']
    character = cognition.character_state
    character._emotions = values(data['emotions'])
    character._needs = values(data['needs'])
    character._sleeping = data['sleeping']
    cognition._physical_event_ids = set(data.get('physical_event_ids', ()))
    character.physical_world = character.physical_world or data.get('physical_world', False)


def load(soul, settings):
    """Resume only this resident's saved observations and state."""
    path = Path(settings['checkpoint'])
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.pop('resident') != settings['resident']:
        raise ValueError('AgentSoul state belongs to another resident')
    if data.get('interview_sha256'):
        raise ValueError('This checkpoint contains imported interview memories. Use a fresh state directory.')
    restore(soul, data.pop('soul'))
    signals = soul._cognition.character_state.signals
    signals.last = {k: datetime.fromisoformat(v) for k, v in data.pop('last', {}).items()}
    return data


def save(soul, settings, metadata):
    """Commit session progress and the corresponding cognitive state together."""
    signals = soul._cognition.character_state.signals
    save_json(settings['checkpoint'], {
        **metadata, 'resident': settings['resident'],
        'last': {key: time.isoformat() for key, time in signals.last.items()},
        'soul': snapshot(soul),
    })
