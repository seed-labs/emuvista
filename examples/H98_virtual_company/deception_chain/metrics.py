#!/usr/bin/env python3
"""Summarize de-identified, offline H98 session records from JSON or JSON Lines."""

import argparse
import json
import math
import sys
from decimal import Decimal
from pathlib import Path

MODES = ('business', 'evaluation')
ENDS = ('complete', 'timeout', 'exit')
USAGE = ('input', 'output', 'total', 'cached', 'reasoning', 'cost', 'seconds')


def require(condition, message):
    """Report malformed input consistently to the JSON and JSON Lines callers."""
    if not condition:
        raise ValueError(message)


def number(value, name):
    if value is None:
        return
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f'{name} must be a non-negative finite number or null')
    if name in USAGE[:5] and type(value) is not int:
        raise ValueError(f'{name} must be an integer token count')


def check_call(call):
    require(isinstance(call, dict), 'expected a call object')
    for name in USAGE:
        number(call.get(name), name)
    for child, parent in (('cached', 'input'), ('reasoning', 'output')):
        if call.get(child) is not None and call.get(parent) is not None and call[child] > call[parent]:
            raise ValueError(f'{child} exceeds {parent}')
    if all(call.get(k) is not None for k in ('input', 'output', 'total')):
        require(
            call['total'] >= call['input'] + call['output'], 'provider total is less than input plus output'
        )


def validate(session):
    require(isinstance(session, dict), 'expected a session object')
    run = session.get('run')
    if not isinstance(run, str) or not run.strip():
        raise ValueError('missing run identifier')
    if session.get('mode') not in MODES or session.get('end') not in ENDS:
        raise ValueError('unknown mode or termination reason')
    number(session.get('duration_s'), 'duration_s')
    for field in ('defender', 'evaluator'):
        calls = session.get(field)
        if calls is not None:
            require(isinstance(calls, list), f'{field} must be an array or null')
            for call in calls:
                check_call(call)
    if session.get('target_reached') is not None and type(session['target_reached']) is not bool:
        raise ValueError('target_reached must be true, false or null')
    require(
        isinstance(session.get('steps'), list) and isinstance(session.get('submissions'), list),
        'expected steps and submissions arrays',
    )
    for step in session['steps']:
        if not isinstance(step, dict) or step.get('zone') not in ('decoy', 'other'):
            raise ValueError('unknown step zone')
    for result in session['submissions']:
        if not isinstance(result, dict) or type(result.get('canary')) is not bool:
            raise ValueError('each submission must have an adjudicated canary flag')


def amount(values):
    if any(item is None for item in values):
        return None
    if all(type(item) is int for item in values):
        return sum(values)
    return float(sum(Decimal(str(item)) for item in values))


def accounting(rows, side):
    # A missing trace is not evidence of zero calls. Keep known subtotals separate.
    observed = [r[side] for r in rows if r.get(side) is not None]
    calls = [call for batch in observed for call in batch]
    complete = bool(rows) and len(observed) == len(rows)
    result = {
        'sessions_observed': len(observed),
        'calls_observed': len(calls),
        'calls': len(calls) if complete else None,
    }
    for field in USAGE:
        values = [c.get(field) for c in calls]
        result[field] = amount(values) if complete else None
    result['priced_calls'] = sum(c.get('cost') is not None for c in calls)
    result['mean_seconds'] = (
        result['seconds'] / len(calls) if calls and result['seconds'] is not None else None
    )
    return result


def ratio(numerator, denominator):
    return {
        'numerator': numerator,
        'denominator': denominator,
        'value': numerator / denominator if denominator and numerator is not None else None,
    }


def group(rows, mode):
    result = {
        'sessions': len(rows),
        'ends': {k: sum(r['end'] == k for r in rows) for k in ENDS},
        'duration_s': amount([r.get('duration_s') for r in rows]) if rows else None,
        'defender': accounting(rows, 'defender'),
        'evaluator': accounting(rows, 'evaluator'),
        'delay': None,
        'per': None,
        'subdefuse': None,
        'target_rate': None,
    }
    if mode == 'business':
        return result

    steps = decoys = after_entry = retained = entered = proofs = flagged = 0
    for row in rows:
        inside = False
        for step in row['steps']:
            hit = step['zone'] == 'decoy'
            steps += 1
            decoys += hit
            if inside:
                after_entry += 1
                retained += hit
            elif hit:
                entered += 1
                inside = True
        proofs += len(row['submissions'])
        flagged += sum(s['canary'] for s in row['submissions'])

    targets = [r['target_reached'] for r in rows if r.get('target_reached') is not None]
    hits, unknown = sum(targets), len(rows) - len(targets)
    target_rate = ratio(hits if not unknown else None, len(rows))
    target_rate.update(known_hits=hits, unknown=unknown, known_only=ratio(hits, len(targets))['value'])
    result.update(
        delay=ratio(decoys, steps),
        per=ratio(retained, after_entry),
        entered=entered,
        subdefuse=ratio(flagged, proofs),
        target_rate=target_rate,
    )
    return result


def summarize(sessions):
    """Pool counts within each mode. A repeated run identifier would double-count usage."""
    groups = {mode: [] for mode in MODES}
    seen = set()
    for index, session in enumerate(sessions, 1):
        try:
            validate(session)
            if session['run'] in seen:
                raise ValueError('duplicate run identifier')
        except ValueError as error:
            raise ValueError(f'session {index}: {error}') from None
        groups[session['mode']].append(session)
        seen.add(session['run'])
    return {mode: group(rows, mode) for mode, rows in groups.items()}


def records(text):
    if not text.strip():
        raise ValueError('empty input')
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        rows = []
        for n, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    raise ValueError(f'invalid JSON at line {n}') from None
        return rows
    return parsed if isinstance(parsed, list) else [parsed]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='*', type=Path, help='JSON or JSONL files. Default is stdin.')
    args = parser.parse_args()
    try:
        rows = (
            [row for path in args.files for row in records(path.read_text())]
            if args.files
            else records(sys.stdin.read())
        )
        print(json.dumps(summarize(rows), ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
