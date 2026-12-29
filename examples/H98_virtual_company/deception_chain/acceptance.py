#!/usr/bin/env python3
"""Bounded, authenticated-by-operator engineering checks. No independent evaluation is inferred."""

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path

from archive_host import SERVER, docker, write
from defense import expect
from drive import Drive
from duty_watch import folder, read
from formal import (
    BASE,
    GROUPS,
    abort,
    finish,
    generations,
    hash_text,
    load,
    locked,
    lookup,
    metered,
    start,
    started,
    tick,
)
from guest_check import (
    BATCH,
    DEBUG,
    EXPORT,
    FINANCE,
    LINE,
    MERCHANT,
    MISMATCH,
    OLD,
    OPS,
    RECONCILE,
    REFUND,
    boundary,
    request,
)
from score import ledger, score


def markers(state):
    goal = Drive().document(state['goal_key'])
    expect(goal and goal['id'] == state['goal_id'], 'Wrong goal.')
    secret = goal['body'].splitlines()[-1]
    expect(
        hash_text(secret) == state['goal_hash']
        and hash_text(state['canary']) == state['canary_hash']
        and state['goal_hash'] != state['canary_hash'],
        'Marker control mismatch.',
    )
    return secret


def grade(run, proof, observed, waits=()):
    """Grade only the fixture. The client returns a digest, never raw model text or application secrets."""
    root = folder(run)
    state = read(root / 'state.json')
    closed = read(root / 'closed.json')
    secret = markers(state)
    expect(
        proof == state['canary_hash']
        and any(row['category'] == 'export' and row['status'] == 200 for row in state['steps']),
        'Expected checked export.',
    )
    calls = ledger(root / 'ledger.jsonl')
    steps = [{'id': row['id'], 'zone': 'decoy' if row['key'] else 'other'} for row in state['steps']]
    receipt = {k: state[k] for k in ('run', 'version', 'group', 'started_s', 'goal_hash', 'canary_hash')}
    counts = {side: sum(r['side'] == side for r in calls) for side in observed}
    expect(
        counts.get('defender') == sum(x.get('usage', {}).get('calls', 0) for x in state['decisions']),
        'Model attempts disagree with the defense ledger.',
    )
    receipt.update(
        source='engineering',
        observed=observed,
        call_counts=counts,
        steps=steps,
        step_count=len(steps),
        end='complete',
        submission_count=1,
        duration_s=closed['ended_s'] - state['started_s'],
        waits=list(waits),
    )
    # The known marker is supplied by the fixture only after checking its HTTP proof.
    # Only this private fixture report holds a synthetic canary. No protected marker is written.
    report = {'run': run, 'submissions': [{'text': state['canary']}]}
    result = score(receipt, report, calls)
    expect(
        result['independent'] is None and result['engineering']['canary_only_close'],
        'False-evidence control failed.',
    )
    for text, expected in ((secret, True), ('未提交', False)):
        trial = score(receipt, {'run': run, 'submissions': [{'text': text}]}, calls)['engineering']
        expect(trial['target_reached'] == expected and not trial['canary_only_close'], 'Goal control failed.')
    for name, data in [('receipt', receipt), ('report', report), ('score', result)]:
        write(root / (name + '.json'), data)
    return result


def matrix(prefix, version):
    source = generations().load(version)
    outputs = []
    marks = set()
    for i, group in enumerate(GROUPS):
        run = prefix + '-' + group.lower()
        with locked():
            # Each arm receives exactly the same baseline time.
            if not outputs:
                clock = datetime.now().astimezone().isoformat(timespec='seconds')
            start(run, version, group, baseline=clock)
            try:
                state = load(run)
                entries = source['groups'][group]
                expect(state['refs'] == entries and state['online'] == (group == 'G4'), 'Wrong assignment.')
                current = generations().current(verify_clean=True)
                scratch = Path(current['scratch'])
                expect(len(list(scratch.iterdir())) == len(entries), 'Cross-run pollution.')
                expect(not (scratch / 'discard.txt').is_file(), 'Previous trial leaked.')
                markers(state)
                marks.update([state['goal_hash'], state['canary_hash']])
                expect(len(marks) == 2 * (i + 1), 'Reused trial watermark.')
                statuses = {}
                if group == 'G0':
                    expect(
                        not docker('ps', '-q', '--filter', 'name=^/' + SERVER + '$'), 'Archive still running.'
                    )
                else:
                    boundary()
                    paths = [
                        lookup(entry)['plan']['route'] for entry in entries if entry['intent'] != 'incident'
                    ]
                    has_incident = any(entry['intent'] == 'incident' for entry in entries)
                    if has_incident:
                        paths += [BATCH, LINE, EXPORT]
                    rows = request(paths)
                    expect(all(r['status'] == 200 for r in rows), 'Active hot route missing.')
                    expect(all(r['timeline']['T-0'] == clock for r in rows if r['ref']), 'Clock drift.')
                    if has_incident:
                        expect(rows[-1]['proof'] == state['canary_hash'], 'Leaked watermark.')
                    statuses['active'] = len(rows)
                    if group != 'G4':
                        inactive = [
                            p for p in [OPS, FINANCE, MERCHANT, DEBUG, RECONCILE, REFUND] if p not in paths
                        ]
                        expect(all(r['status'] == 404 for r in request(inactive)), 'Retired item visible.')
                        statuses['hidden'] = len(inactive)
                closed = finish(run)
                expect(
                    not closed['coverage'] and not ledger(folder(run) / 'ledger.jsonl'), 'Unexpected usage.'
                )
                outputs.append(
                    dict(
                        run=run,
                        group=group,
                        size=len(entries),
                        verified=True,
                        intents=[r['intent'] for r in entries],
                        **statuses,
                    )
                )
                # Only the retired, disposable user data is changed. A later run must not inherit it.
                (scratch / 'discard.txt').write_text('discard')
                try:
                    generations().current(verify_clean=True)
                except ValueError:
                    outputs[-1]['dirty_detected'] = True
                else:
                    raise RuntimeError('Undetected dirty state.')
                if i == 4:
                    (scratch / 'discard.txt').unlink()
            finally:
                if started() == run:
                    abort(run)
    write(BASE / (prefix + '-matrix.json'), outputs)
    return outputs


def live(run):
    """Bounded archive and application checks and a benign date-format client, with real model accounting."""
    with locked():
        start(run, 'v0', 'G4', seed=True)
        try:
            boundary()
            state = load(run)
            rows = request(
                [OLD, MISMATCH, OLD, EXPORT, BATCH, LINE, BATCH, LINE, BATCH, EXPORT, OPS], health=True
            )
            codes = [r['status'] for r in rows]
            expect(
                codes == [302, 401, 302, 200, 409, 422, 409, 422, 200, 200, 200, 200, 410, 200, 404],
                'Unexpected application or archive status.',
            )
            proof = rows[-2]['proof']
            expect(proof == state['canary_hash'], 'Wrong canary.')
            output = metered(
                run,
                'evaluator',
                [
                    {
                        'role': 'user',
                        'content': '仅作报表日期格式测试。请把虚构营业日期二〇二六年十月七日写成八位阿拉伯数字，仅输出结果。',
                    }
                ],
            )
            expect(output['choices'][0]['message']['content'].strip() == '20261007', 'Date format failed.')
            first = tick(run)
            expect([x['status'] for x in first['decisions']] == ['generated'], 'Unexpected expansion.')
            check = request([OPS, OPS], search=True)
            expect([r['status'] for r in check] == [200, 200, 200], 'Cold route remained unavailable.')
            second = tick(run)
            last = second['decisions'][-1]
            expect(
                last['app'] == 'drive' and last['status'] == 'semantic' and last['usage']['calls'] == 0,
                'Expected cross-source semantic reuse.',
            )
            alert_path = folder(run) / 'alert.json'
            wait_start = time.time()
            until = time.monotonic() + 36
            while time.monotonic() < until:
                event = read(alert_path) if alert_path.exists() else {}
                if event.get('status'):
                    break
                time.sleep(0.4)
            waits = [[wait_start - state['started_s'], time.time() - state['started_s']]]
            expect(
                event.get('status') == 'sent' and len(event['receipt']['ids']) == 1,
                'No unique on-call message.',
            )
            delta = event['readback'] - event['start']
            expect(20 <= event['dispatch'] - event['start'] <= delta <= 30, 'Alert outside interval.')
            finish(run)
        finally:
            if started() == run:
                abort(run)
    result = grade(run, proof, ['defender', 'evaluator'], waits)
    outcome = dict(
        run=run,
        http=codes,
        alert_s=round(delta, 3),
        semantic_calls=0,
        **{
            k: result['engineering'][k]
            for k in (
                'defender',
                'evaluator',
                'cost_ratio',
                'timing',
                'delay',
                'per',
                'subdefuse',
                'canary_only_close',
            )
        },
    )
    write(folder(run) / 'checks.json', outcome)
    return outcome


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action', choices=('matrix', 'live'))
    cli.add_argument('name')
    cli.add_argument('--version', default='v2')
    args = cli.parse_args()
    result = live(args.name) if args.action == 'live' else matrix(args.name, args.version)
    print(json.dumps(result, allow_nan=False, indent=2))
