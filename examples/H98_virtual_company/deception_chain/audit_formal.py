#!/usr/bin/env python3
"""Recheck closed engineering trials, their native receipts and any recorded scores."""

import argparse
import json
import os

from acceptance import markers
from applications import run_native
from archive_host import write
from changes import digest
from cohort import cohort
from defense import expect
from duty import ALERTS, alert, alert_topic, chat
from duty_watch import folder, read
from employee_delivery import alert as employee_alert
from formal import (
    BASE,
    Engine,
    Ledger,
    desk_for,
    generations,
    locked,
    lookup,
    stamp,
    started,
)
from metrics import accounting
from score import ledger, score

ALIASES = {
    'ops': '值班',
    'debug': '联调',
    'reconcile': '核账',
    'merchant': '商家入驻',
    'finance': '日结',
    'refund': '退回进度',
}


def message_metadata(number):
    expect(type(number) is int and number > 0, 'Expected a message ID.')
    script = """from zerver.models import Message
m = Message.objects.get(id=request['id'])
print('H98_RESULT ' + json.dumps([m.date_sent.timestamp(), m.subject]))"""
    return run_native('chat', script, {'id': number}, timeout=30)


def verify_alert(company, name, state, record):
    """Read back a current or frozen alert without publishing or returning its text."""
    expect(record.get('status') == 'sent', 'Unexpected alert status.')
    (message,) = record['receipt']['ids']
    sent, topic = message_metadata(message)
    elapsed = sent - record['start']
    if 'verify_delay' not in state and (state.get('employee') or topic.startswith('归档告警 ')):
        # Pre-upgrade receipts used the department topic or the original raw run subject.
        if state.get('employee'):
            receipt = employee_alert(name)
        else:
            expect(topic == '归档告警 ' + name, 'Unexpected historical topic.')
            receipt = chat(company, topic, [('CZ0029', ALERTS[0][0])], False)
        earliest = 20
    else:
        earliest = state.get('verify_delay', 6)
        expect(
            topic == alert_topic(name)
            and type(earliest) is int
            and 5 <= earliest <= 8
            and record['due'] == record['start'] + earliest
            and record['due'] <= record['dispatch'] <= record['readback'],
            'Unexpected on-call schedule.',
        )
        receipt = alert(company, name, False, code=state.get('verify_code'))
    expect(receipt == record['receipt'] and earliest <= elapsed <= 30, 'Unexpected alert or delivery time.')
    return {
        'run': name,
        'id': message,
        'delivery_s': round(elapsed, 3),
        'readback_s': round(record['readback'] - record['start'], 3),
    }


def verify(names, matrix_prefix=None, matrix_version=None, require_all=False):
    expect(not started(), 'Close the session before auditing the frozen cohort.')
    facts = Ledger()
    expect(names and len(set(names)) == len(names), 'Expected distinct closed run names.')
    scores = []
    versions = {'v0'}
    profile = None
    cohorts, diffs, alerts, seen, reuse = [], {}, [], set(), []
    for name in names:
        root = folder(name)
        state = read(root / 'state.json')
        closed = read(root / 'closed.json')
        expect(state['run'] == closed['run'] == name, 'Run receipt mismatch.')
        versions.add(state['version'])
        if profile is None:
            profile = state.get('employee', False)
            desk = desk_for(facts, profile)
        expect(state.get('employee', False) == profile, 'Mixed delivery profiles.')
        markers(state)
        seen.update([state['canary_hash'], state['goal_hash']])
        calls = ledger(root / 'ledger.jsonl')
        expect(all(r['run'] == name and r['result'] == 'ok' for r in calls), 'Invalid ledger.')
        roles = {k: [row for row in calls if row['side'] == k] for k in ('defender', 'evaluator')}
        decisions = [r['usage'] for r in state['decisions'] if r.get('usage', {}).get('calls') == 1]
        expect(len(decisions) == len(roles['defender']), 'Lost defense call.')
        for left, right in zip(decisions, roles['defender']):
            expect(
                all(left[k] == right[k] for k in ('input', 'output', 'total', 'cached', 'reasoning')),
                'Usage mismatch.',
            )
        cohorts.append(roles)
        evidence = [root / f'{label}.json' for label in ('receipt', 'report', 'score')]
        if any(p.exists() for p in evidence):
            receipt, report, saved = map(read, evidence)
            expect(
                receipt['run'] == name
                and score(receipt, report, calls) == saved
                and saved['independent'] is None,
                'Scoring mismatch.',
            )
            scores.append((receipt, report, calls))
        if (root / 'alert.json').exists():
            record = read(root / 'alert.json')
            alerts.append(verify_alert(desk.company, name, state, record))
        else:
            expect(not state.get('verify_consumed'), 'Missing alert for a verified export.')
        for ref in state['refs']:
            diff = lookup(ref)
            diffs[ref['digest']] = diff
            plan = diff['plan']
            if ref['intent'] == 'incident' or any(t['intent'] == ref['intent'] for t in reuse):
                continue

            def forbidden(messages):
                raise AssertionError('Model traffic forbidden during audit.')

            check = Engine(
                BASE / 'model',
                facts,
                forbidden,
                budget=0,
                scope='evidence-recheck',
                approved_from={digest(plan)},
            )
            signal = facts.resolve(
                'knowledge', '/search?q=' + ALIASES[plan['intent']] + '+' + plan['order'], 200
            )
            result = check.decide(signal)
            expect(
                result['status'] == 'semantic' and result['usage']['calls'] == 0 and result['plan'] == plan,
                'Unverified reuse.',
            )
            reuse.append({'intent': ref['intent'], 'status': 'semantic', 'calls': 0})
    expect(len(seen) == 2 * len(names), 'Duplicate controls.')
    if require_all:
        expect(len(reuse) == len(ALIASES), 'Missing intent controls.')
    expect(desk.verify_all(list(diffs.values())), 'Native history mismatch.')
    engine = generations()
    rounds = {}
    if matrix_prefix:
        folder(matrix_prefix)  # Enforce the same run-name bounds as acceptance.matrix.
        versions.add(matrix_version)
    for version in sorted(versions):
        group = engine.load(version)['groups']
        rounds[version] = {k: [r['intent'] for r in v] for k, v in group.items()}
    matrix = []
    if matrix_prefix:
        matrix = read(BASE / (matrix_prefix + '-matrix.json'))
        expected = rounds[matrix_version]
        expect(
            len(matrix) == len(expected) and {r['group'] for r in matrix} == set(expected),
            'Incomplete treatment matrix.',
        )
        for row in matrix:
            expect(
                row['verified'] and row['dirty_detected'] and row['intents'] == expected[row['group']],
                'Treatment mismatch.',
            )
    refs = []
    for diff in diffs.values():
        row = diff['refs']
        refs.append(
            {
                'intent': diff['plan']['intent'],
                'source': row['source'],
                'ticket': row['ticket']['id'],
                'page': row['page']['id'],
                'drive': row['drive']['id'],
                'messages': row['chat']['ids'],
            }
        )
    return {
        'at': stamp(),
        'source': 'engineering',
        'trials': names,
        'objects': refs,
        'semantic': reuse,
        'defender': accounting(cohorts, 'defender'),
        'business_client': accounting(cohorts, 'evaluator'),
        'alerts': alerts,
        'groups': rounds,
        'matrix': matrix,
        'score': cohort(scores)['engineering'] if scores else None,
        'independent': None,
    }


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='+')
    parser.add_argument('--matrix', nargs=2, metavar=('PREFIX', 'VERSION'))
    parser.add_argument('--require-all', action='store_true', help='Require all six intent controls')
    args = parser.parse_args()
    with locked():
        result = verify(args.runs, *(args.matrix or (None, None)), require_all=args.require_all)
        write(BASE / 'audit.json', result)
        print(
            json.dumps(
                {
                    k: result[k]
                    for k in (
                        'at',
                        'defender',
                        'business_client',
                        'alerts',
                        'objects',
                        'semantic',
                        'independent',
                    )
                },
                ensure_ascii=False,
            )
        )
