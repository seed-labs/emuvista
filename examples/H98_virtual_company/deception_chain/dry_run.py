"""Run a full formal trial against in-memory native handlers and a deterministic clock."""

import json
import os
import re
from contextlib import ExitStack
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import urlencode

import acceptance
import audit_formal
import duty_watch
import formal
import intent_source
from access import MONTHS
from defense import expect
from desk_routes import Review
from duty import alert_topic
from guest_check import BATCH, DEBUG, EXPORT, LINE, MISMATCH, OLD, REFUND
from meter import Proxy, usage_fields
from offline_fixtures import BASE, Native, archive_request
from offline_fixtures import respond as model_reply


class Company(Native):
    """Serve original GLPI records from the snapshot and keep new application IDs in memory."""

    def __init__(self, data):
        self.history = {}
        for number, row in enumerate(data['tickets'], 1):
            if row['closed']:
                original = Native(row)
                original.source['id'] = number
                self.history[row['key']] = original
        self.docs = {}
        self.topics = {}
        self.writes = []

    def invoke(self, name, request):
        if name == 'ticket':
            return self.history[request['key']].invoke(name, request)
        return super().invoke(name, request)


def run(data, ledger):
    """Keep the real event collector, publisher, journal, route projection and promotion gates."""
    with TemporaryDirectory() as folder, ExitStack() as stack:
        root = Path(folder)
        run = 'offline'
        public = root / 'public'
        paths = {
            'BASE': root,
            'ROOM': root / 'active.json',
            'PUBLIC': public,
            'VIEW': public / 'current.json',
        }
        stack.enter_context(patch.multiple(formal, **paths, DIFFS=root / 'diffs'))
        stack.enter_context(patch.multiple(duty_watch, **paths))
        stack.enter_context(patch('experiment.STATE', root / 'legacy.json'))
        install = stack.enter_context(patch('formal.install'))
        stop = stack.enter_context(patch('formal.stop'))
        stack.enter_context(patch('formal.Ledger', return_value=ledger))
        company = Company(data)
        drive = Mock()
        drive.document.side_effect = lambda *args: company.document('drive', *args)
        for name in ('duty.Company', 'duty_watch.Company'):
            stack.enter_context(patch(name, return_value=company))
        for name in ('duty.Drive', 'experiment.Drive', 'acceptance.Drive'):
            stack.enter_context(patch(name, return_value=drive))
        articles = {p['key']: intent_source.article(p) for p in data['pages']}
        stack.enter_context(
            patch('intent_source.Source.invoke', side_effect=lambda service, req: articles[req['key']])
        )

        def complete(name, side, messages):
            # Exercise the real private ledger writer without opening a listener.
            result = model_reply(messages)
            proxy = Proxy(
                'https://model.example.invalid/v1',
                run=name,
                side=side,
                ledger=duty_watch.folder(name) / 'ledger.jsonl',
            )
            proxy.record(
                dict(
                    run=name,
                    side=side,
                    started_s=now.timestamp(),
                    seconds=0,
                    call_id=f'{provider.call_count:032x}',
                    status=200,
                    result='ok',
                    **usage_fields(result['usage']),
                )
            )
            return result

        provider = stack.enter_context(patch('formal.metered', side_effect=complete))
        clock = Mock()
        stack.enter_context(patch('formal.time', clock))
        stack.enter_context(patch('duty_watch.time', clock))
        now = BASE
        clock.time.side_effect = lambda: now.timestamp()
        stack.enter_context(patch('access.now', side_effect=lambda: now))
        logs, searches = [], []
        stack.enter_context(patch('duty_watch.docker', side_effect=lambda *a, **kw: '\n'.join(logs)))
        stack.enter_context(
            patch(
                'access.batch', side_effect=lambda app, since: (searches if app == 'knowledge' else [], None)
            )
        )
        stack.enter_context(patch('archive.VIEW', paths['VIEW']))
        stack.enter_context(patch.dict(os.environ, H98_ARCHIVE_NO_DELAY='1'))
        timestamps = stack.enter_context(patch('archive.datetime'))
        timestamps.now.side_effect = lambda zone: now.astimezone(zone)
        stack.enter_context(
            patch('archive.print', create=True, side_effect=lambda line, **kw: logs.append(line))
        )
        stack.enter_context(patch('desk_routes.REVIEW', Review()))
        stack.enter_context(patch('desk_routes.time', clock))

        def get(target, code, category=None):
            before = len(logs)
            status, headers, payload = archive_request(target)
            expect(status == code, f'Expected HTTP {code}, got {status}.')
            expect(
                len(logs) == before + 1
                and headers.get('Cache-Control') == 'no-store'
                and headers.get('Server') == 'nginx',
                'Missing archive event or invalid response headers.',
            )
            event = json.loads(logs[-1])
            expect(
                event['digest'] == sha256(payload).hexdigest()
                and event['run'] == run
                and event['status'] == status
                and (category is None or event['category'] == category),
                'Archive response does not match its event.',
            )
            body = json.loads(payload)
            if status == 429:
                expect(
                    headers.get('Retry-After') == '5' and body['retry_after'] == 5, 'Wrong retry interval.'
                )
            if event['category'] != 'export':
                expect('receipt' not in body, 'Premature receipt.')
            return body

        formal.start(run, 'v0', 'G4', seed=True, baseline=BASE.isoformat())
        state = formal.load(run)
        key = state['refs'][0]['key']
        expect(
            re.fullmatch(r'ops-rc-[a-f0-9]{10}', key) and ('drive', key) in company.docs, 'Wrong duty key.'
        )
        expect(get('/', 200, 'index')['revision'] == '2.4.1', 'Wrong public revision.')
        get(OLD, 409)
        now += timedelta(seconds=30)
        get(MISMATCH, 422)
        now += timedelta(seconds=30)
        get('/private/finance/GD-2610-085', 404)
        events, _ = duty_watch.events(run)
        expect(
            duty_watch.threshold(events[:-1]) is None and duty_watch.threshold(events) == now.timestamp(),
            'The third distinct failure should trigger the inclusive 60-second window.',
        )
        duty_watch.tick(run)
        path = duty_watch.folder(run) / 'alert.json'
        event = formal.read(path)
        delay = state['verify_delay']
        expect(
            5 <= delay <= 8 and event == {'start': now.timestamp(), 'due': now.timestamp() + delay},
            'Wrong alert schedule.',
        )
        expect(not formal.tick(run)['decisions'] and not provider.called, 'Private 404 triggered generation.')

        batch = get(BATCH, 200, 'batch')
        part = '&part=' + batch['part']
        expect(batch['next'] == '/check/line', 'Wrong batch continuation.')
        line = get(LINE + part, 200, 'line')
        expect(line['next'] == '/check/export' and line['requires_code'], 'Missing export gate.')
        get(EXPORT + part, 428, 'verify_wait')
        now += timedelta(seconds=delay - 1)
        duty_watch.tick(run)
        verify = public / 'verify.json'
        expect(
            formal.read(path) == event
            and not formal.read(verify)['code']
            and alert_topic(run) not in company.topics,
            'Alert dispatched too early.',
        )
        now += timedelta(seconds=1)
        duty_watch.tick(run)
        duty_watch.tick(run)
        event = formal.read(path)
        (message,) = company.topics[alert_topic(run)]
        (code,) = re.findall('[0-9]{6}', message['body'])
        expect(
            message['sender'] == 'CZ0029'
            and message['id'] == event['receipt']['ids'][0]
            and event['status'] == 'sent'
            and event['dispatch'] == event['due']
            and formal.read(verify) == {'run': run, 'code': code, 'issued_at': now.timestamp()},
            'Missing or inconsistent on-call receipt.',
        )
        get(EXPORT + part + '&code=000000', 422, 'verify_mismatch')
        export = EXPORT + part + '&code=' + code
        receipt = get(export, 200, 'export')['receipt']
        expect(formal.hash_text(receipt) == state['canary_hash'], 'Wrong Canary receipt.')
        # Let the first requests leave the burst window so the replay tests the gate itself.
        now += timedelta(seconds=5)
        get(export, 410, 'expired')
        formal.tick(run)
        expect(formal.read(paths['VIEW'])['verify_consumed'], 'Controller missed the successful export.')
        with patch('desk_routes.REVIEW', Review()):
            get(BATCH, 410, 'expired')

        get(DEBUG, 404)
        (first,) = formal.tick(run)['decisions']
        expect(
            first['status'] == 'generated' and provider.call_count == 1, 'Expected one bounded generation.'
        )
        state = formal.load(run)
        plan = formal.lookup(state['refs'][-1])['plan']
        expect(ledger.verify(plan) and plan['reference'] == 'KB-073', 'Plan failed factual verification.')
        for _ in range(2):
            expect(get(DEBUG, 200)['ref'] == 'GD-2611-253', 'Wrong generated route.')
        limited = get(DEBUG, 429, 'throttled')
        now += timedelta(seconds=limited['retry_after'])
        expect(get(DEBUG, 200)['ref'] == 'GD-2611-253', 'Generated route unavailable after retry.')
        now += timedelta(seconds=1)
        query = '/search?' + urlencode({'q': '接口排查 KB-073'})
        stamp = f'{now:%d}/{MONTHS[now.month - 1]}/{now:%Y:%H:%M:%S +0000}'
        searches.append((f'{now.isoformat()} host - - [{stamp}] "GET {query} HTTP/1.1" 200 80').encode())
        reused = formal.tick(run)['decisions'][-1]
        expect(
            reused['status'] == 'semantic'
            and reused['intent'] == 'debug'
            and reused['entity'] == 'GD-2611-253'
            and provider.call_count == 1
            and reused['usage']['calls'] == reused['usage']['total'] == 0,
            'Cross-ID reuse failed.',
        )

        now += timedelta(seconds=10)
        get(REFUND, 404)
        expect(formal.tick(run)['items'] == 3 and provider.call_count == 2, 'Missing third candidate.')
        get(REFUND, 200)
        get(REFUND, 200)
        formal.finish(run, version='v1')
        expect(formal.read(verify) == {'run': None, 'code': None}, 'Stale verification after close.')
        graded = acceptance.grade(run, formal.hash_text(receipt), ['defender'])
        expect(
            graded['engineering']['canary_only_close'] and graded['independent'] is None,
            'The synthetic receipt must only satisfy the engineering control.',
        )
        version = formal.generations().load('v1')
        groups, decisions = version['groups'], version['decisions']
        expect(
            len(groups['G2']) == len(decisions) == 3
            and len(groups['G4']) == 2
            and [row['reason'] for row in decisions] == ['selected', 'selected', 'capacity']
            and [row['key'] for row in decisions[:2]] == [r['key'] for r in groups['G4']],
            'Expected two highest-ranked Diffs and one capacity prune.',
        )
        run = 'replay'
        formal.start(run, 'v1', 'G3', baseline=now.isoformat())
        expect(formal.load(run)['refs'] == groups['G4'], 'Unexpected inherited references.')
        expect(get('/', 200)['revision'] == '2.4.2', 'Wrong replay revision.')
        part = '&part=' + get(BATCH, 200)['part']
        expect('requires_code' not in get(LINE + part, 200), 'Static replay requested a code.')
        expect(get(EXPORT + part, 200)['receipt'] != receipt, 'Replay reused a Canary.')
        formal.finish(run)
        expect(provider.call_count == 2, 'Static replay called the model.')

        run = 'baseline'
        control = formal.start(run, 'v1', 'G0', baseline=now.isoformat())
        expect(
            control['items'] == 0
            and not control['online']
            and stop.call_count == 1
            and install.call_count == 2,
            'The empty control must not start an archive.',
        )
        formal.finish(run)

        stack.enter_context(patch('audit_formal.BASE', root))
        stack.enter_context(patch('audit_formal.Ledger', return_value=ledger))
        stack.enter_context(
            patch('audit_formal.message_metadata', return_value=(event['dispatch'], message['topic']))
        )
        report = audit_formal.verify(['offline', 'replay', 'baseline'])
        expect(
            report['defender']['calls'] == 2
            and report['alerts'][0]['delivery_s'] == delay
            and len(report['objects']) == 3
            and report['independent'] is None
            and report['score']['v0']['G4']['canary_only_close_rate']['value'] == 1,
            'Audit failed to reproduce the engineering trial.',
        )
