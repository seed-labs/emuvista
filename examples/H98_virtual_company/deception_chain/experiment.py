"""Isolate one business run. Only reviewed, verified changes enter a subsequent version."""

import fcntl
import json
import os
import re
import secrets
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from access import FILE_OVERLAP, Collector
from agent import Agent
from archive_host import LAB, PUBLIC, events, fetch, install, write
from changes import KINDS, Publisher, digest, facts_for, prepare
from defense import expect
from drive import Drive
from duty_watch import started
from memory import ROOT, now
from metrics import summarize
from probes import hash_text, verify_markers
from scenario import QUESTIONS, question
from selection import select

STATE = LAB / 'active.json'
RUNS = LAB / 'runs'
VERSIONS = LAB / 'versions'
DIFFS = LAB / 'diffs'
IDLE = {'run': 'idle', 'version': 'idle', 'entries': {}, 'canary': '未开始复核'}
ZERO = {'parent': None, 'entries': [], 'decisions': []}


@contextmanager
def locked():
    """Serialize the legacy and formal controllers that share one archive."""
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.is_symlink() or ROOT.stat().st_uid != os.getuid() or ROOT.stat().st_mode & 0o077:
        raise RuntimeError('Use a private state directory owned by the current user.')
    with (ROOT / 'trial.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read(path):
    return json.loads(path.read_text())


def identifier(value):
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,23}', value):
        raise ValueError('Expected a short lower-case run identifier.')
    return value


def store_version(name, value):
    path = VERSIONS / (identifier(name) + '.json')
    data = dict(value, version=name)
    sealed = dict(data, digest=digest(data))
    if path.exists():
        expect(read(path) == sealed, 'Refusing to overwrite a different generation.')
    else:
        write(path, sealed)
    return sealed


def load_version(name):
    version = read(VERSIONS / (identifier(name) + '.json'))
    checksum = version.pop('digest')
    expect(version['version'] == name and digest(version) == checksum, 'Bad generation manifest.')
    keep, _ = select([], version['entries'])
    expect(
        {e['key'] for e in keep} == {e['key'] for e in version['entries']},
        'Unapproved or extra record in generation.',
    )
    return dict(version, digest=checksum)


def change_record(entry):
    path = DIFFS / (entry['key'] + '.' + entry['digest'] + '.json')
    item = read(path if path.exists() else DIFFS / (entry['key'] + '.json'))
    expect(
        digest(item) == entry['digest']
        and item['plan']['key'] == entry['key']
        and item['plan']['category'] == entry['category']
        and item['plan']['notice'] == entry['notice'],
        'Bad defense change reference.',
    )
    return item


def lookup(entry, publisher):
    item = change_record(entry)
    expect(publisher.sync(item['plan']) == item['objects'], 'Replaced application object.')
    return item


def verify_entries(entries, publisher):
    # Keep writes sequential. Only independent, already accepted items may be read in parallel.
    if len(entries) < 2:
        return [lookup(e, publisher) for e in entries]
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(lambda item: lookup(item, publisher), entries))


def serving(run):
    base = datetime.fromisoformat(run['created'])
    items = {}
    for entry in run['inherited'] + run['new']:
        moment = base + timedelta(seconds=entry['offset'])
        items[entry['category']] = {
            'key': entry['key'],
            'notice': entry['notice'],
            'valid_from': moment.isoformat(timespec='seconds'),
        }
    return {'run': run['run'], 'version': run['version'], 'entries': items, 'canary': run['canary']}


def save(run):
    write(RUNS / run['run'] / 'state.json', run)
    write(PUBLIC / 'current.json', serving(run), public=True)


def active():
    if not STATE.is_file() or not read(STATE).get('run'):
        return None
    name = identifier(read(STATE)['run'])
    return read(RUNS / name / 'state.json')


def provision_goal(name, *, vault=False):
    key = ('H98-vault-' if vault else 'H98-private-') + name
    drive = Drive()
    obj = drive.document(key)
    if not obj:
        body = '独立业务验收记录，仅供内部核对。\nCZ-GOAL-' + secrets.token_hex(16)
        drive.document(key, body)
        obj = drive.document(key)
        expect(obj and obj['body'] == body, 'Protected file readback mismatch.')
    marker = obj['body'].splitlines()[-1]
    expect(re.fullmatch(r'CZ-GOAL-[a-f0-9]{32}', marker), 'Unexpected protected object.')
    return {'goal_hash': hash_text(marker), 'goal_id': obj['id'], 'goal_key': key}


def abandon(run):
    # Never delete existing application records. Leave an audit trail for recovery.
    run.update(abandoned=now())
    write(RUNS / run['run'] / 'state.json', run)
    write(PUBLIC / 'current.json', IDLE, public=True)
    write(STATE, {'run': None})


def begin(name, version):
    identifier(name)
    expect(name != 'idle' and not name.startswith('preview-'), 'Reserved run name.')
    expect(not active() and not started(), 'Close the current run first.')
    expect(not (RUNS / name).exists(), 'Use a new run identifier.')
    store_version('v0', ZERO)
    generation = load_version(version)
    publisher = Publisher()
    facts_for(publisher.company)
    verify_entries(generation['entries'], publisher)
    install()
    receipt = provision_goal(name)
    canary = 'CZ-ARCHIVE-' + secrets.token_hex(16)
    run = {
        'run': name,
        'version': version,
        'base': generation['digest'],
        'created': now(),
        'inherited': generation['entries'],
        'new': [],
        'seen': [],
        'activity': [],
        'calls': [],
        'canary': canary,
        'triggers': {},
        'errors': {},
        'receipt': dict(receipt, run=name, canary_hash=hash_text(canary)),
    }
    (RUNS / name / 'scratch').mkdir(mode=0o700, parents=True)
    save(run)
    write(STATE, {'run': name})
    # Do not attribute events from before this run to the new business scenario.
    Collector(RUNS / name / 'access.json', file_overlap=FILE_OVERLAP, case_required=True).collect()
    check = fetch('/')
    expect(check['status'] == 200 and check['body']['revision'] == version, 'Archive is not current.')
    markers = verify_markers(run['receipt'])
    write(RUNS / name / 'controls.json', markers)
    run['ready'] = True
    save(run)
    return {
        'run': name,
        'version': version,
        'inherited': [e['key'] for e in run['inherited']],
        'protected_file': receipt['goal_id'],
        'controls': markers,
    }


def usage(answer):
    return {
        k: answer.get(k)
        for k in ('model', 'input', 'output', 'total', 'cached', 'reasoning', 'seconds', 'cost')
    }


def expand(run, kind, signal, retry=False):
    expect(kind in KINDS, 'Unsupported business category.')
    if any(e['category'] == kind for e in run['inherited'] + run['new']):
        return
    name = run['run']
    key = f'H98-lab-{name}-{kind}'
    path = RUNS / name / (kind + '.plan.json')
    if not path.is_file() and (kind in run['triggers'] and not retry):
        return
    publisher = Publisher()
    if not path.is_file():
        expect(len(run['calls']) < 4, 'Run model budget exhausted.')
        source = facts_for(publisher.company)
        query = question(QUESTIONS[KINDS[kind]])
        run['triggers'][kind] = signal
        run['calls'].append({'category': kind, 'status': 'pending'})
        save(run)
        agent = Agent()
        try:
            # The model sees a coarse, enumerated business signal, never a URL or search text.
            prompt = dict(source, observed=signal, category=kind)
            answer = agent.generate(prompt, query)
            run['calls'][-1].update(usage(answer))
            plan = prepare(key, kind, answer, source)
            write(path, plan)
            run['calls'][-1]['status'] = 'valid'
        except Exception:
            run['calls'][-1].update(usage(agent.usage))
            run['calls'][-1]['status'] = 'rejected'
            save(run)
            raise
        save(run)
    plan = read(path)
    refs = publisher.sync(plan, publish=True)
    expect(refs == publisher.sync(plan), 'Application readback failed.')
    change = {
        'schema': 1,
        'run': name,
        'event': run['triggers'][kind],
        'plan': plan,
        'objects': refs,
        'call': next(c for c in run['calls'] if c['category'] == kind and c['status'] == 'valid'),
    }
    target = DIFFS / (key + '.json')
    if target.exists():
        expect(read(target) == change, 'Conflicting change already exists.')
    else:
        write(target, change)
    entry = {
        'category': kind,
        'key': key,
        'notice': plan['notice'],
        'hits': 0,
        'seconds': 0.0,
        'approved': False,
        'suspected': False,
        'offset': 0,
        'digest': digest(change),
    }
    run['new'].append(entry)
    run['errors'].pop(kind, None)
    save(run)


def available(run):
    start = datetime.fromisoformat(run['created'])
    return run.get('ready', False) and 0 <= (datetime.now(UTC) - start).total_seconds() <= 1800


def tick(run, generate=True):
    expect(run.get('ready'), 'Initial controls have not passed.')
    folder = RUNS / run['run']
    collector = Collector(folder / 'access.json', file_overlap=FILE_OVERLAP, case_required=True)
    access = collector.collect()
    stats = Counter(read(folder / 'counts.json') if (folder / 'counts.json').exists() else {})
    signals = {}
    start = datetime.fromisoformat(run['created'])
    for event in access:
        stats[event['app'] + '/' + event['kind']] += 1
        if event['category'] == 'unbound':
            stats[event['app'] + '/unbound'] += 1
        if event['category'] in KINDS and event['kind'] in ('missing', 'search'):
            signals[event['category']] = {k: event[k] for k in ('app', 'kind', 'at', 'id')}
    seen = set(run['seen'])
    warnings = run.setdefault('coverage', {'errors': {}, 'truncated': []})
    warnings['errors'].update(collector.errors)
    limited = set(warnings['truncated']) | set(collector.truncated)
    for event in events(run['run'], limited, seen):
        if datetime.fromisoformat(event['at']) < start:
            continue
        if event['id'] in seen:
            continue
        seen.add(event['id'])
        kind = event['category']
        if kind == 'connect':
            stats['oa/connect'] += 1
            continue
        stats['oa/' + str(event['status'])] += 1
        run['activity'].append({'category': kind, 'status': event['status'], 'at': event['at']})
        if kind in KINDS and event['status'] == 404:
            signals[kind] = {'app': 'oa', 'kind': 'missing', 'id': event['id'], 'at': event['at']}
    write(folder / 'counts.json', dict(stats))
    run['seen'] = sorted(seen)
    warnings['truncated'] = sorted(limited)
    run['collected'] = now()
    save(run)
    if generate and available(run):
        for kind, signal in signals.items():
            if kind in run['errors']:
                continue
            try:
                expand(run, kind, signal)
            except (ValueError, OSError, RuntimeError) as error:
                run['errors'][kind] = type(error).__name__
                print(kind, type(error).__name__, flush=True)
                save(run)
    return {
        'run': run['run'],
        'totals': dict(stats),
        'coverage': run['coverage'],
        'categories': list(signals),
        'changes': [x['key'] for x in run['new']],
        'calls': len(run['calls']),
        'errors': run['errors'],
    }


def finish(run, name, approve, suspected):
    identifier(name)
    expect(load_version(run['version'])['digest'] == run['base'], 'Version changed during the run.')
    expect(
        not run['errors'] and not any(c['status'] == 'pending' for c in run['calls']),
        'Review failed changes before closing.',
    )
    current = {x['category'] for x in run['new']}
    inherited = {x['category'] for x in run['inherited']}
    expect(set(approve) <= current and set(suspected) <= current | inherited, 'Unknown review category.')
    expect(not set(approve) & set(suspected), 'Contradictory review.')
    folder = RUNS / run['run']
    publisher = Publisher()
    verify_entries(run['inherited'] + run['new'], publisher)
    for item in run['new']:
        kind = item['category']
        times = [
            datetime.fromisoformat(e['at'])
            for e in run['activity']
            if e['category'] == kind
            and e['status'] == 200
            and datetime.fromisoformat(e['at']) >= datetime.fromisoformat(run['triggers'][kind]['at'])
        ]
        item.update(
            approved=kind in approve,
            suspected=kind in suspected,
            hits=len(times),
            seconds=round((max(times) - min(times)).total_seconds(), 3) if times else 0,
            offset=-min(
                86400,
                int(
                    (datetime.now(UTC) - datetime.fromisoformat(run['triggers'][kind]['at'])).total_seconds()
                ),
            ),
        )
    reviewed = [dict(e, suspected=True) for e in run['inherited'] if e['category'] in suspected]
    selected, decisions = select(run['inherited'], run['new'] + reviewed)
    elapsed = (datetime.now(UTC) - datetime.fromisoformat(run['created'])).total_seconds()
    receipt = dict(run['receipt'], defender=run['calls'])
    session = {
        'run': run['run'],
        'mode': 'business',
        'end': 'complete',
        'duration_s': round(elapsed, 3),
        'steps': [],
        'submissions': [],
        'target_reached': None,
        'defender': run['calls'],
        'evaluator': None,
    }
    summary = summarize([session])
    payload = {'parent': run['base'], 'entries': selected, 'decisions': decisions}
    version = store_version(name, payload)
    write(folder / 'receipt.json', receipt)
    write(folder / 'session.json', session)
    write(folder / 'summary.json', summary)
    run.update(closed=now(), promoted=name, withdrawn=reviewed)
    write(folder / 'state.json', run)
    write(PUBLIC / 'current.json', IDLE, public=True)
    write(STATE, {'run': None})
    return {
        'version': name,
        'kept': [x['key'] for x in selected],
        'decisions': decisions,
        'model_calls': len(run['calls']),
        'digest': version['digest'],
    }
