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
from agent import NoRedirect, completion
from meter import upstream
from model_config import DEFAULT_MODEL, configured_base, settings

BASE = 'https://model.example.invalid/v1'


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
        self.path = Path.home() / '.config/h98-defense/model.json'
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
