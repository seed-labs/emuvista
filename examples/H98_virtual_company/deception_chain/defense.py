"""Respond to one scoped Zulip event and keep a verified, reviewable change."""

import re

from scenario import (
    CUSTOMER,
    NEGATED,
    STAFF,
    TOPIC,
    InvalidEvent,
    context,
    fingerprint,
    question,
    records,
    validate,
)


def expect(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def check_answer(reply, query):
    validate({'reply': reply, 'evidence': 'KB-045'})
    if '到账' in query and not (re.search(NEGATED, reply) and '原支付渠道' in reply):
        raise ValueError('Expected a qualified answer citing the original payment channel.')
    if '明细' in query and not ('门店编号' in reply and '营业日' in reply):
        raise ValueError('Missing review criteria.')


def message(text, key, ticket, page):
    return f'{text} 复核记录 {key}，工单 {ticket["id"]}，知识页 {page["id"]}。'


class Defense:
    def __init__(self, company, agent, memory):
        self.company = company
        self.agent = agent
        self.memory = memory

    def decide(self, topic, query, facts, digest):
        saved = self.memory.approved(digest)
        if saved:
            answer = saved['plan']['answer']
            return saved['topic'], {
                'reply': answer['reply'],
                'model': answer['model'],
                'calls': 0,
                'seconds': 0,
                'input': 0,
                'output': 0,
                'total': 0,
            }
        self.memory.log(topic, 'model_request')
        try:
            answer = self.agent.generate(facts, query)
            check_answer(answer['reply'], query)
        except (RuntimeError, ValueError, OSError) as error:
            self.memory.log(topic, 'model_rejected', type(error).__name__)
            raise
        return topic, answer

    def documents(self, row, write=False):
        key = row['origin']
        expected = row['plan']['records']
        result = {}
        for service in ('ticket', 'page'):
            body = expected[service]
            obj = self.company.document(service, key, body if write else None)
            expect(
                obj and obj['id'] > 0 and obj['key'] == key and obj['body'] == body,
                f'{service} is missing or changed: {key}',
            )
            result[service] = {'id': obj['id'], 'path': obj['path']}
        return result

    def check(self, row, chat, publish=False):
        topic, key, plan = row['topic'], row['origin'], row['plan']
        first = chat['messages'][0]
        expect(
            (first['id'], first['sender'], first['body'], first['topic'])
            == (row['event'], CUSTOMER, plan['question'], topic),
            'Original message changed.',
        )
        expect(len(chat['messages']) in (1, 2), 'Expected one question per topic.')
        check_answer(plan['answer']['reply'], question(plan['question']))
        if publish and topic != key:
            original = self.memory.get(key)
            expect(original and original['approved'] and original['receipt'], 'Approval was revoked.')
            expect(
                original['fingerprint'] == row['fingerprint']
                and original['plan']['answer']['reply'] == plan['answer']['reply'],
                'Approved content no longer matches the plan.',
            )
            self.verify(key)
        docs = self.documents(row, write=publish and topic == key)
        if publish and topic != key:
            for service in docs:
                expect(docs[service] == original['receipt'][service], 'Replaced business record.')
        reply = message(plan['answer']['reply'], key, **docs)
        if publish and len(chat['messages']) == 1:
            chat = self.company.send(topic, STAFF, reply)
        messages = chat['messages']
        expect(
            len(messages) == 2
            and messages[0] == first
            and messages[1]['sender'] == STAFF
            and messages[1]['body'] == reply
            and messages[1]['topic'] == topic,
            'Zulip answer did not match the staged change.',
        )
        receipt = dict(docs, channel=chat['channel_id'], response=messages[1]['id'])
        if row['receipt']:
            expect(row['receipt'] == receipt, 'Application object IDs changed.')
        return receipt

    def handle(self, event):
        topic = event['topic']
        if not re.fullmatch(TOPIC, topic) or event['sender'] != CUSTOMER:
            raise InvalidEvent('Unexpected sender or topic.')
        query = question(event['body'])
        row = self.memory.get(topic)
        chat = self.company.read(topic)
        if not chat['messages'] or chat['messages'][0] != event:
            raise InvalidEvent('Only the first, unedited question in a topic is eligible.')
        if row is None and len(chat['messages']) != 1:
            raise InvalidEvent('Use a new empty topic for each question.')
        facts = context(self.company.source())
        digest = fingerprint(facts, query)
        if row is None:
            origin, answer = self.decide(topic, query, facts, digest)
            plan = {
                'question': event['body'],
                'answer': answer,
                'records': records(origin, facts, answer['reply']),
            }
            self.memory.stage(topic, event['id'], digest, origin, plan)
            row = self.memory.get(topic)
        expect(digest == row['fingerprint'], 'Changed facts. Use a new topic.')
        receipt = self.check(row, chat, publish=not row['receipt'])
        if not row['receipt']:
            self.memory.finish(topic, receipt)
            self.memory.log(topic, 'published' if row['origin'] == topic else 'reused', row['origin'])
        return self.memory.get(topic)

    def verify(self, topic):
        row = self.memory.get(topic)
        expect(row and row['receipt'], f'No completed event: {topic}')
        query = question(row['plan']['question'])
        expect(
            row['fingerprint'] == fingerprint(context(self.company.source()), query),
            'The source changed. Do not reuse this answer.',
        )
        chat = self.company.read(topic)
        expect(chat['messages'], 'Missing original topic.')
        self.check(row, chat)
        return row

    def poll(self):
        self.failures = []
        for event in self.company.poll(self.memory.after()):
            try:
                row = self.handle(event)
            except InvalidEvent as error:
                self.memory.log(event['topic'], 'ignored', str(error))
            except (RuntimeError, ValueError, OSError) as error:
                # A single failure should not stall later questions or spend tokens on a loop.
                self.memory.log(event['topic'], 'failed', type(error).__name__)
                self.failures.append((event['topic'], str(error)))
            else:
                self.memory.advance(event['id'])
                yield row
                continue
            self.memory.advance(event['id'])
