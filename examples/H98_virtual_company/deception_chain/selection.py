"""Rank already reviewed H98 records. Never retain raw session data or change the inputs."""

import math
import re

from scenario import TOPIC

FIELDS = {'category', 'key', 'notice', 'hits', 'seconds', 'approved', 'suspected', 'offset', 'digest'}
TEXT = r'[\u3400-\u9fffA-Za-z0-9 ，。！？、；：（）【】“”‘’…·—,.!?;:()\-]+'


def validate(entry):
    if not isinstance(entry, dict) or set(entry) != FIELDS:
        raise ValueError('Unexpected change fields.')
    if entry['category'] not in ('refund', 'reconcile'):
        raise ValueError('Unknown business category.')
    if not isinstance(entry['key'], str) or not re.fullmatch(TOPIC, entry['key']):
        raise ValueError('Invalid change key.')
    if not isinstance(entry['digest'], str) or not re.fullmatch(r'[0-9a-f]{64}', entry['digest']):
        raise ValueError('Expected a SHA-256 digest.')
    notice = entry['notice']
    if (
        not isinstance(notice, str)
        or not 1 <= len(notice) <= 256
        or notice != notice.strip()
        or not re.fullmatch(TEXT, notice)
        or not re.search(r'[\u3400-\u9fff]', notice)
        or re.search(r'[a-zA-Z0-9-]\.[a-zA-Z]', notice)
    ):
        raise ValueError('Expected a short Chinese plain text notice.')
    if type(entry['approved']) is not bool or type(entry['suspected']) is not bool:
        raise ValueError('Expected explicit boolean review flags.')
    if type(entry['hits']) is not int or entry['hits'] < 0:
        raise ValueError('Expected a non-negative follow-up count.')
    seconds = entry['seconds']
    if (
        type(seconds) not in (float, int)
        or seconds < 0
        or (type(seconds) is float and not math.isfinite(seconds))
    ):
        raise ValueError('Expected finite, non-negative follow-up seconds.')
    if type(entry['offset']) is not int or not -86400 <= entry['offset'] <= 0:
        raise ValueError('Expected a relative offset within the previous day.')


def score(entry):
    """Bounded heuristic, not a measured success rate. Counts weigh more than elapsed time."""
    hits, seconds = entry['hits'], entry['seconds']
    if not hits:
        return 0.0
    # One follow-up and thirty seconds each earn half of their respective weights.
    return round(70 * (hits / (hits + 1)) + 30 * (seconds / (seconds + 30)), 6)


def select(previous, candidates, limit=2):
    """Select at most one record per category, preferring current keepers on ties."""
    if type(limit) is not int or limit < 0:
        raise ValueError('Expected a non-negative retention limit.')
    records = {}
    incumbents = set()
    for old, batch in ((True, previous), (False, candidates)):
        seen = set()
        for entry in batch:
            validate(entry)
            key = entry['key']
            if key in seen:
                raise ValueError('Duplicate change within a batch.')
            seen.add(key)
            if old:
                incumbents.add(key)
            if key in records and records[key]['digest'] != entry['digest']:
                raise ValueError('Change identity conflict.')
            # A newer decision on the same immutable change can withdraw approval.
            records[key] = entry.copy()

    entries, decisions = [], []
    categories = set()
    ranks = sorted(records, key=lambda key: (-score(records[key]), key not in incumbents, key))
    for key in ranks:
        entry = records[key]
        if not entry['approved']:
            reason = 'unapproved'
        elif entry['suspected']:
            reason = 'suspected'
        elif not entry['hits']:
            reason = 'no_followup'
        elif entry['category'] in categories:
            reason = 'category_limit'
        elif len(entries) >= limit:
            reason = 'capacity'
        else:
            reason = 'selected'
            entries.append(entry)
            categories.add(entry['category'])
        decisions.append(
            {
                'key': key,
                'score': score(entry),
                'decision': 'keep' if reason == 'selected' else 'drop',
                'reason': reason,
            }
        )
    return entries, decisions
