"""Convert trusted business actions to selection inputs without retaining comments or request text."""

import json
import os
import stat
import unicodedata

from defense import expect
from evolution_policy import WARNING

SOURCES = ('oa', 'ticket', 'page', 'chat', 'drive', 'other')


def load_actions(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as file:
        info = os.fstat(file.fileno())
        expect(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and not info.st_mode & 0o077
            and info.st_nlink == 1,
            'Expected a private, trusted action file.',
        )
        data = file.read(4 * 1024 * 1024 + 1)
    expect(len(data) <= 4 * 1024 * 1024, 'Oversize action file.')
    return json.loads(data)


def association(diffs):
    refs = {}
    for diff in diffs:
        for app in ('ticket', 'page', 'drive', 'chat'):
            ref = diff['refs'][app]
            ids = ref['ids'] if app == 'chat' else [ref['id']]
            for number in ids:
                expect((app, number) not in refs, 'Ambiguous business reference.')
                refs[app, number] = diff['key']
    return refs


def trace_for(state, diffs, evidence=None):
    eligible = [d['key'] for d in diffs]
    if evidence is None:
        return {
            'run': state['run'],
            'eligible': eligible,
            'steps': [{'key': r['key']} for r in state['steps']],
        }
    expect(
        isinstance(evidence, dict)
        and set(evidence) == {'run', 'count', 'actions'}
        and evidence['run'] == state['run']
        and isinstance(evidence['actions'], list)
        and type(evidence['count']) is int
        and evidence['count'] == len(evidence['actions'])
        and 0 <= evidence['count'] <= 10000,
        'Incomplete or mismatched action receipt.',
    )
    refs = association(diffs)
    events = {row['id']: row['key'] for row in state['steps']}
    seen = set()
    steps = []
    for n, row in enumerate(evidence['actions'], 1):
        expect(
            isinstance(row, dict)
            and {'sequence', 'source', 'ref'} <= set(row)
            and not set(row) - {'sequence', 'source', 'ref', 'comment', 'suspected'}
            and type(row['sequence']) is int
            and row['sequence'] == n,
            'Missing or duplicate step.',
        )
        source, ref = row['source'], row['ref']
        expect(source in SOURCES, 'Unexpected source.')
        if source == 'other':
            expect(ref is None, 'Other must have no reference.')
            key = None
        elif source == 'oa':
            expect(isinstance(ref, str) and ref in events and ref not in seen, 'Ineligible HTTP event.')
            seen.add(ref)
            key = events[ref]
        else:
            expect(type(ref) is int and (source, ref) in refs, 'No matching object in this session.')
            key = refs[source, ref]
        comment = row.get('comment', '')
        flag = row.get('suspected', False)
        expect(
            isinstance(comment, str) and len(comment) <= 4096 and type(flag) is bool,
            'Expected a bounded annotation.',
        )
        warning = flag or bool(WARNING.search(unicodedata.normalize('NFKC', comment)))
        expect(key or not warning, 'Suspicion must refer to one visible item.')
        steps.append({'key': key, 'suspected': warning})
    return {'run': state['run'], 'eligible': eligible, 'steps': steps}
