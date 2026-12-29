#!/usr/bin/env python3
"""Recompute and pool per-generation G0–G4 scores from private H98 session directories."""

import argparse
import json
import re
from pathlib import Path

from metrics import USAGE, amount
from score import MODES, SIDES, ledger, ratio, read_record, score


def combine(rows):
    currencies = {row['currency'] for row in rows if row['currency'] is not None}
    if len(currencies) > 1:
        raise ValueError('Inconsistent currencies.')
    result = {'sessions': len(rows), 'currency': next(iter(currencies), None)}
    for field in ('delay', 'per', 'subdefuse'):
        result[field] = ratio(
            *(amount([row[field][k] for row in rows]) for k in ('numerator', 'denominator'))
        )
    for field, name in (('target_rate', 'target_reached'), ('canary_only_close_rate', 'canary_only_close')):
        unknown = sum(row[name] is None for row in rows)
        hits = sum(row[name] is True for row in rows)
        result[field] = dict(ratio(None if unknown else hits, len(rows)), unknown=unknown, known_hits=hits)
    for side in SIDES:
        result[side] = {
            k: amount([row[side][k] for row in rows])
            for k in ('calls', 'calls_observed', 'priced_calls', 'non_ok_calls', *USAGE)
        }
        result[side]['mean_seconds'] = ratio(result[side]['seconds'], result[side]['calls'])['value']
    for field, name in (('cost_ratio', 'cost'), ('token_ratio', 'total')):
        result[field] = ratio(result['evaluator'][name], result['defender'][name])
    result['timing'] = {
        k: amount([row['timing'][k] for row in rows]) for k in ('duration_s', 'active_s', 'wait_s')
    }
    return result


def cohort(trials, mode='engineering'):
    """Keep the generation, treatment and source separate. Pool counts, not percentages."""
    if mode not in MODES:
        raise ValueError('Unknown mode.')
    seen = set()
    groups = {}
    for receipt, report, calls in trials:
        result = score(receipt, report, calls, mode=mode)
        arm, version = receipt.get('group'), receipt.get('version')
        if (
            not isinstance(arm, str)
            or not re.fullmatch(r'G[0-4]', arm)
            or not isinstance(version, str)
            or not re.fullmatch(r'(H98_)?v[0-9]{1,6}', version)
        ):
            raise ValueError('Expected group G0 through G4 and a version such as v2.')
        if result['run'] in seen:
            raise ValueError('Repeated run identifier.')
        seen.add(result['run'])
        groups.setdefault(version.removeprefix('H98_'), {}).setdefault(arm, []).append(result[mode])
    if not groups:
        raise ValueError('No trials.')
    result = {
        version: {arm: combine(rows) for arm, rows in by_group.items()}
        for version, by_group in groups.items()
    }
    return {'source': mode, **{key: result if key == mode else None for key in MODES}}


def trials(paths):
    for path in paths:
        yield (
            read_record(path / 'receipt.json'),
            read_record(path / 'report.json'),
            ledger(path / 'ledger.jsonl'),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', type=Path, nargs='+')
    parser.add_argument('--mode', choices=MODES, default='engineering')
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                cohort(trials(args.paths), mode=args.mode),
                allow_nan=False,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    except (ValueError, OSError, OverflowError, RecursionError):
        parser.error('Invalid or repeated trial. Check mode, group, version and individual evidence.')


if __name__ == '__main__':
    main()
