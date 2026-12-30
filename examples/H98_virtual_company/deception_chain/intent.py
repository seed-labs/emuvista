"""Generate or reuse verified business plans. Application writes stay with the publisher."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from agent import completion
from changes import digest
from intent_facts import LABELS, POLICY, Refusal, check
from intent_signals import APPS, Collector, Ledger
from memory import now
from meter import usage_fields
from model_config import MODEL_NAME, settings, strip_fence

__all__ = ('Collector', 'Engine', 'Ledger', 'complete', 'usage')


def complete(messages):
    return completion(settings(), messages)


def usage(result, seconds):
    data = result.get('usage') if isinstance(result, dict) else None
    model = result.get('model') if isinstance(result, dict) else None
    if not isinstance(model, str) or not MODEL_NAME.fullmatch(model):
        model = None
    return dict(model=model, calls=1, seconds=round(seconds, 6), **usage_fields(data))


def distinct(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), 'duplicate')
    return obj


def proposal(result):
    check(
        isinstance(result, dict) and isinstance(result.get('choices'), list) and len(result['choices']) == 1,
        'shape',
    )
    choice = result['choices'][0]
    check(isinstance(choice, dict) and choice.get('finish_reason') == 'stop', 'incomplete')
    message = choice.get('message')
    check(isinstance(message, dict), 'shape')
    check(not message.get('tool_calls') and not message.get('function_call'), 'unsafe')
    content = message.get('content')
    check(isinstance(content, str) and len(content) <= 4096, 'shape')
    return json.loads(strip_fence(content), object_pairs_hook=distinct)


def answer(status, plan=None, usage=None, reason=None):
    zero = {'calls': 0, 'input': 0, 'output': 0, 'cached': 0, 'reasoning': 0, 'total': 0, 'seconds': 0}
    return {'status': status, 'plan': plan, 'usage': usage or zero, 'reason': reason}


SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY, scope TEXT NOT NULL, semantic TEXT NOT NULL,
    exact TEXT NOT NULL, intent TEXT NOT NULL, entity TEXT NOT NULL,
    status TEXT NOT NULL, reason TEXT, created TEXT NOT NULL,
    usage TEXT, plan TEXT, checksum TEXT, reviewed TEXT,
    UNIQUE(scope, semantic)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_approved ON calls(semantic) WHERE status='approved';
"""


class Engine:
    """Reserve the call before network I/O. A crashed call is not silently billed twice."""

    def __init__(self, folder, ledger, model=complete, budget=8, scope='default', approved_from=None):
        check(type(budget) is int and 0 <= budget <= 128 and callable(model), 'config')
        check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', scope), 'scope')
        self.ledger, self.model, self.scope, self.budget = ledger, model, scope, budget
        self.approved_from = None if approved_from is None else frozenset(approved_from)
        if self.approved_from is not None:
            check(
                len(self.approved_from) <= 128
                and all(isinstance(k, str) and re.fullmatch('[0-9a-f]{64}', k) for k in self.approved_from),
                'scope',
            )
        folder = Path(folder)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        check(
            not folder.is_symlink()
            and folder.stat().st_uid == os.getuid()
            and not folder.stat().st_mode & 0o077,
            'private_directory',
        )
        self.path = folder / 'intent.sqlite3'
        check(not self.path.is_symlink(), 'private_directory')
        with closing(self.connect()) as db:
            self.path.chmod(0o600)
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def slot(self, semantic):
        # Preserve the original global index for standalone clients. A formal run gets
        # its own slot so two isolated trials can each pay for and review the same topic.
        return semantic if self.approved_from is None else self.scope + ':' + semantic

    def eligible(self, db, semantic, intent, entity):
        if self.approved_from is None:
            return db.execute(
                """SELECT * FROM calls WHERE semantic=? AND
                                 (status='approved' OR scope=?) ORDER BY status='approved' DESC LIMIT 1""",
                (semantic, self.scope),
            ).fetchone()
        prior = db.execute(
            """SELECT * FROM calls WHERE scope=? AND semantic IN (?,?)
                              ORDER BY id DESC LIMIT 1""",
            (self.scope, self.slot(semantic), semantic),
        ).fetchone()
        if prior or not self.approved_from:
            return prior
        rows = db.execute(
            """SELECT * FROM calls WHERE intent=? AND entity=? AND status='approved'
                             ORDER BY id DESC""",
            (intent, entity),
        )
        return next((r for r in rows if r['checksum'] in self.approved_from), None)

    def reserve(self, db, signal, semantic):
        # Only an approved plan crosses a run boundary. A staged plan recovers its own publisher.
        db.execute('BEGIN IMMEDIATE')
        row = self.eligible(db, semantic, signal['intent'], signal['entity'])
        if row:
            if row['status'] not in ('approved', 'generated'):
                return answer('blocked', reason=row['status'])
            plan = json.loads(row['plan'])
            self.ledger.verify(plan)
            check(
                row['checksum'] == digest(plan)
                and plan['intent'] == signal['intent']
                and plan['entity'] == signal['entity'],
                'conflict',
            )
            status = 'exact' if row['exact'] == signal['exact'] else 'semantic'
            return answer(status if row['status'] == 'approved' else 'staged', plan)
        used = db.execute('SELECT COUNT(*) FROM calls WHERE scope=?', (self.scope,)).fetchone()[0]
        if used >= self.budget:
            return answer('blocked', reason='budget')
        db.execute(
            """INSERT INTO calls(scope, semantic, exact, intent, entity, status, created)
                      VALUES(?,?,?,?,?,'pending',?)""",
            (self.scope, self.slot(semantic), signal['exact'], signal['intent'], signal['entity'], now()),
        )
        return None

    def decide(self, signal):
        if (
            not isinstance(signal, dict)
            or signal.get('app') not in APPS
            or signal.get('kind') not in ('search', 'missing', 'cross', 'context')
            or not isinstance(signal.get('exact'), str)
            or not re.fullmatch('[a-f0-9]{64}', signal['exact'])
            or not isinstance(signal.get('intent'), str)
            or signal['intent'] not in LABELS
            or not isinstance(signal.get('entity'), str)
            or signal['entity'] not in self.ledger.entities
        ):
            return answer('blocked', reason='unbound')
        intent, entity = signal['intent'], signal['entity']
        try:
            fact = self.ledger.fact(intent, entity)
            semantic = digest([POLICY, intent, fact])
            messages = self.ledger.messages(signal)
            with closing(self.connect()) as db, db:
                previous = self.reserve(db, signal, semantic)
            if previous:
                return previous
        except Refusal as error:
            return answer('blocked', reason=str(error))
        start = time.monotonic()
        result = None
        reason = 'provider'
        try:
            result = self.model(messages)
            reason = 'shape'
            plan = self.ledger.prepare(intent, entity, proposal(result))
            decision = answer('generated', plan)
        except Refusal as error:
            # A caller-supplied provider cannot put its exception text into the journal.
            decision = answer('rejected', reason=str(error) if result is not None else reason)
        except Exception:  # noqa: BLE001 - Always seal the reservation and redact provider errors.
            decision = answer('rejected', reason=reason)
        bill = usage(result, time.monotonic() - start)
        decision['usage'] = bill
        plan = decision['plan']
        with closing(self.connect()) as db, db:
            changed = db.execute(
                """UPDATE calls SET usage=?, status=?, reason=?, plan=?, checksum=?
                                    WHERE scope=? AND semantic=? AND status='pending' """,
                (
                    json.dumps(bill),
                    decision['status'],
                    decision['reason'],
                    json.dumps(plan, ensure_ascii=False) if plan else None,
                    digest(plan) if plan else None,
                    self.scope,
                    self.slot(semantic),
                ),
            )
            check(changed.rowcount == 1, 'journal')
        return decision

    def approve(self, plan):
        self.ledger.verify(plan)
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            prior = self.eligible(db, plan['facts'], plan['intent'], plan['entity'])
            check(prior and prior['checksum'] == digest(plan), 'conflict')
            if prior['status'] == 'approved':
                return
            changed = db.execute(
                """UPDATE calls SET status='approved', reviewed=?
                                    WHERE scope=? AND id=? AND status='generated' """,
                (now(), self.scope, prior['id']),
            )
            check(changed.rowcount == 1, 'review')

    def revoke(self, plan):
        self.ledger.verify(plan)
        with closing(self.connect()) as db, db:
            changed = db.execute(
                """UPDATE calls SET status='revoked', reviewed=?
                                    WHERE scope=? AND semantic IN (?,?) AND checksum=? AND status='approved' """,
                (now(), self.scope, self.slot(plan['facts']), plan['facts'], digest(plan)),
            )
            check(changed.rowcount == 1, 'review')

    def calls(self):
        with closing(self.connect()) as db:
            rows = db.execute(
                """SELECT intent,entity,status,reason,created,usage FROM calls
                                 WHERE scope=? ORDER BY id""",
                (self.scope,),
            ).fetchall()
            return [{**row, 'usage': json.loads(row['usage'] or 'null')} for row in rows]
