CREATE TABLE IF NOT EXISTS timers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL,
    prompt TEXT NOT NULL,
    next_at REAL NOT NULL,
    interval_seconds INTEGER,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('message', 'timer')),
    prompt TEXT NOT NULL,
    timer_id INTEGER REFERENCES timers(id),
    scheduled_at REAL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_until REAL,
    runner TEXT,
    UNIQUE (timer_id, scheduled_at)
);
CREATE INDEX IF NOT EXISTS inbox_work ON inbox (status, id);
CREATE INDEX IF NOT EXISTS timers_due ON timers (active, next_at);
CREATE TABLE IF NOT EXISTS memory (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL UNIQUE REFERENCES inbox(id),
    filename TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied')),
    created_at REAL NOT NULL,
    decided_at REAL
);
CREATE TABLE IF NOT EXISTS artifacts (
    approval_id INTEGER PRIMARY KEY REFERENCES approvals(id),
    filename TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES inbox(id),
    kind TEXT NOT NULL CHECK (kind IN ('reply', 'error', 'approval', 'receipt')),
    text TEXT NOT NULL,
    approval_id INTEGER REFERENCES approvals(id),
    created_at REAL NOT NULL
);
