"""Save one resident at a completed observation boundary, without LLMs or indexes."""

from dataclasses import asdict
from datetime import datetime

from .character_state.state_value import StateValue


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
