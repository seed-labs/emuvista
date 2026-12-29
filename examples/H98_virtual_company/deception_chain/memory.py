"""Persist the original decision before publishing any part of the business change."""

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(os.environ.get('H98_DEFENSE_STATE') or '~/.local/state/h98-defense').expanduser().absolute()
OUTPUT = (
    Path(os.environ.get('EMUVISTA_H98_OUTPUT') or Path(__file__).resolve().parent.parent / 'output')
    .expanduser()
    .resolve()
)


def now():
    return datetime.now(UTC).isoformat(timespec='seconds')


class Memory:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS changes (
                topic TEXT PRIMARY KEY, event INTEGER UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
                origin TEXT NOT NULL, plan TEXT NOT NULL, receipt TEXT, approved INTEGER DEFAULT 0,
                created TEXT NOT NULL, reviewed TEXT
            );
            CREATE TABLE IF NOT EXISTS activity (
                seq INTEGER PRIMARY KEY, time TEXT NOT NULL, topic TEXT, action TEXT, detail TEXT
            );
            CREATE TABLE IF NOT EXISTS progress (id INTEGER PRIMARY KEY CHECK(id=1), after INTEGER);
            INSERT OR IGNORE INTO progress VALUES(1, 0);
        """)

    def log(self, topic, action, detail=''):
        with self.db:
            self.db.execute(
                'INSERT INTO activity(time, topic, action, detail) VALUES(?, ?, ?, ?)',
                (now(), topic, action, detail),
            )

    def after(self):
        return self.db.execute('SELECT after FROM progress').fetchone()[0]

    def advance(self, event):
        with self.db:
            self.db.execute('UPDATE progress SET after=max(after, ?)', (event,))

    def get(self, topic):
        row = self.db.execute('SELECT * FROM changes WHERE topic=?', (topic,)).fetchone()
        if row is None:
            return None
        return {**row, 'plan': json.loads(row['plan']), 'receipt': json.loads(row['receipt'] or 'null')}

    def all(self):
        return [self.get(row[0]) for row in self.db.execute('SELECT topic FROM changes ORDER BY event')]

    def approved(self, fingerprint):
        row = self.db.execute(
            """SELECT topic FROM changes WHERE approved=1 AND fingerprint=?
                                 AND receipt IS NOT NULL AND topic=origin ORDER BY event DESC LIMIT 1""",
            (fingerprint,),
        ).fetchone()
        return self.get(row[0]) if row else None

    def stage(self, topic, event, fingerprint, origin, plan):
        with self.db:
            self.db.execute(
                """INSERT INTO changes(topic, event, fingerprint, origin, plan, created)
                               VALUES(?, ?, ?, ?, ?, ?)""",
                (topic, event, fingerprint, origin, json.dumps(plan, ensure_ascii=False), now()),
            )

    def finish(self, topic, receipt):
        with self.db:
            self.db.execute(
                'UPDATE changes SET receipt=? WHERE topic=? AND receipt IS NULL',
                (json.dumps(receipt, ensure_ascii=False), topic),
            )

    def review(self, topic, keep):
        with self.db:
            result = self.db.execute(
                """UPDATE changes SET approved=?, reviewed=? WHERE topic=?
                                        AND origin=topic AND receipt IS NOT NULL""",
                (keep, now(), topic),
            )
            if result.rowcount != 1:
                raise ValueError('Only completed, original proposals are reviewable.')
        self.log(topic, 'approve' if keep else 'revoke')
