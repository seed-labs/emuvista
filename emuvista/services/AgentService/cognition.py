"""One persistent Python AgentSoul instance for the DSH resident plugin."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
from traceback import extract_tb

from emuvista.agentsoul import AgentSoul, checkpoint
from emuvista.agentsoul.llm import LLM
from emuvista_agent.http import request
from emuvista_agent.redaction import Redactor


class Needs:
    """Signal unmet needs once per interval, rearming immediately after relief."""

    threshold = 3.0
    interval = timedelta(minutes=30)
    messages = {'hunger': '我饿了。', 'fatigue': '我很累。', 'social': '我想找人聊聊。', 'insecurity': '我有些不安。'}

    def __init__(self):
        self.last = {}

    def check(self, now, scores, idle):
        due = []
        for key, score in scores.items():
            if score < self.threshold:
                self.last.pop(key, None)
            elif idle and (key not in self.last or now - self.last[key] >= self.interval):
                due.append(key)
                self.last[key] = now
        return due


class Cognition:
    def __init__(self, config):
        self.config = config
        self.clean = Redactor(config).clean
        self.path = Path(config['soul']['checkpoint'])
        self.profile = self.clean({key: config['persona'][key] for key in
                                  ('name', 'background', 'interests', 'relationships') if key in config['persona']})
        self.load()

    def load(self):
        self.soul = AgentSoul(LLM(self.generate))
        self.needs = Needs()
        self.seen = []
        self.time = None
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if data['resident'] != self.config['identity']:
                raise ValueError('AgentSoul state belongs to another resident')
            checkpoint.restore(self.soul, data['soul'])
            self.time = datetime.fromisoformat(data['soul']['time'])
            self.seen = data['seen']
            self.needs.last = {k: datetime.fromisoformat(v) for k, v in data['last'].items()}

    def save(self):
        data = {'resident': self.config['identity'], 'soul': checkpoint.snapshot(self.soul),
                'seen': self.seen, 'last': {k: v.isoformat() for k, v in self.needs.last.items()}}
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
        temp.replace(self.path)

    def generate(self, messages, *, response_format):
        route = self.config['soul']
        background = '居民背景（仅供理解人物，不作为新事件的证据）' + json.dumps(self.profile, ensure_ascii=False)
        messages = [dict(messages[0], content=background + '\n' + messages[0]['content']), *messages[1:]]
        response = request({'url': route['url'], 'timeout': 120}, '/chat/completions', method='POST',
                           headers={'Authorization': 'Bearer ' + os.environ['LLM_API_KEY']},
                           body={'model': route['model'], 'messages': messages, 'response_format': response_format})
        return response['choices'][0]['message']['content']

    def tick(self, stamp, idle):
        now = datetime.fromisoformat(stamp)
        if self.time and now <= self.time:
            return {}
        scores = self.soul.advance(stamp)['scores']['needs']
        due = self.needs.check(now, scores, idle)
        first = self.time is None
        self.time = now
        if first or due:
            self.save()
        return {'needs': due, 'stimulus': ''.join(self.needs.messages[key] for key in due)}

    def step(self, events):
        # Read time inside the serialized operation so no queued tick can overtake it.
        stamp = request({'url': self.config['clock']}, '/time')['time']
        fresh = []
        for event in events:
            key = [event['source'], event['id']]
            if key not in self.seen:
                self.seen.append(key)
                fresh.extend(event['records'])
        self.seen = self.seen[-512:]
        result = self.clean(fresh) or None
        # V0.2 can resume an unfinished observation only with the original time and input.
        retried = False
        try:
            prompt = self.soul.update(stamp, result)
        except ValueError:
            retried = True
            prompt = self.soul.update(stamp, result)
        self.time = datetime.fromisoformat(stamp)
        self.needs.check(self.time, self.soul.advance(stamp)['scores']['needs'], idle=False)
        self.save()
        return {'time': stamp, 'prompt': self.clean(prompt), 'records': len(fresh), 'retried': retried}


def main():
    resident = Cognition(json.loads(Path('/etc/emuvista-agent/config.json').read_text()))
    for line in sys.stdin:
        item = json.loads(line)
        try:
            reply = resident.tick(item['time'], item['idle']) if 'idle' in item else resident.step(item['events'])
        except Exception as error:
            # Do not carry a partially written observation into a different step.
            resident.load()
            # Log the failure location without exposing the model response or private inputs.
            frame = extract_tb(error.__traceback__, limit=-1)[0]
            reply = {'error': f'{type(error).__name__} in {Path(frame.filename).name}:{frame.lineno}'}
        print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
