"""Model destinations and credentials are selected together, before any network I/O."""

import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import formal
import intent
from agent import Agent, NoRedirect, completion
from meter import upstream, usage_fields
from model_config import (
    DEFAULT_MODEL,
    configured_base,
    settings,
    strip_fence,
    token_usage,
)

BASE = 'https://model.example.invalid/v1'
LOCAL = 'http://127.0.0.1:8000/v1'


class Configuration(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {'HOME': home}, clear=True))
        self.path = Path(home) / 'private.json'
        os.environ['H98_DEFENSE_CONFIG'] = str(self.path)

    def save(self, **fields):
        self.path.write_text(json.dumps(fields))
        self.path.chmod(0o600)

    def test_example_with_named_key_and_default_path(self):
        del os.environ['H98_DEFENSE_CONFIG']
        self.path = Path.home() / '.config/h98-defense' / 'model.json'
        self.path.parent.mkdir(parents=True)
        example = Path(__file__).with_name('model.example.json')
        self.save(**json.loads(example.read_text()))
        os.environ['H98_DEFENSE_API_KEY'] = 'fixture-only'
        self.assertEqual(settings().api_key, 'fixture-only')
        self.assertEqual(settings().model, DEFAULT_MODEL)
        self.assertNotIn('fixture-only', repr(settings()))

    def test_environment_pair_does_not_use_disk(self):
        os.environ.update(H98_DEFENSE_MODEL_URL=BASE + '/', H98_DEFENSE_API_KEY='ephemeral')
        self.assertEqual(settings().base_url, BASE)
        self.assertEqual(settings().api_key, 'ephemeral')
        self.assertEqual(settings().model, DEFAULT_MODEL)
        os.environ['H98_DEFENSE_MODEL'] = 'fixture-model'
        self.assertEqual(settings().model, 'fixture-model')
        self.assertFalse(self.path.exists())

    def test_loopback_placeholder_is_scoped_to_the_exact_address(self):
        self.save(base_url=LOCAL + '/', model='workbuddy/glm-5.4')
        self.assertEqual(settings().api_key, 'local')
        self.assertEqual(settings().model, 'workbuddy/glm-5.4')
        self.assertEqual(settings().base_url, LOCAL)
        self.save(base_url=LOCAL, api_key='')
        self.assertEqual(settings().api_key, 'local')
        self.save(base_url=LOCAL, api_key_env='LOCAL_FIXTURE')
        with self.assertRaises(RuntimeError):
            settings()
        os.environ['LOCAL_FIXTURE'] = 'temporary'
        self.assertEqual(settings().api_key, 'temporary')
        for base in (
            BASE,
            'http://localhost:8000',
            'http://127.0.0.2:8000',
            'http://127.0.0.1.other.invalid:8000',
            'http://127.0.0.1',
        ):
            self.save(base_url=base)
            with self.subTest(url=base), self.assertRaises(RuntimeError):
                settings()
        os.environ.update(H98_DEFENSE_MODEL_URL=LOCAL, H98_DEFENSE_MODEL='Qwen/Qwen3-8B')
        self.assertEqual(settings().api_key, 'local')
        self.assertEqual(settings().model, 'Qwen/Qwen3-8B')

    def test_no_links_oversized_files_or_insecure_modes(self):
        self.save(base_url=LOCAL)
        link = self.path.with_name('other')
        link.hardlink_to(self.path)
        with self.assertRaises(RuntimeError):
            settings()
        link.unlink()
        link.symlink_to(self.path)
        for invalid in (link, self.path.parent):
            with self.assertRaises(RuntimeError):
                settings(invalid)
        self.path.chmod(0o644)
        with patch('formal.Proxy') as proxy, patch('agent.build_opener') as opener:
            with self.assertRaises(RuntimeError):
                formal.metered('shift', 'defender', [])
            with self.assertRaises(RuntimeError):
                intent.complete([])
            proxy.assert_not_called()
            opener.assert_not_called()
        self.path.chmod(0o600)
        self.path.write_text(json.dumps({'base_url': LOCAL}) + ' ' * 65536)
        with self.assertRaises(RuntimeError):
            settings()

    def test_ambiguous_base_urls_and_invalid_model_names(self):
        for base in (
            'http://127.0.0.1:0',
            'http://127.0.0.1:65536',
            'https://a..b',
            'https://a-.invalid/v1',
            'https://example.invalid:/v1',
            'https://example.invalid//v1',
            'http://127.0.0.1:8080@other.invalid',
            'file:///example',
            'https://x.invalid/../v1',
        ):
            self.save(base_url=base, api_key='fixture')
            with self.subTest(url=base), self.assertRaises(RuntimeError):
                settings()
        for name in ('', 'x y', 'model?key', 'x\ny', 'a' * 129, None, []):
            self.save(base_url=LOCAL, model=name)
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                settings()

    def test_pin_and_credential_must_agree(self):
        self.save(base_url=BASE, api_key='file-fixture')
        self.assertEqual(settings().api_key, 'file-fixture')
        os.environ['H98_DEFENSE_MODEL_URL'] = 'http://fixture.invalid/v1'
        with self.assertRaises(RuntimeError):
            settings()
        self.assertEqual(upstream(configured_base()).hostname, 'fixture.invalid')
        with self.assertRaises(ValueError):
            upstream('http://other.invalid/v1')

    def test_invalid_configs_do_not_echo_values(self):
        for fields in (
            {},
            {'api_key': 'not a key'},
            {'api_key': 'x\ny'},
            {'api_key_env': 'a b'},
            {'api_key_env': 'UNSET'},
            {'api_key': 'fixture', 'api_key_env': 'AMBIGUOUS'},
            {'model': '', 'api_key': 'fixture'},
            {'misspelled': 'fixture'},
        ):
            self.save(base_url=BASE, **fields)
            with self.subTest(fields=tuple(fields)), self.assertRaises(RuntimeError) as error:
                settings()
            self.assertNotIn('fixture', str(error.exception))
        self.path.write_text('{"base_url":"first", "base_url":"second"}')
        with self.assertRaises(RuntimeError):
            settings()

    @patch('agent.build_opener')
    def test_direct_completion(self, opener):
        self.save(base_url=BASE, model='demo', api_key_env='LOCAL_FIXTURE')
        os.environ.update(LOCAL_FIXTURE='fake', HTTPS_PROXY='http://proxy.invalid')
        opener.return_value.open.return_value = io.BytesIO(b'{"choices":[]}')
        result = intent.complete([])
        self.assertEqual(intent.usage(result, 1)['model'], 'demo')
        proxy, redirect = opener.call_args.args
        self.assertEqual(proxy.proxies, {})
        self.assertIsInstance(redirect, NoRedirect)
        self.assertIsNone(redirect.redirect_request(None, None, 302, '', {}, BASE))
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, BASE + '/chat/completions')
        self.assertEqual(request.get_header('Authorization'), 'Bearer fake')
        self.assertEqual(json.loads(request.data)['model'], 'demo')

    @patch('formal.Proxy')
    @patch('agent.build_opener')
    def test_metered_completion(self, opener, proxy):
        os.environ.update(
            H98_DEFENSE_MODEL_URL=BASE, H98_DEFENSE_API_KEY='temporary', H98_DEFENSE_MODEL='selected-model'
        )
        meter = proxy.return_value.__enter__.return_value
        meter.url = 'http://127.0.0.1:8081/temporary-path'
        meter.calls = [{'result': 'ok'}]
        opener.return_value.open.return_value = io.BytesIO(b'{}')
        self.assertEqual(formal.metered('fixture', 'defender', [])['model'], 'selected-model')
        self.assertEqual(proxy.call_args.args, (BASE,))
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, meter.url + '/chat/completions')
        self.assertEqual(request.get_header('Authorization'), 'Bearer temporary')

    @patch('agent.build_opener')
    def test_meter_override_cannot_redirect_a_credential(self, opener):
        self.save(base_url=BASE, api_key_env='FIXTURE')
        os.environ['FIXTURE'] = 'temporary'
        for url in (BASE, 'http://localhost:8443/a', 'http://127.0.0.1:8443', 'http://127.0.0.1/a'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                completion(settings(), [], meter_url=url)
        opener.assert_not_called()

    def test_usage_drops_malformed_fields_before_storage(self):
        usage = {
            'prompt_tokens': 8,
            'completion_tokens': 2,
            'total_tokens': 3,
            'prompt_tokens_details': ['unexpected'],
            'completion_tokens_details': {'reasoning_tokens': 9},
        }
        bill = intent.usage({'usage': usage}, 0.2)
        self.assertEqual((bill['input'], bill['output']), (8, 2))
        self.assertIsNone(bill['total'])
        self.assertIsNone(bill['cached'])
        self.assertIsNone(bill['reasoning'])
        self.assertNotIn('unexpected', str(bill))


class CompletionParsing(unittest.TestCase):
    @staticmethod
    def response(text, **fields):
        message = {'content': text, **fields}
        return {'choices': [{'finish_reason': 'stop', 'message': message}]}

    def test_only_complete_json_or_bare_fences(self):
        for opener in ('```json', '```JSON', '```', '```Json '):
            answer = '  ' + opener + '\n{"a":1}\n```  '
            self.assertEqual(strip_fence(answer), '{"a":1}')
            self.assertEqual(intent.proposal(self.response(answer)), {'a': 1})
        for invalid in (
            '```json\n{}',
            '```json\n{}```\ntext',
            'extra\n{}',
            '```python\n{}```',
            '```\n{"a": 1, "a": 2}\n```',
            None,
            [],
        ):
            with self.subTest(text=invalid), self.assertRaises(ValueError):
                intent.proposal(self.response(invalid))
        for malformed in (
            {'choices': [None]},
            {'choices': [{'finish_reason': 'stop', 'message': []}]},
            self.response('{}', tool_calls=[{}]),
            self.response('{}', function_call={'name': 'x'}),
        ):
            with self.assertRaises(ValueError):
                intent.proposal(malformed)

    @patch('agent.build_opener')
    def test_agent_and_intent_use_the_same_profile_and_response_rules(self, opener):
        model = 'workbuddy/glm-5.4'
        self.enterContext(
            patch.dict(os.environ, {'H98_DEFENSE_MODEL_URL': LOCAL, 'H98_DEFENSE_MODEL': model}, clear=True)
        )
        content = '{"reply":"请按门店编号和相应营业日核对退款明细。","evidence":"KB-045"}'
        result = self.response('```JSON\n' + content + '\n```')
        result.update(
            model='upstream-alias', usage={'input_tokens': 4, 'output_tokens': 1, 'total_tokens': 5}
        )
        client = opener.return_value.open
        client.side_effect = lambda *a, **kw: io.BytesIO(json.dumps(result).encode())
        agent = Agent()
        answer = agent.generate({}, '核对明细')
        self.assertEqual((answer['model'], answer['total']), (model, 5))
        self.assertEqual(intent.complete([])['model'], model)
        for call in client.call_args_list:
            request = call.args[0]
            self.assertEqual(request.full_url, LOCAL + '/chat/completions')
            self.assertEqual(request.get_header('Authorization'), 'Bearer local')
            self.assertEqual(json.loads(request.data)['model'], model)
        for invalid in (
            self.response('```json\n' + content),
            self.response(content + '```'),
            self.response(content.replace('{', '{"evidence":"KB-045",')),
            self.response(content, tool_calls=[{}]),
            self.response(content, function_call={'name': 'x'}),
        ):
            result.update(invalid)
            with self.assertRaises(ValueError):
                agent.generate({}, '核对明细')
            self.assertEqual(agent.usage['total'], 5)

    def test_token_variants_match_the_meter_without_fabricating_totals(self):
        fields = {'input': 6, 'output': 4, 'total': 10, 'cached': 3, 'reasoning': 2}
        for left, right in [('input', 'output'), ('prompt', 'completion')]:
            data = {
                left + '_tokens': 6,
                right + '_tokens': 4,
                'total_tokens': 10,
                left + '_tokens_details': {'cached_tokens': 3},
                right + '_tokens_details': {'reasoning_tokens': 2},
            }
            self.assertEqual(token_usage({'usage': data}), fields)
            self.assertEqual({k: usage_fields(data)[k] for k in fields}, fields)
            del data['total_tokens']
            self.assertIsNone(token_usage({'usage': data})['total'])
        for data in (
            None,
            [],
            'unknown',
            {},
            {
                'prompt_tokens': True,
                'total_tokens': -1,
                'completion_tokens': 2**63,
                'prompt_tokens_details': 1,
            },
        ):
            row = intent.usage({'model': 'bad\nmodel', 'usage': data}, 0.12345678)
            self.assertIsNone(row['model'])
            self.assertEqual(row['calls'], 1)
            self.assertTrue(all(row[k] is None for k in fields))
