"""Hide resident and service credentials in tool output and observations."""

import math
import os
import re


class Redactor:
    def __init__(self, configuration, arguments=None):
        self.secrets = {os.environ.get('LLM_API_KEY', '')}
        self._find_secrets(configuration.get('persona', {}))
        self._find_secrets(configuration.get('tool_config', {}))
        self._find_secrets(arguments)
        self.secrets.discard('')

    def _find_secrets(self, value):
        if isinstance(value, dict):
            for key, item in value.items():
                if re.search(r'password|secret|token|api.?key', key, re.I) and isinstance(item, str):
                    self.secrets.add(item)
                else:
                    self._find_secrets(item)
        elif isinstance(value, list):
            for item in value:
                self._find_secrets(item)

    def clean(self, value, depth=0, *, show_verification_codes=False):
        if depth > 40:
            return '[truncated]'
        if isinstance(value, dict):
            private = r'password|secret|token|api.?key|otp|^authorization$|authorization.?code'
            # Reply and forward arguments can contain mail text without a subject.
            if not show_verification_codes and ('subject' in value or 'body' in value):
                text = ' '.join(str(value.get(k, '')) for k in ('subject', 'preview', 'body'))
                if re.search(r'(?i)verification|one.time|security code|passcode|\botp\b|验证码|动态码', text):
                    private += r'|^(subject|preview|body)$'
            return {str(key): '[redacted]' if re.search(private, str(key), re.I)
                    else self.clean(item, depth + 1, show_verification_codes=show_verification_codes)
                    for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.clean(item, depth + 1, show_verification_codes=show_verification_codes) for item in value]
        if isinstance(value, str):
            for secret in sorted(self.secrets, key=len, reverse=True):
                value = value.replace(secret, '[redacted]')
            value = re.sub(r'(?i)\b(Bearer|Basic)\s+\S+', r'\1 [redacted]', value)
            if show_verification_codes:
                return value
            return re.sub(r'(?i)(\b(?:verification|security|login|one[- ]time)\s+code\s*(?:is\s*)?[:：]?\s*)([a-z0-9]{4,12})\b',
                          r'\1[redacted]', value)
        if isinstance(value, float) and not math.isfinite(value):
            return '[non-finite]'
        if value is None or isinstance(value, (int, float, bool)):
            return value
        return self.clean(str(value), depth + 1, show_verification_codes=show_verification_codes)
