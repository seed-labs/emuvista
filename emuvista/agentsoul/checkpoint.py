"""JSON state at a completed observation boundary, owned by one resident."""

from datetime import datetime


def snapshot(soul):
    """Keep the state needed to continue an observation sequence, excluding the LLM and indexes."""
    memory = soul.memory
    character = soul.character_state
    return {
        'time': soul._time.isoformat(),
        'last_memory': soul._last_memory.isoformat(),
        'aliases': soul.observation.aliases,
        'recent': soul.observation._recent_events,
        'episodes': memory._episodic,
        'last_event': memory._last_event_number,
        'impressions': memory._semantic,
        'changes': {person: list(events) for person, events in memory._changes.items()},
        'scores': character._scores,
        'anchors': {name: (start.isoformat(), value) for name, (start, value) in character._anchors.items()},
        'sleeping': character._sleeping,
        'evaluated': character._events,
    }


def restore(soul, data):
    """Restore a fresh instance before its first update, rebuilding derived retrieval indexes."""
    soul._start_clock(datetime.fromisoformat(data['time']))
    soul._last_memory = datetime.fromisoformat(data['last_memory'])
    soul.observation.aliases = data['aliases']
    soul.observation._recent_events = data['recent']
    memory = soul.memory
    episodes = {}
    for event in data['episodes'].values():
        episodes.setdefault(event['persons'][0], []).append(event)
    memory.upsert_events(episodes)
    # Grouping by participant above must not change tie-breaking in memory retrieval.
    memory._episodic = {key: memory._episodic[key] for key in data['episodes']}
    memory._last_event_number = data['last_event']
    memory._semantic = data['impressions']
    # Consolidation tests the identity of each pending version against the current episode.
    memory._changes = {person: {key: memory._episodic[key] for key in ids}
                       for person, ids in data['changes'].items()}
    character = soul.character_state
    character._scores = data['scores']
    character._anchors = {name: (datetime.fromisoformat(start), value)
                          for name, (start, value) in data['anchors'].items()}
    character._sleeping = data['sleeping']
    character._events = data['evaluated']
