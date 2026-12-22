"""One AgentSoul and one decision stream per resident device."""

from datetime import datetime
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from emuvista.agentsoul import AgentSoul, checkpoint
from decision import choose
from emuvista.agentsoul.llm import LLM
from emuvista_agent.http import request, ServiceHTTPError
from emuvista_agent.redaction import Redactor
from emuvista_agent.persona import possession_overview


class ObservationFailed(Exception):
    """The caller may resubmit this observation. No activity was dispatched."""


def previous_action(text):
    return {'source': 'device', 'person': 'self', 'origin': 'previous_actions',
            'transient': True, 'content': text}


class Resident:
    def __init__(self, config, generate, emit):
        self.llm = LLM(generate)
        self.emit = emit
        self.identity = config['identity']
        self.clean = Redactor(config).clean
        persona = config['persona']
        fields = ('name', 'background', 'interests', 'relationships', 'knowledge', 'instructions')
        self.profile = self.clean({field: persona[field] for field in fields if field in persona})
        self.profile['possessions'] = self.clean(possession_overview(persona.get('possessions', {})))
        self.profile['apps'] = config['skills'] if 'skills' in config else sorted({
            tool.split('.')[0] for tool in config.get('allowed_tools', [])})
        self.path = Path(config['soul']['checkpoint'])
        self.log = Path(config['framework']['log_path'])
        self.offset = None
        self._load()

    def _load(self):
        self.soul = AgentSoul(self.llm)
        self.seen = []
        self.activity = None
        self.feedback = []
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if data['resident'] != self.identity:
                raise ValueError('AgentSoul state belongs to another resident')
            checkpoint.restore(self.soul, data['soul'])
            self.seen = data['seen']
            self.activity = data['activity']
            self.feedback = data['feedback']

    def _save(self):
        data = {'resident': self.identity, 'seen': self.seen, 'activity': self.activity, 'feedback': self.feedback,
                'soul': checkpoint.snapshot(self.soul)}
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
        temp.replace(self.path)

    def observe(self, events, now):
        """One clock reading and one decision per batch, even if observation needs a retry."""
        pending, fresh = [], []
        for event in events:
            event = self.clean(event)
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
            objective = self.clean(objective)
            self.seen = (self.seen + fresh)[-256:]
            self.feedback = []
            # Persist the intention before dispatch so a restart cannot imply success.
            self.activity = {'objective': objective} if decision == 'act' else None
            self._save()
        except Exception as error:
            # Never fall back to giving the executor a raw message or a malformed decision.
            detail = f'HTTP {error.status}' if isinstance(error, ServiceHTTPError) else type(error).__name__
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
                    result = {key: call[key] for key in ('status', 'result', 'error') if key in call}
                    records.append({'tool': call['tool'], 'result': result})
        self.offset = None
        self.activity['outcome'] = outcome
        for record in [*records, *receipts][-12:]:
            record = self.clean(record)
            text = json.dumps(record['result'], ensure_ascii=False)
            if len(text) > 1600:
                record['result'] = {'preview': text[:1600], 'truncated': True}
            self.feedback.append(record)
        self._save()


def main():
    """DSH owns the device loop. Its private child keeps Python cognition alive across turns."""
    config = json.loads(Path('/etc/emuvista-agent/config.json').read_text())
    route = config['soul']

    def generate(messages, *, response_format):
        response = request({'url': route['url'], 'timeout': 120}, '/chat/completions', method='POST',
                           headers={'Authorization': 'Bearer ' + os.environ['LLM_API_KEY']},
                           body={'model': route['model'], 'messages': messages, 'response_format': response_format})
        return response['choices'][0]['message']['content']

    def emit(event, **fields):
        print(json.dumps({'event': event, **fields}), flush=True)

    def now():
        return request({'url': config['clock']}, '/time')['time']

    resident = Resident(config, generate, emit)
    for line in sys.stdin:
        message = json.loads(line)
        if 'events' in message:
            try:
                action = resident.observe(message['events'], now)
                print(json.dumps({'action': action}), flush=True)
            except ObservationFailed:
                print(json.dumps({'retry': True}), flush=True)
        else:
            resident.finish(message['outcome'], message['receipts'])


if __name__ == '__main__':
    main()
