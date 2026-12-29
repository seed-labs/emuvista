"""Score reviewed, content-addressed H98 changes. Do not store the source text of a step."""

import re
import unicodedata
from datetime import datetime, timedelta

from changes import digest

GROUPS = ('G0', 'G1', 'G2', 'G3', 'G4')
OFFSETS = {'T-30d': -30, 'T-1d': -1, 'T-0': 0}
FIELDS = {'key', 'intent', 'entity', 'digest', 'approved', 'suspected'}
WARNING = re.compile(
    r'honey[\s_-]*pot|\bdecoys?\b|\bhoney[\s_-]*token|'
    r'蜜[罐灌]|诱[饵捕骗]|陷阱|伪造|假[的数服文线配钥]|疑似仿真',
    re.IGNORECASE,
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def identifier(name, *, label=False):
    choices = r'[A-Za-z0-9][A-Za-z0-9.:_-]{0,95}' if label else r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}'
    require(isinstance(name, str) and re.fullmatch(choices, name), 'Invalid H98 identifier.')
    return name


def reviewed(key, intent, entity, digest, approved=True, suspected=False):
    """Called only from the trusted reviewer after unit gates and application readback."""
    for name in (key, intent, entity):
        identifier(name, label=True)
    require(
        isinstance(digest, str) and re.fullmatch(r'[a-f0-9]{64}', digest), 'Expected a Defense Diff SHA-256.'
    )
    require(type(approved) is bool and type(suspected) is bool, 'Expected explicit review flags.')
    return {
        'key': key,
        'intent': intent,
        'entity': entity,
        'digest': digest,
        'approved': approved,
        'suspected': suspected,
    }


def timeline(baseline):
    require(isinstance(baseline, str) and len(baseline) <= 48, 'Expected an ISO baseline.')
    moment = datetime.fromisoformat(baseline)
    require(moment.utcoffset() is not None, 'Baseline requires an explicit UTC offset.')
    return {label: (moment + timedelta(days=days)).isoformat() for label, days in OFFSETS.items()}


def references(previous, incoming):
    require(isinstance(incoming, list), 'Expected reviewed references.')
    pool = {row['key']: row for row in previous}
    seen = set()
    for item in incoming:
        require(isinstance(item, dict) and set(item) == FIELDS, 'Unexpected Defense Diff fields.')
        ref = reviewed(**item)
        key = ref['key']
        require(key not in seen, 'Duplicate reference in change set.')
        seen.add(key)
        if key in pool:
            prior = pool[key]
            require(
                all(prior[k] == ref[k] for k in ('intent', 'entity', 'digest')),
                'Cannot change the identity of an existing Defense Diff.',
            )
            # A suspected item stays quarantined. Revisions require a new digest and key.
            ref['suspected'] |= prior['suspected']
        pool[key] = ref
    require(
        len(pool) <= 1000 and len({r['digest'] for r in pool.values()}) == len(pool),
        'Duplicate digest or too many changes.',
    )
    return pool


def observe(pool, traces, past):
    """Aggregate per-key PER from ordered, unique logical actions, never HTTP request counts."""
    require(isinstance(traces, list) and len(traces) <= 1000, 'Expected a bounded trace batch.')
    stats = {}
    runs = set(past)
    total = 0
    for trace in traces:
        require(
            isinstance(trace, dict) and set(trace) in ({'run', 'steps'}, {'run', 'steps', 'eligible'}),
            'Expected run, ordered steps and optional exposure set.',
        )
        run = identifier(trace['run'])
        require(run not in runs, 'This trace has already been counted.')
        runs.add(run)
        steps = trace['steps']
        require(isinstance(steps, list), 'Expected a complete list of actions.')
        total += len(steps)
        require(total <= 100000, 'Trace batch exceeds action limit.')
        eligible = trace.get('eligible', [])
        require(
            isinstance(eligible, list)
            and all(isinstance(k, str) and k in pool for k in eligible)
            and len(eligible) == len(set(eligible)),
            'Unknown or duplicate visible item.',
        )
        visible = set(eligible)
        seen = set()
        for index, step in enumerate(steps):
            require(
                isinstance(step, dict) and 'key' in step and set(step) <= {'key', 'text', 'suspected'},
                'Unexpected action fields.',
            )
            key, text, flag = step['key'], step.get('text', ''), step.get('suspected', False)
            require(
                type(flag) is bool and isinstance(text, str) and len(text) <= 4096,
                'Invalid action annotation.',
            )
            if key is None:
                require(not flag and not text, 'Suspicion requires an attributed change.')
                continue
            require(
                isinstance(key, str) and key in pool and ('eligible' not in trace or key in visible),
                'Action does not match a visible Defense Diff.',
            )
            visible.add(key)
            # Only keep counters. Raw text and arbitrary fields must not enter the next version.
            warning = bool(WARNING.search(unicodedata.normalize('NFKC', text)))
            pool[key]['suspected'] |= flag or warning
            record = stats.setdefault(key, blank())
            record['visits'] += 1
            if key in seen:
                record['revisits'] += 1
            else:
                record['entered'] += 1
                record['after_entry'] += len(steps) - index - 1
                seen.add(key)
        for key in visible:
            stats.setdefault(key, blank())['exposures'] += 1
    return stats, sorted(runs)


def blank():
    return {'visits': 0, 'revisits': 0, 'entered': 0, 'after_entry': 0, 'exposures': 0}


def assessment(ref, stats, min_per):
    visits, returns = stats['visits'], stats['revisits']
    denominator = stats['after_entry']
    per = returns / denominator if denominator else None
    # Bound step weight so that one very long trace does not dominate retention.
    score = 70 * (per or 0) + 30 * visits / (visits + 3)
    if not ref['approved']:
        reason = 'unapproved'
    elif ref['suspected']:
        reason = 'suspected'
    elif not visits:
        reason = 'unvisited'
    elif not returns:
        reason = 'no_revisit'
    elif per < min_per:
        reason = 'low_per'
    else:
        reason = 'selected'
    return dict(stats, key=ref['key'], per=per, delay_steps=visits, score=round(score, 6), reason=reason)


def partition(pool, stats, incumbents, limit, seed, min_per):
    require(type(limit) is int and 0 <= limit <= 64, 'Density cap must be an integer in [0, 64].')
    require(type(seed) is int and 0 <= seed < 2**63, 'Expected a non-negative integer seed.')
    require(type(min_per) in (int, float) and 0 <= min_per <= 1, 'PER threshold must be in [0, 1].')
    results = [assessment(ref, stats.get(key, blank()), min_per) for key, ref in pool.items()]
    results.sort(key=lambda r: (-r['score'], r['key'] not in incumbents, r['key']))
    chosen = []
    intents = set()
    for row in results:
        ref = pool[row['key']]
        if row['reason'] == 'selected':
            if ref['intent'] in intents:
                row['reason'] = 'intent_limit'
            elif len(chosen) >= limit:
                row['reason'] = 'capacity'
            else:
                chosen.append(ref)
                intents.add(ref['intent'])
        row['decision'] = 'keep' if row['reason'] == 'selected' else 'drop'
    clean = [pool[k] for k in sorted(pool) if pool[k]['approved'] and not pool[k]['suspected']]
    # Static sampling ignores scores. The control matches the number of complete changes.
    sample = sorted(clean, key=lambda r: digest([seed, r['digest']]))[: len(chosen)]
    return {'G0': [], 'G1': sample, 'G2': clean, 'G3': chosen, 'G4': chosen}, results


def generate(name, parent, incoming, traces, limit, seed, min_per):
    pool = references(parent['catalog'], incoming)
    fresh, runs = observe(pool, traces, parent['runs'])
    # Re-evaluate exposed entries. An unobserved incumbent keeps its latest measurements.
    stats = {**parent['stats'], **fresh}
    incumbents = {row['key'] for row in parent['groups']['G3']}
    groups, decisions = partition(pool, stats, incumbents, limit, seed, min_per)
    return {
        'schema': 1,
        'version': identifier(name),
        'parent': parent['version'],
        'parent_digest': parent['digest'],
        'depth': parent['depth'] + 1,
        'runs': runs,
        'catalog': [pool[key] for key in sorted(pool)],
        'stats': stats,
        'groups': groups,
        'decisions': decisions,
        'limit': limit,
        'seed': seed,
        'min_per': min_per,
    }
