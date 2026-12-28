CREATE TABLE IF NOT EXISTS staff_activity (
    id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
    summary TEXT NOT NULL, reference INTEGER NOT NULL, kind TEXT NOT NULL,
    decision TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS latest_work ON staff_activity(actor,id);
CREATE INDEX IF NOT EXISTS work_source ON staff_activity(kind,reference);
