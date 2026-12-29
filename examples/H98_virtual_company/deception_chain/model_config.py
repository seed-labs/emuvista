"""Resolve one explicitly selected OpenAI-compatible endpoint and its credential."""

import json
import os
import re
import stat
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from paths import model_file

DEFAULT_MODEL = 'Qwen4-35B-A3B'
MODEL_NAME = re.compile(r'[A-Za-z0-9._:/-]{1,128}')


@dataclass(frozen=True)
class Settings:
    base_url: str
    model: str
    api_key: str = field(repr=False)


def endpoint(base):
    """Reject URL credentials, ambiguous paths, control characters and query strings."""
    if not isinstance(base, str) or not re.fullmatch(r'[!-~]+', base):
        raise ValueError('Expected an API base URL.')
    parts = urlsplit(base)
    if (
        not parts.hostname
        or parts.scheme not in ('http', 'https')
        or not re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]{1,5})?', parts.netloc)
        or any(
            not label or label.startswith('-') or label.endswith('-') for label in parts.hostname.split('.')
        )
        or not re.fullmatch(r'[/A-Za-z0-9_-]*', parts.path)
        or parts.port == 0
        or (parts.scheme == 'http' and parts.hostname == '127.0.0.1' and parts.port is None)
        or '?' in base
        or '#' in base
        or '//' in parts.path
    ):
        raise ValueError('Expected a fixed HTTP(S) API base without credentials or query.')
    return parts


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate field.')
    return obj


def _read_config(path):
    path = model_file(path)
    try:
        # Verify the opened descriptor, so a path replacement cannot swap in a different file.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid()
                or info.st_size > 65536
            ):
                raise ValueError('Invalid configuration file.')
            cfg = json.loads(stream.read(65537), object_pairs_hook=unique_fields)
        if not isinstance(cfg, dict) or cfg.keys() - {'base_url', 'model', 'api_key_env', 'api_key'}:
            raise ValueError('Unexpected configuration fields.')
        return cfg
    except (OSError, ValueError, RecursionError):
        raise RuntimeError('Use a user-owned, non-symlink JSON model file with mode 0600.') from None


def configured_base(path=None):
    """The meter may check a pinned destination without loading a credential into requests."""
    if path is None and 'H98_DEFENSE_MODEL_URL' in os.environ:
        base = os.environ['H98_DEFENSE_MODEL_URL']
    else:
        base = _read_config(path).get('base_url')
    endpoint(base)
    return base.rstrip('/')


def settings(path=None):
    # Never send a file's credential to a different URL supplied by the environment.
    if path is None and 'H98_DEFENSE_MODEL_URL' in os.environ:
        cfg = {'base_url': os.environ['H98_DEFENSE_MODEL_URL']}
    else:
        cfg = _read_config(path)
    base = cfg.get('base_url')
    try:
        parts = endpoint(base)
    except ValueError:
        raise RuntimeError('Invalid model base URL.') from None
    model = os.environ.get('H98_DEFENSE_MODEL', cfg.get('model', DEFAULT_MODEL))
    if not isinstance(model, str) or not MODEL_NAME.fullmatch(model):
        raise RuntimeError('Invalid model name.')
    if 'api_key' in cfg and 'api_key_env' in cfg:
        raise RuntimeError('Specify only one credential source.')
    name = cfg.get('api_key_env', 'H98_DEFENSE_API_KEY')
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
        raise RuntimeError('Invalid credential variable name.')
    key = cfg['api_key'] if 'api_key' in cfg else os.environ.get(name)
    if (
        parts.hostname == '127.0.0.1'
        and 'api_key_env' not in cfg
        and (key == '' or (key is None and 'api_key' not in cfg))
    ):
        key = 'local'
    if not isinstance(key, str) or not re.fullmatch(r'[!-~]{1,8192}', key):
        raise RuntimeError('Missing or invalid model credential.')
    return Settings(base.rstrip('/'), model, key)


def strip_fence(text):
    """Unwrap one complete bare or JSON fence. Leave other content for strict JSON parsing."""
    text = text.strip()
    if text.startswith('```') and text.endswith('```') and len(text) >= 6:
        text = text[3:-3].strip()
        if text[:4].lower() == 'json':
            text = text[4:].strip()
    return text


def token_usage(result):
    """Normalize optional Chat Completions and Responses counts without guessing a total."""

    def count(value):
        return value if type(value) is int and 0 <= value < 2**63 else None

    def detail(value, name, maximum):
        n = count(value.get(name)) if isinstance(value, dict) else None
        return n if n is None or maximum is None or n <= maximum else None

    data = result.get('usage') if isinstance(result, dict) else None
    data = data if isinstance(data, dict) else {}
    inputs = count(data.get('input_tokens', data.get('prompt_tokens')))
    outputs = count(data.get('output_tokens', data.get('completion_tokens')))
    total = count(data.get('total_tokens'))
    if total is not None and total < (inputs or 0) + (outputs or 0):
        total = None
    prompt = data.get('input_tokens_details', data.get('prompt_tokens_details'))
    completion = data.get('output_tokens_details', data.get('completion_tokens_details'))
    return {
        'input': inputs,
        'output': outputs,
        'total': total,
        'cached': detail(prompt, 'cached_tokens', inputs),
        'reasoning': detail(completion, 'reasoning_tokens', outputs),
    }
