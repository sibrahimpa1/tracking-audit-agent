"""SQLite store. One schema list plus numbered migrations. Records are JSON documents in typed collections, so each product
keeps its own domain model and still gets history, search by status and a single backup file."""
import contextlib
import json
import os
import sqlite3
import threading
import time

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS records (
        collection TEXT NOT NULL, id TEXT NOT NULL, status TEXT, data TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        PRIMARY KEY (collection, id))""",
    "CREATE INDEX IF NOT EXISTS records_status ON records (collection, status)",
    """CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL,
        idempotency_key TEXT UNIQUE, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 4, run_after REAL NOT NULL, last_error TEXT,
        result TEXT, created_at REAL NOT NULL, finished_at REAL)""",
    "CREATE INDEX IF NOT EXISTS jobs_due ON jobs (status, run_after)",
    """CREATE TABLE IF NOT EXISTS audit (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT NOT NULL, role TEXT,
        action TEXT NOT NULL, target TEXT, detail TEXT, prev_hash TEXT NOT NULL, hash TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)",
]


def _lease(db):
    if "lease_until" not in {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}:
        db.execute("ALTER TABLE jobs ADD COLUMN lease_until REAL")


def _append_only(db):
    for what in ("UPDATE", "DELETE"):
        db.execute(f"CREATE TRIGGER IF NOT EXISTS audit_no_{what.lower()} BEFORE {what} ON audit BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END")


def _deliveries(db):
    db.execute("CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, at REAL NOT NULL)")


# What changed after the first release, in order. A step runs once, in the same transaction as its number.
MIGRATIONS = [(8, _lease), (9, _append_only), (10, _deliveries)]


class Conflict(Exception):
    """Someone else saved the record first."""


class Store:
    def __init__(self, path=":memory:", clock=time.time):
        self.path, self.clock = path, clock
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=10000")
        if path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        self._depth = 0
        self.migrate()

    def migrate(self):
        with self.tx():
            for sql in SCHEMA:
                self.db.execute(sql)
            row = self.db.execute("SELECT version FROM schema_version").fetchone()
            if row is None:
                self.db.execute("INSERT INTO schema_version VALUES (?)", (len(SCHEMA),))
            done = self.db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
            if done > MIGRATIONS[-1][0]:
                raise RuntimeError(f"the database is at version {done}, newer than this release")
            for version, step in MIGRATIONS:
                if version > done:
                    step(self.db)
                    self.db.execute("UPDATE schema_version SET version=?", (version,))

    @contextlib.contextmanager
    def tx(self):
        """All or nothing. BEGIN IMMEDIATE takes the write lock up front, so a second process
        (API and worker share the file) waits instead of reading a row that is about to change."""
        with self.lock:
            if self._depth == 0:
                self.db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self.db.execute("ROLLBACK")
                raise
            self._depth -= 1
            if self._depth == 0:
                self.db.execute("COMMIT")

    def x(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args)

    # records
    def put(self, collection, id, data, status=None, expect_version=None):
        now = self.clock()
        with self.tx():
            row = self.db.execute("SELECT version FROM records WHERE collection=? AND id=?", (collection, id)).fetchone()
            if row is None:
                if expect_version:
                    raise Conflict(f"{collection}/{id} no longer exists")
                self.db.execute("INSERT INTO records VALUES (?,?,?,?,1,?,?)", (collection, id, status, json.dumps(data), now, now))
                return 1
            if expect_version is not None and row["version"] != expect_version:
                raise Conflict(f"{collection}/{id} changed (version {row['version']}, you had {expect_version})")
            self.db.execute("UPDATE records SET data=?, status=?, version=version+1, updated_at=? WHERE collection=? AND id=?",
                            (json.dumps(data), status, now, collection, id))
            return row["version"] + 1

    def get(self, collection, id):
        row = self.x("SELECT * FROM records WHERE collection=? AND id=?", (collection, id)).fetchone()
        return None if row is None else dict(json.loads(row["data"]), _status=row["status"], _version=row["version"])

    def last(self, collection, exclude_id=""):
        """The newest record, optionally skipping one id."""
        row = self.x("SELECT * FROM records WHERE collection=? AND id<>? ORDER BY created_at DESC, id DESC LIMIT 1", (collection, exclude_id)).fetchone()
        return None if row is None else dict(json.loads(row["data"]), _status=row["status"], _version=row["version"])

    def next_number(self, name, start=1):
        """A counter that never hands out the same number twice."""
        with self.tx():
            n = self.setting(f"counter:{name}", start - 1) + 1
            self.set_setting(f"counter:{name}", n)
            return n

    def list(self, collection, status=None, limit=None):
        q, a = "SELECT * FROM records WHERE collection=?", [collection]
        if status:
            q, a = q + " AND status=?", a + [status]
        rows = self.x(q + " ORDER BY created_at, id LIMIT ?", a + [-1 if limit is None else limit]).fetchall()
        return [dict(json.loads(r["data"]), _status=r["status"], _version=r["version"]) for r in rows]

    def page(self, collection, status=None, q="", limit=50, offset=0, newest=True):
        """One page of records and how many there are in all. q looks in the stored text."""
        where, a = "collection=?", [collection]
        if status:
            where, a = where + " AND status=?", a + [status]
        if q:
            like = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where, a = where + " AND LOWER(data) LIKE ? ESCAPE '\\'", a + [f"%{like}%"]
        order = "DESC" if newest else "ASC"
        rows = self.x(f"SELECT * FROM records WHERE {where} ORDER BY created_at {order}, id {order} LIMIT ? OFFSET ?", a + [limit, offset]).fetchall()
        total = self.x(f"SELECT COUNT(*) FROM records WHERE {where}", a).fetchone()[0]
        return {"items": [dict(json.loads(r["data"]), _id=r["id"], _status=r["status"], _version=r["version"]) for r in rows], "total": total, "limit": limit, "offset": offset}

    def drop(self, collection, id):
        self.x("DELETE FROM records WHERE collection=? AND id=?", (collection, id))

    def first_time(self, delivery):
        """True once per delivery ID, so a webhook that is sent again does nothing."""
        with self.tx():
            self.x("DELETE FROM deliveries WHERE at<?", (self.clock() - 30 * 86400,))
            return self.x("INSERT OR IGNORE INTO deliveries VALUES (?,?)", (delivery, self.clock())).rowcount == 1

    def counts(self, collection):
        return {r[0] or "none": r[1] for r in self.x("SELECT status, COUNT(*) FROM records WHERE collection=? GROUP BY status", (collection,))}

    # settings
    def setting(self, key, default=None):
        row = self.x("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row[0])

    def set_setting(self, key, value):
        self.x("INSERT INTO settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
               (key, json.dumps(value), self.clock()))
