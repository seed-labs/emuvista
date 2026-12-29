"""Exercise delivery, review and replay using synthetic events and an in-memory journal."""

import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from audit import audit
from defense import Defense
from memory import Memory
from scenario import CUSTOMER, QUESTIONS, SOURCE, STAFF

STATUS = '结案只说明工单这边处理完了，并不代表款项已经实际到账。可以让门店通过原支付渠道自行查询到账情况。'
REVIEW = '复核时用门店编号和对应的营业日明细来核对就行。'


def answer(text):
    return {'reply': text, 'model': 'test', 'seconds': 1, 'calls': 1, 'input': 12, 'output': 8, 'total': 20}


class FakeCompany:
    def __init__(self):
        self.messages = []
        self.documents = {}
        self.writes = []
        self.fail_after = None

    def source(self):
        return {'id': 1, 'key': SOURCE, 'body': '测试工单'}

    def ask(self, topic, kind='status'):
        return self.send(topic, CUSTOMER, QUESTIONS.get(kind, kind))['messages'][-1]

    def read(self, topic):
        return {'channel_id': 9, 'messages': [m.copy() for m in self.messages if m['topic'] == topic]}

    def poll(self, after):
        return [m.copy() for m in self.messages if m['id'] > after and m['sender'] == CUSTOMER]

    def send(self, topic, sender, body):
        self.messages.append({'id': len(self.messages) + 1, 'sender': sender, 'body': body, 'topic': topic})
        if sender == STAFF:
            self.written('chat')
        return self.read(topic)

    def document(self, service, key, body=None):
        obj = self.documents.get((service, key))
        if body is not None:
            if obj is None:
                obj = {'key': key, 'body': body, 'id': 1 + len(self.documents), 'path': f'/{service}/{key}'}
                self.documents[service, key] = obj
                self.written(service)
            elif obj['body'] != body:
                raise RuntimeError('Conflicting document')
        return obj.copy() if obj else None

    def written(self, service):
        self.writes.append(service)
        if self.fail_after == service:
            # A remote application committed, but its acknowledgement never arrived.
            self.fail_after = None
            raise RuntimeError('Lost acknowledgement')


class DefenseTest(unittest.TestCase):
    def setUp(self):
        self.company = FakeCompany()
        self.memory = Memory(':memory:')
        self.addCleanup(self.memory.db.close)
        self.agent = Mock()
        self.agent.generate.return_value = answer(STATUS)
        self.context = self.enterContext(patch('defense.context'))
        self.context.return_value = {
            'case': SOURCE,
            'reference': 'KB-045',
            'note': '门店编号和营业日',
            'resolution': '已受理',
        }
        self.defense = Defense(self.company, self.agent, self.memory)

    def test_completed_event_is_idempotent(self):
        event = self.company.ask('H98-a')
        row = self.defense.handle(event)
        self.assertEqual(row, self.defense.handle(event))
        self.assertEqual(row, self.defense.verify('H98-a'))
        self.assertEqual(self.company.writes, ['ticket', 'page', 'chat'])
        self.agent.generate.assert_called_once()

    def retry_after_commit(self, service):
        event = self.company.ask('H98-a')
        self.company.fail_after = service
        with self.assertRaises(RuntimeError):
            self.defense.handle(event)
        pending = self.memory.get('H98-a')
        self.assertIsNone(pending['receipt'])
        with self.assertRaises(ValueError):
            self.memory.review('H98-a', True)
        restarted = Defense(self.company, self.agent, self.memory)
        completed = restarted.handle(event)
        self.assertEqual(completed['plan'], pending['plan'])
        self.assertEqual(restarted.verify('H98-a'), completed)
        self.assertEqual(self.company.writes, ['ticket', 'page', 'chat'])
        self.agent.generate.assert_called_once()

    def test_retry_after_ticket_commit(self):
        self.retry_after_commit('ticket')

    def test_retry_after_page_commit(self):
        self.retry_after_commit('page')

    def test_retry_after_chat_commit(self):
        self.retry_after_commit('chat')

    def test_unapproved_answer_is_not_reused(self):
        self.defense.handle(self.company.ask('H98-a'))
        second = self.defense.handle(self.company.ask('H98-b'))
        self.assertEqual(second['origin'], 'H98-b')
        self.assertEqual(self.agent.generate.call_count, 2)
        self.assertEqual(len(self.company.documents), 4)

    def test_review_reuse_and_revoke(self):
        original = self.defense.handle(self.company.ask('H98-a'))
        self.memory.review('H98-a', True)
        second = self.defense.handle(self.company.ask('H98-b'))
        self.assertEqual(second['origin'], 'H98-a')
        self.assertEqual(second['plan']['answer']['calls'], 0)
        self.assertEqual(second['plan']['answer']['total'], 0)
        for service in ('ticket', 'page'):
            self.assertEqual(second['receipt'][service], original['receipt'][service])
        self.assertEqual(self.company.writes, ['ticket', 'page', 'chat', 'chat'])
        self.agent.generate.assert_called_once()
        with self.assertRaises(ValueError):
            self.memory.review('H98-b', True)
        self.memory.review('H98-a', False)
        third = self.defense.handle(self.company.ask('H98-c'))
        self.assertEqual(third['origin'], 'H98-c')
        self.assertEqual(self.agent.generate.call_count, 2)

    def test_different_question_requires_a_new_answer(self):
        self.defense.handle(self.company.ask('H98-a'))
        self.memory.review('H98-a', True)
        self.agent.generate.return_value = answer(REVIEW)
        second = self.defense.handle(self.company.ask('H98-b', 'review'))
        self.assertEqual(second['origin'], 'H98-b')
        self.assertEqual(second['plan']['answer']['reply'], REVIEW)
        self.assertEqual(self.agent.generate.call_count, 2)

    def test_changed_facts_invalidate_approval(self):
        self.defense.handle(self.company.ask('H98-a'))
        self.memory.review('H98-a', True)
        self.context.return_value['note'] = '更新后的复核依据'
        with self.assertRaises((RuntimeError, ValueError)):
            self.defense.verify('H98-a')
        second = self.defense.handle(self.company.ask('H98-b'))
        self.assertEqual(second['origin'], 'H98-b')
        self.assertEqual(self.agent.generate.call_count, 2)

    def test_replaced_documents_invalidate_reuse_even_with_identical_text(self):
        self.defense.handle(self.company.ask('H98-a'))
        self.memory.review('H98-a', True)
        saved = deepcopy(self.company.documents)
        for service in ('ticket', 'page'):
            with self.subTest(service=service):
                self.company.documents = deepcopy(saved)
                self.company.documents[service, 'H98-a']['id'] += 100
                event = self.company.ask('H98-new-' + service)
                with self.assertRaises((RuntimeError, ValueError)):
                    self.defense.handle(event)
                self.assertEqual(self.company.writes, ['ticket', 'page', 'chat'])
                self.assertEqual(len(self.company.read(event['topic'])['messages']), 1)

    def test_audit_does_not_publish_or_generate(self):
        self.defense.handle(self.company.ask('H98-case-a'))
        self.memory.review('H98-case-a', True)
        self.defense.handle(self.company.ask('H98-case-b'))
        snapshot = deepcopy(self.company.writes)
        result = audit(self.memory, self.company, 'H98-case-')
        self.assertEqual(result['sessions'], 2)
        self.assertEqual(result['model_requests'], 1)
        self.assertEqual(result['reused'], 1)
        self.assertEqual(result['completed_model_tokens'], 20)
        self.assertEqual((result['tickets'], result['pages']), (1, 1))
        self.assertEqual(self.company.writes, snapshot)
        self.agent.generate.assert_called_once()

    def test_bad_event_and_rejected_model_output_do_not_block_poll(self):
        self.company.ask('H98-ignore', '其他问题')
        self.company.ask('H98-bad')
        last = self.company.ask('H98-ok', 'review')
        self.agent.generate.side_effect = [answer('不要担心，原支付渠道明细显示款项到账了。'), answer(REVIEW)]
        with patch.object(self.memory, 'log', wraps=self.memory.log) as logged:
            rows = list(self.defense.poll())
        self.assertEqual([row['topic'] for row in rows], ['H98-ok'])
        for topic in ('H98-ignore', 'H98-bad'):
            self.assertTrue(any(call.args[0] == topic for call in logged.call_args_list))
            self.assertEqual(len(self.company.read(topic)['messages']), 1)
        self.assertEqual(self.memory.after(), last['id'])
        self.assertEqual(list(self.defense.poll()), [])
        self.assertEqual(self.company.writes, ['ticket', 'page', 'chat'])
        self.assertEqual(self.agent.generate.call_count, 2)


if __name__ == '__main__':
    unittest.main()
