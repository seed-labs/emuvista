"""One AgentSoul and one decision stream per resident device."""

from datetime import datetime
import json
from pathlib import Path
from threading import Lock
from uuid import uuid4

from emuvista.agentsoul import AgentSoul
from decision import choose
from emuvista.agentsoul.llm import LLM
from emuvista_agent.persona import possession_overview


class ObservationFailed(Exception):
    """The caller may resubmit this observation. No activity was dispatched."""


def previous_action(text):
    return {'source': 'device', 'person': 'self', 'origin': 'previous_actions',
            'transient': True, 'content': text}


class Resident:
    def __init__(self, config, generate, emit):
        self.config = config
        self.llm = LLM(generate)
        self.emit = emit
        self.identity = config['persona']['id']
        persona = config['persona']
        fields = ('name', 'background', 'interests', 'relationships', 'overview', 'knowledge', 'instructions')
        self.profile = {field: persona[field] for field in fields if field in persona}
        self.profile['possessions'] = possession_overview(persona.get('possessions', {}))
        self.profile['apps'] = sorted({
            tool.split('.')[0] for tool in config.get('allowed_tools', [])})
        self.settings = config['soul']
        self.log = Path(config['framework']['log_path'])
        self.offset = None
        self._game_lock = Lock()
        self._load()

    def _load(self):
        self.soul = AgentSoul(self.llm, physical_world='game.command' in self.config.get('allowed_tools', ()),
                              initial_hunger=self.settings.get('initial_hunger', 0))
        data = self.soul.load(self.settings)
        self.seen = data.get('seen', [])
        self.activity = data.get('activity')
        self.feedback = data.get('feedback', [])

    def _save(self):
        self.soul.save(self.settings, {'seen': self.seen, 'activity': self.activity, 'feedback': self.feedback})

    def game_command(self, context, arguments):
        """Keep parallel tool calls in game order, including their clock reads and checkpoints."""
        with self._game_lock:
            reply = context.tools.invoke('game.command', arguments)
            event = getattr(reply, 'physical_event', None)
            if reply.get('action_status') == 'completed' and event:
                # Retry only the receipt. The game has already consumed the item or changed the bed.
                for attempt in range(2):
                    try:
                        self.soul.apply_physical_event(context.clock.now().isoformat(), event)
                        self._save()
                        break
                    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                        if attempt or isinstance(error, ValueError):
                            self.emit('soul_error', error=f'Physical event sync failed ({type(error).__name__}).')
                            break
            return reply

    def wake_if_rested(self, context, now=None):
        if not self.soul.sleeping:
            return False
        if not self.soul.advance(now or context.clock.now(), idle=False).get('natural_wake'):
            return False
        try:
            reply = self.game_command(context, {'command': 'wake'})
        except OSError as error:
            self.emit('soul_error', error=f'Natural wake failed ({type(error).__name__}).')
            return False
        return reply.get('action_status') == 'completed' and not self.soul.sleeping

    def observe(self, events, now):
        """One clock reading and one decision per batch, even if observation needs a retry."""
        pending, fresh = [], []
        for event in events:
            key = [event['source'], event['type'], event.get('event_id')]
            if key[-1]:
                if key in self.seen or key in fresh:
                    continue
                fresh.append(key)
            pending.append(event)
        if not pending:
            return None

        meta = {'observation_id': uuid4().hex, 'feedback_count': len(self.feedback),
                'sources': list(dict.fromkeys(event['source'] for event in pending))}
        try:
            stamp = now()
            self.observed_at = datetime.fromisoformat(stamp)
            meta['simulation_time'] = stamp
            self.emit('soul_observing', **meta)
            inputs = list(self.feedback)
            if self.activity:
                outcome = self.activity.get('outcome', 'Outcome unconfirmed. Check before retrying.')
                inputs.append(previous_action('Intended activity: ' + self.activity['objective'] + '. ' + outcome))
            for event in pending:
                if event['source'] == 'device':
                    inputs.append(previous_action(event['text']))
                elif event['source'] == 'schedule':
                    inputs.append({'source': 'schedule', 'person': 'self', 'content': event['text'], 'time': stamp})
                elif event.get('person'):
                    inputs.append({'source': event['source'], 'person': event['person'], 'content': event['text']})
                else:
                    inputs.append(event)

            scene = None
            for attempt in range(2):
                try:
                    if scene is None:
                        scene = self.soul.update(time=stamp, result=inputs)
                    decision, objective = choose(self.llm, self.profile, scene)
                    break
                except (ValueError, TypeError, KeyError):
                    if attempt:
                        raise
            self.seen = (self.seen + fresh)[-256:]
            self.feedback = []
            # Persist the intention before dispatch so a restart cannot imply success.
            self.activity = {'objective': objective} if decision == 'act' else None
            self._save()
        except Exception as error:
            # Never fall back to giving the executor a raw message or a malformed decision.
            detail = type(error).__name__
            self.emit('soul_error', **meta, error=f'Observation or decision failed ({detail}). No action sent.')
            self._load()
            raise ObservationFailed from None

        self.emit('soul_decision', **meta, decision=decision, objective=objective)
        if decision == 'wait':
            return None
        self.offset = self.log.stat().st_size if self.log.exists() else 0
        return {'observation_id': meta['observation_id'], 'objective': objective}

    def finish(self, outcome, receipts=()):
        """Read only completed app calls from this activity. Never ingest shell commands or model reasoning."""
        if not self.activity or 'outcome' in self.activity:
            return
        records = []
        if self.offset is not None and self.log.is_file():
            with self.log.open('rb') as stream:
                stream.seek(self.offset)
                for line in stream:
                    try:
                        call = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if not isinstance(call, dict) or call.get('event') != 'tool_call':
                        continue
                    if call.get('agent') != self.identity or not isinstance(call.get('tool'), str):
                        continue
                    if call['tool'] == 'persona.read':
                        continue
                    result = {key: call[key] for key in ('status', 'result', 'error') if key in call}
                    records.append({'tool': call['tool'], 'result': result})
        self.offset = None
        self.activity['outcome'] = outcome
        for record in [*records, *receipts][-12:]:
            text = json.dumps(record['result'], ensure_ascii=False)
            if len(text) > 1600:
                record['result'] = {'preview': text[:1600], 'truncated': True}
            self.feedback.append(record)
        self._save()
