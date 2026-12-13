PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stores (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft', customer TEXT, contract TEXT,
    provider TEXT, scope TEXT, app TEXT, app_status TEXT NOT NULL DEFAULT 'draft',
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, original TEXT REFERENCES payments(id),
    payer TEXT NOT NULL, payee TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount > 0),
    description TEXT NOT NULL, status TEXT NOT NULL,
    receipt TEXT, batch INTEGER REFERENCES batches(id),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS refunds ON payments(original);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY, sales INTEGER NOT NULL, refunds INTEGER NOT NULL,
    checked INTEGER NOT NULL, differences INTEGER NOT NULL, operator TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, payment TEXT REFERENCES payments(id),
    message TEXT NOT NULL, reply TEXT, handler TEXT, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, reference TEXT NOT NULL,
    channel TEXT, message INTEGER, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS blocked (
    id TEXT PRIMARY KEY, reason TEXT NOT NULL
);
