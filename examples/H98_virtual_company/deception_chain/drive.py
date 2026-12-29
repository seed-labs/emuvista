"""Add or verify an immutable plain-text attachment in the H98 service supervisor's drive."""

import re
from pathlib import Path

from applications import SERVICES, run_native
from scenario import TOPIC

DRIVE = SERVICES['drive']
HANDLER = Path(__file__).with_suffix('.php')
UNSAFE = re.compile(
    r'[\x00-\x09\x0b-\x1f\x7f@<>]|://|//|[a-z0-9-]\.[a-z]{2,}\b|\b\d{1,3}(?:\.\d{1,3}){3}\b',
    re.ASCII | re.IGNORECASE,
)


def validate_body(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 8000 or UNSAFE.search(text):
        raise ValueError('Expected up to 8000 characters of plain text without links.')


class Drive:
    def document(self, key, body=None):
        if not isinstance(key, str) or not re.fullmatch(TOPIC, key):
            raise ValueError('Unexpected Nextcloud record key.')
        request = {'op': 'get', 'key': key}
        if body is not None:
            validate_body(body)
            request.update(op='put', body=body)
        row = run_native('drive', HANDLER.read_text(), request)
        if row is None and body is None:
            return None
        if (
            not isinstance(row, dict)
            or row.get('key') != key
            or type(row.get('id')) is not int
            or row['id'] <= 0
            or row.get('path') != f'/index.php/f/{row["id"]}'
            or (body is not None and row.get('body') != body)
        ):
            raise RuntimeError('Nextcloud readback mismatch.')
        validate_body(row.get('body'))
        return row
