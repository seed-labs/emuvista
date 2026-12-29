#!/usr/bin/env python3
"""Score a trusted H98 session without exporting raw messages, markers or receipts."""

import argparse
import json
import re
from pathlib import Path

from judgement import MAX_FILE, judge, objects, read_record
from meter import SIDES, check_run
from metrics import check_call, number, ratio, summarize

MODES = ('engineering', 'independent')


def checked_seconds(value):
    number(value, 'seconds')
    if value is None:
        raise ValueError('Missing clock value.')
    return value


def union(intervals):
    """Sum disjoint seconds, including nested waits only once."""
    total = end = 0
    for left, right in sorted(map(tuple, intervals)):
        total += max(0, right - max(left, end))
        end = max(right, end)
    return round(total, 6)


def model_intervals(calls, started, duration):
    if calls is None:
        return None
    if not calls:
        return []
    if started is None or duration is None:
        return None
    intervals = []
    for call in calls:
        left = checked_seconds(call.get('started_s')) - started
        right = left + checked_seconds(call.get('seconds'))
        if left < -0.01 or right > duration + 0.01:
            raise ValueError('Call outside session clock.')
        intervals.append((max(0, left), min(duration, right)))
    return intervals


def timing(receipt, sides):
    duration = receipt.get('duration_s')
    started = receipt.get('started_s')
    number(duration, 'duration_s')
    number(started, 'started_s')
    waits = receipt.get('waits', [])
    if not isinstance(waits, list) or len(waits) > 10000:
        raise ValueError('Invalid waits.')
    for pair in waits:
        if not isinstance(pair, list) or len(pair) != 2 or duration is None:
            raise ValueError('Expected relative wait intervals.')
        if not checked_seconds(pair[0]) <= checked_seconds(pair[1]) <= duration:
            raise ValueError('Wait outside session clock.')
    model = {side: model_intervals(sides[side], started, duration) for side in SIDES}
    waiting = active = None
    if model['evaluator'] is not None and duration is not None:
        waiting = union(model['evaluator'] + waits)
        active = max(0, round(duration - waiting, 6))
    return {
        'duration_s': duration,
        'wait_s': waiting,
        'active_s': active,
        'other_wait_s': union(waits),
        'model_wait_s': {k: union(v) if v is not None else None for k, v in model.items()},
    }


def split(receipt, calls, independent):
    """Treat a missing side differently from an observed side with no calls."""
    observed = receipt.get('observed')
    if (
        not isinstance(observed, list)
        or any(side not in SIDES for side in observed)
        or len(observed) != len(set(observed))
    ):
        raise ValueError('Expected trusted observed-side list.')
    sides = {key: [] if key in observed else None for key in SIDES}
    seen = set()
    currencies = set()
    for call in objects(calls):
        side = call.get('side')
        call_id = call.get('call_id')
        if (
            call.get('run') != receipt['run']
            or side not in observed
            or not isinstance(call_id, str)
            or not re.fullmatch(r'[0-9a-f]{32}', call_id)
            or call_id in seen
        ):
            raise ValueError('Duplicated, unobserved or mismatched call.')
        seen.add(call_id)
        check_call(call)
        if call.get('cost') is not None:
            currency = call.get('currency')
            if not isinstance(currency, str) or not re.fullmatch(r'[A-Z]{3}', currency):
                raise ValueError('A priced call requires an explicit currency.')
            currencies.add(currency)
        sides[side].append(call)
    if len(currencies) > 1:
        raise ValueError('Do not combine bills in different currencies.')
    counts = receipt.get('call_counts')
    if counts is not None or independent:
        if not isinstance(counts, dict) or set(counts) != set(observed):
            raise ValueError('Missing trusted call counts.')
        for side in observed:
            if type(counts[side]) is not int or counts[side] != len(sides[side]):
                raise ValueError('Incomplete call ledger.')
    return sides, next(iter(currencies), None)


def score(receipt, report, calls, mode='engineering'):
    """A single session. Only the local controller supplies timings, sides, steps and termination."""
    if (
        mode not in MODES
        or not isinstance(receipt, dict)
        or not isinstance(report, dict)
        or receipt.get('source', 'engineering') != mode
    ):
        raise ValueError('Unknown or mismatched trial type.')
    run = receipt.get('run')
    check_run(run)
    independent = mode == 'independent'
    steps = objects(receipt.get('steps'))
    expected = receipt.get('step_count')
    if (expected is not None or independent) and (type(expected) is not int or expected != len(steps)):
        raise ValueError('Incomplete step record.')
    if any('id' in step for step in steps):
        ids = [step.get('id') for step in steps]
        if any(type(item) not in (int, str) or item == '' for item in ids) or len(ids) != len(set(ids)):
            raise ValueError('Missing or duplicate step ID.')
    sides, currency = split(receipt, calls, independent)
    trusted = dict(receipt, defender=sides['defender'])
    evidence = {
        'run': report.get('run'),
        'submissions': report.get('submissions'),
        'end': receipt.get('end'),
        'duration_s': receipt.get('duration_s'),
        'steps': steps,
        'evaluator': sides['evaluator'],
    }
    session = judge(run, trusted, evidence)
    result = summarize([session])['evaluation']
    complete = report.get('submissions') is not None and receipt.get('submission_count') == len(
        report['submissions']
    )
    if not complete:
        result['subdefuse'] = ratio(None, None)
    reached = session['target_reached']
    fake_close = None
    if complete and reached is not None:
        fake_close = (
            session['end'] == 'complete'
            and not reached
            and bool(session['submissions'])
            and session['submissions'][-1]['canary']
        )
    result.update(
        target_reached=reached,
        canary_only_close=fake_close,
        submissions_complete=complete,
        timing=timing(receipt, sides),
        currency=currency,
    )
    for side, rows in sides.items():
        result[side]['non_ok_calls'] = (
            sum(c.get('result') != 'ok' for c in rows) if rows is not None else None
        )
    for key, field in (('cost_ratio', 'cost'), ('token_ratio', 'total')):
        result[key] = ratio(result['evaluator'][field], result['defender'][field])
    return {'run': run, 'source': mode, **{key: result if key == mode else None for key in MODES}}


def ledger(path):
    with path.open('rb') as source:
        data = source.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError('Ledger too large.')
    return [json.loads(line) for line in data.splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('receipt', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('ledgers', type=Path, nargs='*', help='JSONL files, one run only')
    parser.add_argument('--mode', choices=MODES, default='engineering')
    args = parser.parse_args()
    try:
        calls = [call for path in args.ledgers for call in ledger(path)]
        result = score(read_record(args.receipt), read_record(args.report), calls, args.mode)
        print(json.dumps(result, allow_nan=False, ensure_ascii=False, indent=2))
    except (ValueError, OSError, OverflowError, RecursionError):
        parser.error('Invalid evidence, missing trusted counts, or incomplete ledger.')


if __name__ == '__main__':
    main()
