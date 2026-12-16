CREATE TABLE IF NOT EXISTS employees (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
    department TEXT NOT NULL, active INTEGER NOT NULL, initial_roles INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS office_initialization (
    version INTEGER PRIMARY KEY, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS mail (
    id INTEGER PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL REFERENCES employees,
    subject TEXT NOT NULL, body TEXT NOT NULL, opened INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS inbox ON mail(recipient, id);
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY, organizer TEXT NOT NULL REFERENCES employees, guest TEXT NOT NULL REFERENCES employees,
    subject TEXT NOT NULL, location TEXT NOT NULL, starts TEXT NOT NULL, ends TEXT NOT NULL,
    response TEXT NOT NULL DEFAULT '待回复'
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, details TEXT NOT NULL,
    owner TEXT NOT NULL REFERENCES employees, assignee TEXT NOT NULL REFERENCES employees,
    status TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS by_kind ON tasks(kind,status);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY, task INTEGER NOT NULL REFERENCES tasks, operator TEXT NOT NULL,
    action TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS postings (
    task INTEGER PRIMARY KEY REFERENCES tasks, payment TEXT UNIQUE NOT NULL REFERENCES payments
);
CREATE TABLE IF NOT EXISTS case_assignment (
    ticket INTEGER PRIMARY KEY REFERENCES cases, agent TEXT NOT NULL REFERENCES employees,
    category TEXT NOT NULL, note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checks (
    service TEXT PRIMARY KEY, status TEXT NOT NULL, observed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS api_calls (
    id INTEGER PRIMARY KEY, operator TEXT NOT NULL, method TEXT NOT NULL, result INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Public callers may follow only the tasks they submitted. Keep notes and staff
-- identities private. The same task is processed in the normal employee queue.
CREATE TABLE IF NOT EXISTS customer_requests (
    task INTEGER PRIMARY KEY REFERENCES tasks, customer TEXT NOT NULL,
    request_id TEXT UNIQUE NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS requests_by_customer ON customer_requests(customer, task);
CREATE TABLE IF NOT EXISTS outlets (
    store TEXT PRIMARY KEY REFERENCES stores, branch TEXT NOT NULL, clerk TEXT NOT NULL, channel TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS applications_registry (
    id TEXT PRIMARY KEY, store TEXT NOT NULL REFERENCES stores, developer TEXT NOT NULL,
    category TEXT NOT NULL, name TEXT NOT NULL, capability TEXT, trial INTEGER REFERENCES api_calls,
    UNIQUE(store,name)
);
CREATE TABLE IF NOT EXISTS app_versions (
    task INTEGER PRIMARY KEY REFERENCES tasks, app TEXT NOT NULL REFERENCES applications_registry,
    version TEXT NOT NULL, UNIQUE(app,version)
);
CREATE TABLE IF NOT EXISTS merchant_campaigns (
    task INTEGER PRIMARY KEY REFERENCES tasks, store TEXT NOT NULL REFERENCES stores,
    discount INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_steps (
    reference TEXT NOT NULL, step TEXT NOT NULL, result INTEGER NOT NULL,
    PRIMARY KEY(reference,step)
);
CREATE TABLE IF NOT EXISTS bank_orders (
    id TEXT PRIMARY KEY, customer TEXT NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL,
    amount INTEGER NOT NULL, state TEXT NOT NULL, loan INTEGER, task INTEGER REFERENCES tasks,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS service_orders (
    id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, item TEXT NOT NULL,
    other TEXT, parent TEXT REFERENCES service_orders, amount INTEGER NOT NULL,
    state TEXT NOT NULL, payer TEXT, payee TEXT, task INTEGER REFERENCES tasks,
    payload TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS service_history ON service_orders(actor,action,state);
CREATE INDEX IF NOT EXISTS related_services ON service_orders(parent);
CREATE TABLE IF NOT EXISTS preferences (
    actor TEXT NOT NULL, category TEXT NOT NULL, item TEXT NOT NULL, PRIMARY KEY(actor,category,item)
);

CREATE TABLE IF NOT EXISTS sale_terms (
    sale TEXT PRIMARY KEY REFERENCES payments, method TEXT NOT NULL, gross INTEGER NOT NULL,
    discount INTEGER NOT NULL, award INTEGER REFERENCES tasks, customer TEXT NOT NULL, shop TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payment_codes (
    code TEXT PRIMARY KEY, customer TEXT NOT NULL, expires TEXT NOT NULL,
    shop TEXT, amount INTEGER, sale TEXT UNIQUE, status TEXT NOT NULL
);
