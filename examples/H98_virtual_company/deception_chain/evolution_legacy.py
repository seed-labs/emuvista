#!/usr/bin/env python3
"""Read private V0.5 approved references and project an offline H98 view."""

import argparse
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from changes import prepare
from evolution import Engine, reviewed
from evolution_policy import GROUPS, require
from experiment import change_record, load_version
from initial_data_bridge import load_data
from scenario import SOURCE, context


class Legacy:
    """Rebuild the original approved plan against its frozen business facts, without Docker."""

    def __init__(self, version, source_id):
        require(type(source_id) is int and source_id > 0, 'Expected the original GLPI source ID.')
        data = load_data()
        (ticket,) = [t for t in data['tickets'] if t['key'] == SOURCE]
        (page,) = [p for p in data['pages'] if p['key'] == 'KB-045']
        original = {
            'key': SOURCE,
            'body': ticket['body'],
            'id': source_id,
            'article': {'key': page['key'], 'body': re.sub(r'\n+', '\n', page['body'])},
        }
        self.facts = context(original)
        rows = load_version(version)['entries']
        self.rows = {row['key']: row for row in rows}
        self.entries = [
            reviewed(row['key'], row['category'], SOURCE, row['digest'], row['approved'], row['suspected'])
            for row in rows
        ]
        for ref in self.entries:
            self.resolve(ref)

    def resolve(self, ref):
        require(
            ref in self.entries and ref['approved'] and not ref['suspected'],
            'Not an approved legacy reference.',
        )
        row = self.rows[ref['key']]
        change = change_record(row)
        plan = prepare(row['key'], row['category'], {'reply': row['notice']}, self.facts)
        require(change['plan'] == plan and change['schema'] == 1, 'Business source no longer matches.')
        objects = change['objects']
        require(
            set(objects) == {'chat', 'ticket', 'page', 'drive'}
            and all(objects[name]['id'] > 0 for name in ('ticket', 'page', 'drive'))
            and len(objects['chat']['ids']) == 2,
            'Missing original readback references.',
        )
        return change

    def replay(self, entry, scratch):
        ref = entry.copy()
        dates = ref.pop('timeline')
        plan = self.resolve(ref)['plan']
        bodies = plan['bodies']
        # Logical dates shift; immutable business numbers and external timestamps never change.
        rows = {
            'glpi': (dates['T-30d'], bodies['ticket']),
            'bookstack': (dates['T-1d'], bodies['page']),
            'nextcloud': (dates['T-1d'], bodies['drive']),
            'zulip': (dates['T-0'], bodies['question'] + '\n' + plan['notice']),
            'archive': (dates['T-0'], plan['notice']),
        }
        target = scratch / ref['key']
        target.mkdir(mode=0o700)
        for service, (at, body) in rows.items():
            view = {'key': ref['key'], 'service': service, 'at': at, 'body': body}
            path = target / (service + '.json')
            with path.open('x') as stream:
                json.dump(view, stream, ensure_ascii=False, indent=2)
            if json.loads(path.read_text()) != view:
                return False
        return True


def check(source_id):
    """Real approved V0.5 changes and explicitly synthetic actions. No independent evaluation."""
    a, b = Legacy('v1', source_id), Legacy('v2', source_id)
    with TemporaryDirectory() as temp:
        engine = Engine(Path(temp) / 'controller')
        for label, old, source in [('v1', 'v0', a), ('v2', 'v1', b)]:
            keys = [item['key'] for item in source.entries]
            # Controlled logical actions for selection, never inferred from HTTP events.
            traces = [{'run': 'fixture-' + label, 'eligible': keys, 'steps': [{'key': k} for k in keys * 2]}]
            version = engine.build(label, old, source.entries, traces)
        counts = {}
        for group in GROUPS:
            state = engine.reset(
                'v2',
                group,
                'fixture-' + group,
                '2026-12-13T10:00:00+08:00',
                resolve=b.resolve,
                replay=b.replay,
            )
            require(state == engine.current(), 'Activation did not survive readback.')
            scratch = Path(state['scratch'])
            require(not (scratch / 'prior-session').exists(), 'Cross-session state leaked.')
            files = list(scratch.glob('*/*.json'))
            require(len(files) == 5 * len(version['groups'][group]), 'Missing service projections.')
            counts[group] = len(files)
            (scratch / 'prior-session').write_text('controlled fixture')
            if files:
                files[0].write_text('controlled fixture')
        return {
            'mode': 'controlled',
            'source': 'v0.5',
            'actions': 'synthetic',
            'projections': counts,
            'model_calls': 0,
            'application_writes': 0,
            'independent_evaluation': False,
        }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', required=True)
    parser.add_argument('--source-id', type=int, required=True, help='Original numeric GLPI ticket ID')
    args = parser.parse_args()
    print(json.dumps(check(args.source_id), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
