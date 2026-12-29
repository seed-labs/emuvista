"""Exercise the H98 transport boundaries without any live service or credentials."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from agent import Agent
from applications import Company

TOPIC = 'H98-test-transport'
FACTS = {'case': 'GD-2610-155', 'reference': 'KB-045'}
QUESTION = '复核这笔退款时，应该用什么信息核对明细？'
ANSWER = '请按门店编号和相应营业日核对退款明细。'


class ApplicationTest(unittest.TestCase):
    def setUp(self):
        self.company = Company()
        self.run = self.enterContext(patch('applications.subprocess.run'))

    def request(self):
        args, options = self.run.call_args
        self.assertEqual(args[0][:3], ['docker', 'exec', '-i'])
        self.assertFalse(options.get('shell'))
        self.assertGreater(options['timeout'], 0)
        return args[0], json.loads(options['input'])

    def test_stdin_is_separate_from_handler(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, 'Django\nH98_RESULT {"id": 8}\n')
        for text in ('纯文本样例甲', '纯文本样例乙'):
            result = self.company.send(TOPIC, 'CZ0001', text)
            cmd, request = self.request()
            self.assertEqual(result, {'id': 8})
            self.assertIn('company-chat-web', cmd)
            self.assertEqual(request, {'op': 'send', 'topic': TOPIC, 'sender': 'CZ0001', 'body': text})
            self.assertNotIn(text, ' '.join(cmd))
        self.assertEqual(self.run.call_args_list[0].args, self.run.call_args_list[1].args)

    def test_document_routes_and_null(self):
        for service, target in [('ticket', 'company-helpdesk-web'), ('page', 'company-knowledge-web')]:
            with self.subTest(service=service):
                self.run.return_value = subprocess.CompletedProcess([], 0, 'H98_RESULT null\n')
                self.assertIsNone(self.company.document(service, TOPIC))
                self.assertEqual(self.request()[1], {'op': 'get', 'key': TOPIC})
                body = '复核记录\n第二行 "样例"'
                self.run.return_value = subprocess.CompletedProcess([], 0, 'H98_RESULT {"id": 9}\n')
                self.assertEqual(self.company.document(service, TOPIC, body), {'id': 9})
                cmd, request = self.request()
                self.assertIn(target, cmd)
                self.assertNotIn('第二行', ' '.join(cmd))
                self.assertEqual(request, {'op': 'put', 'key': TOPIC, 'body': body})

    def test_poll(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, 'H98_RESULT {"messages":[{"id":7}]}')
        self.assertEqual(self.company.poll(5), [{'id': 7}])
        self.assertEqual(self.request()[1], {'op': 'poll', 'after': 5})

    def test_bad_handler_response(self):
        marker = 'H98_RESULT {}\n'
        for code, output in [(0, ''), (0, 'log ' + marker), (0, marker * 2), (1, marker)]:
            with self.subTest(code=code, output=output):
                self.run.return_value = subprocess.CompletedProcess([], code, output, '')
                with self.assertRaises(RuntimeError):
                    self.company.source()

    def test_timeout(self):
        self.run.side_effect = subprocess.TimeoutExpired('docker', 45)
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            self.company.read(TOPIC)


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'MODEL_TEST_VALUE': 'placeholder'}, clear=True))
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'model.json'
        self.path.write_text(
            json.dumps(
                {
                    'base_url': 'https://example.invalid/v1/',
                    'model': 'test',
                    'api_key_env': 'MODEL_TEST_VALUE',
                }
            )
        )
        self.path.chmod(0o600)
        self.agent = Agent(self.path)
        self.open = self.enterContext(patch('agent.build_opener')).return_value.open

    def respond(self, content, finish='stop'):
        result = {
            'choices': [{'finish_reason': finish, 'message': {'content': content}}],
            'usage': {'prompt_tokens': 12, 'completion_tokens': 6, 'total_tokens': 18},
        }
        self.open.side_effect = lambda *args, **kwargs: io.BytesIO(json.dumps(result).encode())

    def test_config_permissions(self):
        for mode in (0o400, 0o640, 0o700, 0o644, 0o660):
            self.path.chmod(mode)
            with self.subTest(mode=mode), self.assertRaises(RuntimeError):
                self.agent.generate(FACTS, QUESTION)
        self.path.chmod(0o600)
        with patch('model_config.os.getuid', return_value=-1), self.assertRaises(RuntimeError):
            self.agent.generate(FACTS, QUESTION)
        link = self.path.with_name('link')
        link.symlink_to(self.path)
        with self.assertRaises(RuntimeError):
            Agent(link).generate(FACTS, QUESTION)
        self.open.assert_not_called()

    def test_reply_and_usage(self):
        self.respond(json.dumps({'reply': ANSWER, 'evidence': 'KB-045'}))
        result = self.agent.generate(FACTS, QUESTION)
        self.assertEqual(result['reply'], ANSWER)
        self.assertEqual([result[k] for k in ('calls', 'input', 'output', 'total')], [1, 12, 6, 18])
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, 'https://example.invalid/v1/chat/completions')
        data = json.loads(request.data)
        self.assertEqual(json.loads(data['messages'][-1]['content']), {'facts': FACTS, 'question': QUESTION})
        self.assertNotIn(b'placeholder', request.data)
        self.assertEqual(request.get_header('Authorization'), 'Bearer placeholder')
        self.assertEqual(self.open.call_args.kwargs['timeout'], 60)
        self.assertEqual(data['model'], 'test')

    def test_unpublishable_reply(self):
        valid = json.dumps({'reply': ANSWER, 'evidence': 'KB-045'})
        for content, finish in [
            ('no JSON', 'stop'),
            (valid, 'length'),
            (valid.replace('045', '099'), 'stop'),
        ]:
            with self.subTest(content=content, finish=finish):
                self.respond(content, finish)
                with self.assertRaises(ValueError):
                    self.agent.generate(FACTS, QUESTION)

    def test_model_unavailable(self):
        for error in (TimeoutError(), HTTPError('https://example.invalid', 503, 'offline', {}, None)):
            with self.subTest(error=error):
                self.open.side_effect = error
                with self.assertRaises(RuntimeError):
                    self.agent.generate(FACTS, QUESTION)


if __name__ == '__main__':
    unittest.main()
