from contextlib import contextmanager
import math
from pathlib import Path
import sqlite3
import time

from .model import Conflict


MAX_ATTEMPTS = 3


class Store:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def enqueue(self, prompt):
        with self.connection(write=True) as db:
            return db.execute(
                "INSERT INTO inbox(source, prompt, created_at) VALUES ('message', ?, ?)",
                (prompt, self.clock()),
            ).lastrowid

    def add_timer(self, label, prompt, delay, interval):
        with self.connection(write=True) as db:
            if db.execute("SELECT count(*) FROM timers WHERE active=1").fetchone()[0] >= 40:
                raise Conflict("There are 40 active timers. Cancel one before scheduling another.")
            return db.execute(
                "INSERT INTO timers(label, prompt, next_at, interval_seconds) VALUES (?, ?, ?, ?)",
                (label, prompt, self.clock() + delay, interval),
            ).lastrowid

    def cancel_timer(self, timer_id):
        with self.connection(write=True) as db:
            return db.execute("UPDATE timers SET active=0 WHERE id=?", (timer_id,)).rowcount > 0

    def fire_timers(self):
        with self.connection(write=True) as db:
            now = self.clock()
            due = db.execute(
                "SELECT * FROM timers WHERE active=1 AND next_at<=? ORDER BY next_at, id LIMIT 50",
                (now,),
            ).fetchall()
            for timer in due:
                scheduled = timer["next_at"]
                interval = timer["interval_seconds"]
                if interval:
                    # One catch-up event for a missed recurring window.
                    scheduled += math.floor((now - scheduled) / interval) * interval
                    db.execute("UPDATE timers SET next_at=? WHERE id=?", (scheduled + interval, timer["id"]))
                else:
                    db.execute("UPDATE timers SET active=0 WHERE id=?", (timer["id"],))
                db.execute(
                    """INSERT INTO inbox(source, prompt, timer_id, scheduled_at, created_at)
                       VALUES ('timer', ?, ?, ?, ?)""",
                    (timer["prompt"], timer["id"], scheduled, now),
                )
            return len(due)

    def claim(self, runner, lease_seconds):
        with self.connection(write=True) as db:
            now = self.clock()
            exhausted = db.execute(
                """UPDATE inbox SET status='failed', lease_until=NULL
                   WHERE status='running' AND lease_until<=? AND attempts>=? RETURNING id""",
                (now, MAX_ATTEMPTS),
            ).fetchall()
            for event in exhausted:
                self._out(db, event["id"], "error", "The worker could not finish after three attempts.")
            row = db.execute(
                """UPDATE inbox SET status='running', attempts=attempts+1, lease_until=?, runner=?
                   WHERE id=(
                       SELECT id FROM inbox WHERE status='queued'
                          OR (status='running' AND lease_until<=?)
                       ORDER BY id LIMIT 1
                   ) RETURNING *""",
                (now + lease_seconds, runner, now),
            ).fetchone()
            return dict(row) if row else None

    def finish(self, event, plan=None, error=None):
        with self.connection(write=True) as db:
            event_id = event["id"]
            updated = db.execute(
                """UPDATE inbox SET status=?, lease_until=NULL
                   WHERE id=? AND status='running' AND attempts=? AND lease_until>?""",
                ("failed" if error else "done", event_id, event["attempts"], self.clock()),
            )
            if updated.rowcount != 1:
                return False
            if error:
                self._out(db, event_id, "error", error)
                return True
            self._out(db, event_id, "reply", plan.reply)
            if plan.export:
                approval = db.execute(
                    "INSERT INTO approvals(event_id, filename, content, created_at) VALUES (?, ?, ?, ?)",
                    (event_id, plan.export.filename, plan.export.content, self.clock()),
                ).lastrowid
                self._out(db, event_id, "approval", f"Review export {plan.export.filename}.", approval)
            return True

    def _out(self, db, event_id, kind, text, approval=None):
        db.execute(
            "INSERT INTO outbox(event_id, kind, text, approval_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (event_id, kind, text, approval, self.clock()),
        )

    def decide(self, approval_id, status):
        if status not in ("approved", "denied"):
            raise ValueError("Unknown decision")
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if row is None:
                return None
            if row["status"] == status:
                return dict(row)
            if row["status"] != "pending":
                raise Conflict("A final decision already exists.")
            now = self.clock()
            db.execute("UPDATE approvals SET status=?, decided_at=? WHERE id=?", (status, now, approval_id))
            if status == "approved":
                db.execute(
                    "INSERT INTO artifacts(approval_id, filename, content, created_at) VALUES (?, ?, ?, ?)",
                    (approval_id, row["filename"], row["content"], now),
                )
            self._out(db, row["event_id"], "receipt", f"{status.title()} export {row['filename']}.", approval_id)
            return dict(row) | {"status": status, "decided_at": now}

    def artifact(self, approval_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM artifacts WHERE approval_id=?", (approval_id,)).fetchone()
            return dict(row) if row else None

    def save_memory(self, key, value):
        with self.connection(write=True) as db:
            if db.execute("SELECT count(*) FROM memory WHERE key<>?", (key,)).fetchone()[0] >= 40:
                raise Conflict("Memory is full. Delete a note before adding one.")
            db.execute(
                """INSERT INTO memory(key, value, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                (key, value, self.clock()),
            )

    def delete_memory(self, key):
        with self.connection(write=True) as db:
            return db.execute("DELETE FROM memory WHERE key=?", (key,)).rowcount > 0

    def runner_memory(self):
        with self.connection() as db:
            rows = db.execute("SELECT key, value FROM memory ORDER BY updated_at DESC, key LIMIT 12")
            return {row["key"]: row["value"] for row in rows}

    def snapshot(self):
        queries = {
            "inbox": "SELECT * FROM inbox ORDER BY id DESC LIMIT 40",
            "outbox": """SELECT o.*, a.status AS decision, a.filename, i.source, i.prompt AS event_prompt
                         FROM outbox o JOIN inbox i ON i.id=o.event_id
                         LEFT JOIN approvals a ON a.id=o.approval_id ORDER BY o.id DESC LIMIT 40""",
            "timers": "SELECT * FROM timers ORDER BY active DESC, next_at DESC, id DESC LIMIT 40",
            "memory": "SELECT * FROM memory ORDER BY updated_at DESC, key",
            "approvals": """SELECT * FROM approvals
                            ORDER BY (status='pending') DESC, id DESC LIMIT 40""",
        }
        with self.connection() as db:
            db.execute("BEGIN")
            state = {name: [dict(row) for row in db.execute(query)] for name, query in queries.items()}
            state["counts"] = {
                "inbox": db.execute("SELECT count(*) FROM inbox WHERE status IN ('queued', 'running')").fetchone()[0],
                "approvals": db.execute("SELECT count(*) FROM approvals WHERE status='pending'").fetchone()[0],
            }
            return state
