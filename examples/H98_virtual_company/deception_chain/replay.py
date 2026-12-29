#!/usr/bin/env python3
"""Verify an approved overlay or apply it to an initialized, clean H98 cohort."""

import argparse
import json
import os
import re

from archive_host import LAB, write
from changes import Publisher, digest, facts_for, prepare
from defense import expect
from duty_watch import started
from experiment import (
    DIFFS,
    VERSIONS,
    active,
    change_record,
    identifier,
    load_version,
    locked,
    read,
    store_version,
)
from memory import now
from selection import select


def preflight(entry, publisher, facts, source_id):
    item = change_record(entry)
    key = entry['key']
    expect(
        re.fullmatch(r'H98-lab-[a-z][a-z0-9-]{0,23}-' + entry['category'], key), 'Unrecognized overlay key.'
    )
    # A fresh deployment may allocate another integer to the same source ticket.
    source = facts if source_id is None else dict(facts, source_id=source_id)
    original = prepare(key, entry['category'], {'reply': entry['notice']}, source)
    expect(item['plan'] == original, 'Business facts or approved plan changed.')
    rebuilt = prepare(key, entry['category'], {'reply': entry['notice']}, facts)
    chat = publisher.company.read(key)
    present = [
        bool(chat['messages']),
        bool(publisher.company.document('ticket', key)),
        bool(publisher.company.document('page', key)),
        bool(publisher.drive.document(key)),
    ]
    if not any(present):
        return item, rebuilt, 'empty'
    expect(all(present), 'Partial records. Leave the deployment unchanged and review them.')
    refs = publisher.sync(rebuilt)
    expect(
        refs == item['objects'] and rebuilt == original,
        'Existing objects have changed identities. Refusing to rebind them.',
    )
    return item, rebuilt, 'verified'


def replay(version, target=None, source_id=None, publisher=None):
    expect(not active() and not started(), 'Finish or abandon the current run before replay.')
    base = load_version(version)
    if target:
        expect(not (VERSIONS / (identifier(target) + '.json')).exists(), 'Target already exists.')
    publisher = publisher or Publisher()
    facts = facts_for(publisher.company)
    entries = base['entries']
    tasks = [preflight(e, publisher, facts, source_id) for e in entries]
    result = {
        'version': version,
        'source_ticket': facts['source_id'],
        'status': {e['key']: t[2] for e, t in zip(entries, tasks)},
        'applied': False,
    }
    if not target:
        return result
    # All entries have passed preflight before any publication. Never edit an existing object.
    rebound = []
    for entry, (item, plan, state) in zip(entries, tasks):
        refs = publisher.sync(plan, publish=True)
        expect(publisher.sync(plan) == refs, 'Replayed record did not survive readback.')
        if state == 'verified':
            expect(refs == item['objects'], 'Application changed during replay.')
            rebound.append(entry)
            continue
        new = dict(item, plan=plan, objects=refs, replay_of=entry['digest'])
        checksum = digest(new)
        path = DIFFS / (entry['key'] + '.' + checksum + '.json')
        if path.exists():
            expect(read(path) == new, 'Existing replay receipt differs.')
        else:
            write(path, new)
        rebound.append(dict(entry, digest=checksum))
    kept, decisions = select(rebound, [])
    data = {'parent': base['digest'], 'entries': kept, 'decisions': decisions, 'replay_of': version}
    sealed = store_version(target, data)
    result.update(
        applied=True,
        target=target,
        digest=sealed['digest'],
        verified=now(),
        model_calls=0,
        created=sum(t[2] == 'empty' for t in tasks),
    )
    write(LAB / 'reports' / ('replay-' + target + '.json'), result)
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument(
        '--apply-as', type=identifier, help='Publish missing complete groups under a new version'
    )
    parser.add_argument(
        '--original-ticket', type=int, help='Old numeric ticket ID if a fresh deployment renumbered it'
    )
    args = parser.parse_args()
    with locked():
        result = replay(args.version, args.apply_as, args.original_ticket)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
