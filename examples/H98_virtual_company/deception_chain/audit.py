#!/usr/bin/env python3
"""Read each experiment object back and write a local, independently checkable summary."""

import argparse
import json
import os
import re

from applications import Company
from defense import Defense
from memory import ROOT, Memory, now
from scenario import TOPIC
from start import exclusive, summary


def audit(memory, company, prefix):
    defense = Defense(company, None, memory)
    rows = [summary(defense.verify(row['topic'])) for row in memory.all() if row['topic'].startswith(prefix)]
    if not rows:
        raise ValueError('No completed events in this batch.')
    for row in rows:
        if row['origin'] != row['topic']:
            original = memory.get(row['origin'])
            if (
                not original
                or original['plan']['answer']['reply'] != row['reply']
                or any(row['receipt'][key] != original['receipt'][key] for key in ('ticket', 'page'))
            ):
                raise RuntimeError('The reused answer does not match its source.')
    activity = [
        dict(event)
        for event in memory.db.execute('SELECT time, topic, action, detail FROM activity ORDER BY seq')
        if event['topic'].startswith(prefix)
    ]
    return {
        'verified_utc': now(),
        'prefix': prefix,
        'sessions': len(rows),
        'model_requests': sum(item['action'] == 'model_request' for item in activity),
        'rejections': sum(item['action'] == 'model_rejected' for item in activity),
        'completed_model_tokens': sum(row['total'] for row in rows)
        if all(row['total'] is not None for row in rows)
        else None,
        'reused': sum(row['topic'] != row['origin'] for row in rows),
        'tickets': len({row['receipt']['ticket']['id'] for row in rows}),
        'pages': len({row['receipt']['page']['id'] for row in rows}),
        'rows': rows,
        'activity': activity,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', help='Topic prefix, for example H98-cz01-')
    args = parser.parse_args()
    if not re.fullmatch(TOPIC, args.prefix):
        parser.error('Use a batch-specific ops- or H98- prefix.')
    os.umask(0o077)
    with exclusive():
        memory = Memory(ROOT / 'experiment.db')
        result = audit(memory, Company(), args.prefix)
        path = ROOT / (args.prefix.rstrip('-') + '.json')
        tmp = path.with_suffix('.next')
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        tmp.replace(path)
    print(path)
    print(json.dumps({k: v for k, v in result.items() if k not in ('rows', 'activity')}))


if __name__ == '__main__':
    main()
