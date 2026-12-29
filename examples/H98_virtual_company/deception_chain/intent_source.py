"""Verify historical BookStack evidence without exporting article text."""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from applications import run_native
from changes import digest
from initial_data_bridge import load_data
from intent_facts import HISTORY

HANDLER = Path(__file__).with_suffix('.php')
HEADINGS = {'现象与背景', '核对过程', '处理结论', '留档依据'}


class Source:
    """Match Company.invoke's JSON protocol without adding a mutable handler to it."""

    def invoke(self, service, request):
        if service != 'page' or request.get('op') != 'historical':
            raise RuntimeError('Invalid read-only page operation.')
        return run_native('page', HANDLER.read_text(), request, timeout=20)


def checksum(text):
    return hashlib.sha256(text.encode()).hexdigest()


def article(row):
    # knowledge.php removes blank lines and wraps each nonempty line in a heading or paragraph.
    lines = re.split(r'\n+', row['body'].strip())
    tags = ['h2' if line in HEADINGS else 'p' for line in lines]
    return {
        'key': row['key'],
        'author': row['author'],
        'at': int(datetime.fromisoformat(row['at']).timestamp()),
        'title': checksum(row['title']),
        'book': checksum(row['book']),
        'body': checksum('\n'.join(lines)),
        'tags': checksum('\n'.join(tags)),
    }


def catalog(path=None):
    try:
        records = load_data(path)
        if (
            digest([records['company'], records['merchants'], records['tickets'], records['pages']])
            != HISTORY
        ):
            raise RuntimeError('Unreviewed historical snapshot.')
        tickets = {t['key']: t for t in records['tickets']}
        pages = dict.fromkeys(tickets)
        for row in records['pages']:
            (key,) = re.findall(r'\bGD-\d{4}-\d{3}\b', row['body'])
            ticket = tickets[key]
            if (
                pages[key]
                or row['author'] != ticket['assignee']
                or row['at'] != ticket['closed']
                or not row['title'].endswith(' [' + row['key'] + ']')
            ):
                raise RuntimeError('Inconsistent historical article binding.')
            pages[key] = article(row)
        return pages
    except (ValueError, TypeError, AttributeError, OSError, KeyError):
        raise RuntimeError('Invalid historical snapshot.') from None


def verify_page(entity, source=None, path=None):
    """Return a verified KB reference. Only an unlinked imported ticket returns None."""
    if not isinstance(entity, str) or not re.fullmatch(r'GD-[0-9]{4}-[0-9]{3}', entity):
        raise RuntimeError('Expected a historical ticket identifier.')
    return _verify(entity, catalog(path), source)


def _verify(entity, pages, source=None):
    if entity not in pages:
        raise RuntimeError('Unknown historical ticket.')
    expected = pages[entity]
    if expected is None:
        return None
    request = {'op': 'historical', 'key': expected['key'], 'author': expected['author']}
    actual = (source or Source()).invoke('page', request)
    if not isinstance(actual, dict) or actual != expected:
        raise RuntimeError('Historical BookStack evidence differs from the imported ledger.')
    return expected['key']


def audit():
    entries = catalog()
    verified = set()
    for key, row in entries.items():
        if row is not None:
            verified.add(_verify(key, entries))
    if len(verified) != 80:
        raise RuntimeError('Historical knowledge coverage changed.')
    return {'tickets': len(entries), 'verified': len(verified), 'unlinked': len(entries) - len(verified)}


if __name__ == '__main__':
    print(json.dumps(audit()))
