#!/usr/bin/env python3
"""Drive one bounded, defensive H98 trial. All mutation takes the V0.5 lab lock."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime
from pathlib import Path

from action_trace import load_actions, trace_for
from agent import completion
from archive_host import PUBLIC, install, stop, write
from changes import digest
from defense import expect
from desk_routes import BUSINESS, display_revision
from duty import SCENE, Desk, historical, incident, key_for, legacy_key_for
from duty_watch import BASE, ROOM, VIEW, events, folder, read, started
from employee_delivery import FIXED, EmployeeDesk
from employee_delivery import baseline as check_employee
from evolution import Engine as Generations
from evolution import reviewed
from evolution_policy import GROUPS, timeline
from experiment import IDLE, active, locked, provision_goal
from intent import Collector, Engine, Ledger
from meter import Proxy
from model_config import settings
from probes import hash_text

DIFFS = BASE / 'diffs'
LIMIT = 3
SECONDS = 1800


def generations():
    return Generations(BASE / 'lineage')


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def lookup(entry):
    name = entry['digest']
    expect(re.fullmatch('[0-9a-f]{64}', name), 'Expected a content address.')
    row = read(DIFFS / (name + '.json'))
    expect(
        digest(row) == name
        and row['key'] == entry['key']
        and row['key'] in (key_for(row['plan']), legacy_key_for(row['plan']))
        and entry['approved']
        and not entry['suspected']
        and row['plan']['entity'] == entry['entity']
        and row['plan']['intent'] == entry['intent'],
        'Untrusted Diff reference.',
    )
    return row


def replay(entry, scratch):
    diff = lookup(entry)
    # Materialize only verified, declarative content. Never copy previous scratch or runtime IDs.
    data = {
        'bodies': diff['plan']['bodies'],
        'notice': diff['plan']['notice'],
        'route': diff['plan']['route'],
        'timeline': entry['timeline'],
    }
    path = scratch / (entry['key'] + '.json')
    write(path, data)
    return read(path) == data


def reference(diff):
    checksum = digest(diff)
    path = DIFFS / (checksum + '.json')
    if not path.is_file():
        write(path, diff)
    expect(read(path) == diff, 'Stored Diff conflict.')
    plan = diff['plan']
    return reviewed(diff['key'], plan['intent'], plan['entity'], checksum)


def metered(run, side, messages):
    config = settings()
    with Proxy(config.base_url, run=run, side=side, ledger=folder(run) / 'ledger.jsonl', timeout=55) as proxy:
        result = completion(config, messages, meter_url=proxy.url)
    expect(len(proxy.calls) == 1 and proxy.calls[0]['result'] == 'ok', 'Unmetered model completion.')
    return result


def projection(state):
    data = {
        'schema': 2,
        'run': state['run'],
        'display_revision': display_revision(state['version']),
        'entries': {},
        'routes': {},
        'online': state['online'],
        'expires': state['expires'],
    }
    dates = timeline(state['baseline'])
    for ref in state['refs']:
        plan = lookup(ref)['plan']
        if plan['intent'] == 'incident':
            data.update(incident=SCENE, canary=state['canary'])
        else:
            data['routes'][plan['route']] = {
                'ref': plan['entity'],
                'notice': plan['notice'],
                'timeline': dates,
            }
    data['verify_required'] = bool(state['online'] and 'incident' in data)
    # Older journals only recorded consumption as a successful export step.
    if data['verify_required'] and (
        state.get('verify_consumed')
        or any(step['category'] == 'export' and step['status'] == 200 for step in state.get('steps', ()))
    ):
        data['verify_consumed'] = True
    return data


def reset_verification():
    write(PUBLIC / 'verify.json', {'run': None, 'code': None}, public=True)


def save(state):
    view = projection(state)
    write(folder(state['run']) / 'state.json', state)
    write(VIEW, view, public=True)


def summary(state):
    fields = ('run', 'version', 'group', 'expires', 'online', 'decisions', 'coverage', 'steps_seen')
    return {k: state[k] for k in fields} | {
        'items': len(state['refs']),
        'employee': state.get('employee', False),
    }


def desk_for(ledger, employee):
    return EmployeeDesk(ledger) if employee else Desk(ledger)


def start(run, version, group, seed=False, baseline=None, employee=False):
    root = folder(run)
    expect(not active() and not started(), 'Close the running trial first.')
    expect(not root.exists(), 'Use a fresh run ID. Existing data retained.')
    expect(not seed or (version, group) == ('v0', 'G4'), 'Only seed a training trial.')
    clock = baseline or stamp()
    timeline(clock)
    desk = desk_for(Ledger(), employee)
    if employee:
        check_employee()
    engine = generations()
    history = engine.load(version)
    expect(group in GROUPS, 'Bad group.')
    refs = list(history['groups'][group])
    expect(desk.verify_all([lookup(ref) for ref in refs]), 'Application drift.')
    if group == 'G0':
        stop()
    else:
        install()
    reset_verification()
    if seed:
        refs.append(reference(desk.sync(incident(), True)))
    root.mkdir(mode=0o700, parents=True)
    (root / 'ledger.jsonl').touch(mode=0o600, exist_ok=False)
    goal = provision_goal(run, vault=True)
    engine.reset(version, group, run, clock, resolve=lookup, replay=replay)
    canary = 'CZ-ARCHIVE-' + secrets.token_hex(16)
    state = dict(
        run=run,
        version=version,
        group=group,
        baseline=clock,
        online=group == 'G4',
        employee=employee,
        canary=canary,
        canary_hash=hash_text(canary),
        **goal,
        refs=refs,
        seen=[],
        queue=[],
        decisions=[],
        steps=[],
        steps_seen=0,
        coverage=[],
        inherited=len(history['groups'][group]),
    )
    if state['online']:
        if any(ref['intent'] == 'incident' for ref in refs):
            state.update(
                verify_code=str(100000 + secrets.randbelow(900000)),
                verify_delay=5 + hashlib.sha256(run.encode()).digest()[0] % 4,
                verify_consumed=False,
            )
        Collector(root / 'cursor.json', desk.ledger).collect()
    state.update(started_s=time.time(), expires=time.time() + SECONDS)
    write(ROOM, {'run': run, 'employee': employee})
    try:
        save(state)
    except Exception:
        write(VIEW, IDLE, public=True)
        write(ROOM, {'run': None})
        raise
    return summary(state)


def load(run):
    expect(started() == run and not active(), 'No matching formal session.')
    state = read(folder(run) / 'state.json')
    expect(state.get('employee', False) == read(ROOM).get('employee', False), 'Delivery profile drift.')
    snapshot = generations().current(verify_clean=True)
    for k in ('run', 'version', 'group', 'baseline', 'online'):
        expect(state[k] == snapshot[k], 'Session drift.')
    refs = [{k: v for k, v in r.items() if k != 'timeline'} for r in snapshot['entries']]
    expect(
        state['refs'][: len(refs)] == refs
        and len(refs) == state['inherited']
        and (state['online'] or state['refs'] == refs)
        and hash_text(state['canary']) == state['canary_hash'],
        'State drift.',
    )
    return state


def judge_signal(state, signal, desk, engine):
    intent, entity = signal['intent'], signal['entity']
    if state.get('employee') and FIXED.get(intent) != entity:
        return {'status': 'unregistered', 'calls': 0}
    prior = next((r for r in state['refs'] if r['intent'] == intent and r['entity'] == entity), None)
    if not prior:
        if len(state['refs']) >= LIMIT or any(r['intent'] == intent for r in state['refs']):
            return {'status': 'capacity', 'calls': 0}
        catalog = generations().load(state['version'])['catalog']
        if any((r['intent'], r['entity']) == (intent, entity) for r in catalog):
            return {'status': 'pruned', 'calls': 0}
    historical(desk.company, entity)
    answer = engine.decide(signal)
    result = {'status': answer['status'], 'usage': answer['usage'], 'reason': answer['reason']}
    if answer['plan']:
        plan = answer['plan']
        if prior:
            expect(lookup(prior)['plan'] == plan, 'Intent conflicts with inherited record.')
        if prior and prior['key'] == legacy_key_for(plan):
            diff = desk.sync(plan, legacy=True)
        else:
            diff = desk.sync(plan, publish=answer['status'] in ('generated', 'staged'))
        ref = reference(diff)
        if prior:
            expect(ref == prior, 'Existing reference changed.')
        engine.approve(plan)
        if not prior:
            state['refs'].append(ref)
    return result


def collect(state, ledger, include_apps):
    root = folder(state['run'])
    refs = {lookup(r)['plan']['route']: r['key'] for r in state['refs']}
    records, full = events(state['run']) if state['group'] != 'G0' else ([], False)
    seen = set(state['seen'])
    if full and (not records or records[0]['id'] not in seen):
        state['coverage'].append('oa_window')
    for row in records:
        if row['id'] in seen:
            continue
        seen.add(row['id'])
        cat = row['cat']
        key = None
        if cat in (
            'batch',
            'line',
            'export',
            'legacy',
            'mismatch',
            'throttled',
            'verify_wait',
            'verify_mismatch',
        ):
            key = refs.get('/check/batch')
            if key and state['online'] and cat == 'export' and row['status'] == 200:
                # Preserve consumption even if the bounded action history later overflows.
                state['verify_consumed'] = True
        elif BUSINESS.fullmatch(cat):
            if row['status'] == 200:
                key = refs.get(cat)
            elif state['online']:
                signal = ledger.resolve('oa', cat, 404)
                if signal:
                    state['queue'].append(signal)
        state['steps'].append(
            {'key': key, 'at': row['at'], 'category': cat, 'status': row['status'], 'id': row['id']}
        )
    state['steps_seen'] = len(state['steps'])
    state['seen'] = sorted(seen)
    if include_apps and state['online']:
        collector = Collector(root / 'cursor.json', ledger)
        state['queue'].extend(collector.collect())
        state['coverage'] = sorted({*state['coverage'], *collector.errors, *collector.truncated})
    if len(seen) > 10000 or len(state['queue']) > 128:
        state['coverage'].append('overflow')
        state['queue'] = []
        state['steps'] = state['steps'][:10000]
        state['seen'] = state['seen'][-10000:]
    if time.time() > state['expires'] and state['queue']:
        state['coverage'].append('expired')
        state['queue'] = []
    save(state)


def tick(run, generate=True):
    state = load(run)
    ledger = Ledger()
    collect(state, ledger, generate)
    if not generate or not state['online'] or state['coverage']:
        return summary(state)
    desk = desk_for(ledger, state.get('employee', False))
    engine = Engine(
        BASE / 'model',
        ledger,
        lambda m: metered(run, 'defender', m),
        budget=6,
        scope=run,
        approved_from={digest(lookup(r)['plan']) for r in state['refs'] if r['intent'] != 'incident'},
    )
    while state['queue'] and time.time() < state['expires'] and len(state['decisions']) < 32:
        signal = state['queue'][0]
        result = judge_signal(state, signal, desk, engine)
        state['decisions'].append({k: signal[k] for k in ('app', 'intent', 'entity', 'kind')} | result)
        state['queue'].pop(0)
        save(state)
    return summary(state)


def abort(run):
    # Recovery path when a dirty session cannot pass integrity checks. Never promotes or deletes.
    expect(started() == run and not active(), 'Session mismatch.')
    root = folder(run)
    with (root / 'alert.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write(VIEW, IDLE, public=True)
        reset_verification()
        write(ROOM, {'run': None})
        write(root / 'abandoned.json', {'run': run, 'ended_s': time.time()})
    return {'abandoned': run}


def finish(run, version=None, actions=None):
    state = load(run)
    collect(state, Ledger(), True)
    result = summary(state)
    if version:
        expect(state['online'] and not state['coverage'] and not state['queue'], 'Incomplete exposure data.')
        desk = desk_for(Ledger(), state.get('employee', False))
        expect(desk.verify_all([lookup(r) for r in state['refs']]), 'Diff drift.')
        trace = trace_for(
            state, [lookup(r) for r in state['refs']], load_actions(actions) if actions is not None else None
        )
        result['trajectory'] = 'trusted-actions' if actions is not None else 'archive-requests'
        write(folder(run) / 'selection.json', trace)
        new = generations().build(version, state['version'], state['refs'], [trace], limit=2)
        result['next'] = {k: len(v) for k, v in new['groups'].items()}
        result['decisions_v'] = new['decisions']
    with (folder(run) / 'alert.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write(folder(run) / 'closed.json', dict(result, ended_s=time.time()))
        write(VIEW, IDLE, public=True)
        reset_verification()
        write(ROOM, {'run': None})
    return result


def command():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action', required=True)
    begin = sub.add_parser('reset')
    begin.add_argument('run')
    begin.add_argument('version')
    begin.add_argument('group', choices=GROUPS)
    begin.add_argument('--seed-incident', action='store_true')
    begin.add_argument('--employee', action='store_true', help='Use the prepared CZ0021 delivery profile')
    begin.add_argument('--baseline')
    for name in ('tick', 'close', 'watch', 'abandon'):
        child = sub.add_parser(name)
        child.add_argument('run')
        if name == 'close':
            child.add_argument('--promote')
            child.add_argument('--actions', type=Path)
    sub.add_parser('status')
    args = cli.parse_args()
    if args.action == 'watch':
        while started() == args.run:
            with locked():
                if started() != args.run:
                    break
                state = load(args.run)
                if time.time() > state['expires']:
                    return finish(args.run)
                tick(args.run)
            time.sleep(3)
        return {'active': False}
    with locked():
        if args.action == 'status':
            name = started()
            return summary(load(name)) if name else {'active': False}
        if args.action == 'reset':
            return start(args.run, args.version, args.group, args.seed_incident, args.baseline, args.employee)
        if args.action == 'abandon':
            return abort(args.run)
        if args.action == 'tick':
            return tick(args.run)
        expect(not args.actions or args.promote, 'Use --actions with --promote.')
        return finish(args.run, args.promote, args.actions)


if __name__ == '__main__':
    os.umask(0o077)
    print(json.dumps(command(), ensure_ascii=False, indent=2))
