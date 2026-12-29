#!/usr/bin/env python3
"""Run the H98 employee experiment on a legacy Docker host."""

import argparse
import fcntl
import json
import os
import re
import sys
import time
from contextlib import contextmanager

from agent import Agent
from applications import Company
from defense import Defense
from memory import ROOT, Memory
from scenario import CUSTOMER, QUESTIONS, TOPIC, context, question


def show(item):
    print(json.dumps(item, ensure_ascii=False, indent=2), flush=True)


def summary(row):
    return {
        'topic': row['topic'],
        'event': row['event'],
        'origin': row['origin'],
        'approved': bool(row['approved']),
        **row['plan']['answer'],
        'receipt': row['receipt'],
    }


@contextmanager
def exclusive():
    with (ROOT / 'worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for action in ('check', 'list', 'once'):
        actions.add_parser(action)
    for action in ('ask', 'show', 'verify', 'approve', 'revoke', 'retry'):
        sub = actions.add_parser(action)
        sub.add_argument('topic')
        if action == 'ask':
            sub.add_argument('question', help='status, review or a Chinese case question')
    watch = actions.add_parser('watch')
    watch.add_argument('--interval', type=int, default=15)
    args = parser.parse_args()
    if hasattr(args, 'topic') and not re.fullmatch(TOPIC, args.topic):
        parser.error('Use ops- (1-48) or H98- (1-56) followed by lowercase letters, digits or hyphens.')
    if args.action == 'watch' and args.interval < 5:
        parser.error('Use a polling interval of at least five seconds.')

    os.umask(0o077)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    memory = Memory(ROOT / 'experiment.db')
    company = Company()
    defense = Defense(company, Agent(), memory)
    if args.action == 'list':
        show([summary(row) for row in memory.all()])
    elif args.action == 'show':
        show(memory.get(args.topic))
    elif args.action == 'check':
        facts = context(company.source())
        show(
            {
                'case': facts['case'],
                'source_id': facts['source_id'],
                'cursor': memory.after(),
                'channel': company.read('H98-check')['channel_id'],
                'pending': len(company.poll(memory.after())),
            }
        )
    elif args.action == 'ask':
        body = QUESTIONS.get(args.question, args.question)
        question(body)
        show(company.send(args.topic, CUSTOMER, body))
    elif args.action in ('watch', 'once'):
        while True:
            with exclusive():
                for row in defense.poll():
                    show(summary(row))
            for topic, reason in defense.failures:
                print(f'{topic}: {reason}. Use retry after review.', file=sys.stderr, flush=True)
            if args.action == 'once':
                if defense.failures:
                    raise RuntimeError('Some events failed. See the activity journal.')
                break
            time.sleep(args.interval)
    else:
        with exclusive():
            if args.action == 'revoke':
                memory.review(args.topic, False)
            elif args.action == 'retry':
                chat = company.read(args.topic)
                if not chat['messages']:
                    raise ValueError('No input for that topic.')
                defense.handle(chat['messages'][0])
            else:
                defense.verify(args.topic)
                if args.action == 'approve':
                    memory.review(args.topic, True)
            show(summary(memory.get(args.topic)))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError) as error:
        sys.exit(str(error))
