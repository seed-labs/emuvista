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

-- Candidate data lives in HRMS. Keep only a private browser-to-application index.
CREATE TABLE IF NOT EXISTS applications (
    visitor TEXT NOT NULL, opening TEXT NOT NULL, title TEXT NOT NULL,
    profile TEXT NOT NULL, email TEXT NOT NULL UNIQUE, applicant TEXT UNIQUE,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(visitor, opening)
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY, visitor TEXT NOT NULL, scene TEXT NOT NULL,
    prompt TEXT NOT NULL, answer TEXT NOT NULL, tokens INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS visitor_history ON conversations(visitor,scene,id);
CREATE TABLE IF NOT EXISTS customer_messages (
    id INTEGER PRIMARY KEY, customer TEXT NOT NULL, channel TEXT NOT NULL, subject TEXT NOT NULL,
    reference TEXT NOT NULL, opened INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS message_owner ON customer_messages(customer,id);

-- Immutable event snapshots, with a single retryable local draft per source.
-- Keep them out of wallet tables and never use them to authorize a transition.
CREATE TABLE IF NOT EXISTS handovers (
    id INTEGER PRIMARY KEY, source TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
    reference TEXT NOT NULL, title TEXT NOT NULL, actor TEXT NOT NULL,
    status TEXT NOT NULL, summary TEXT NOT NULL, links TEXT NOT NULL,
    focus TEXT NOT NULL, event INTEGER REFERENCES events(id),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    advice TEXT, tokens INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
    due INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS handover_source ON handovers(kind,reference,id);
CREATE INDEX IF NOT EXISTS handover_due ON handovers(due,id) WHERE advice IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS handover_event ON handovers(event) WHERE event IS NOT NULL;
