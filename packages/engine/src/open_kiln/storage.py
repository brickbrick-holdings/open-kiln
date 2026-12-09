"""SQLite metadata and immutable analytical tables in DuckDB."""
import json
import os
import sqlite3
import threading
import uuid
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path
import duckdb


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid.uuid4().hex


def dumps(value):
    return json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)


def mutation(method):
    """Serialize the complete read/merge/write operation, not just the final put."""
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.store.lock:
            return method(self, *args, **kwargs)
    return locked


class Store:
    def __init__(self, data_dir):
        self.path = Path(data_dir).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS records (
                kind TEXT NOT NULL, id TEXT NOT NULL, workspace TEXT NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY(kind,id));
                CREATE INDEX IF NOT EXISTS record_workspace ON records(kind,workspace);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ai_cache (key TEXT PRIMARY KEY, data TEXT NOT NULL);''')
        try:
            os.chmod(self.path, 0o700)
            os.chmod(self.path / 'metadata.sqlite', 0o600)
        except OSError:
            pass  # Windows access is inherited from the user's OS app-data directory.

    def db(self):
        db = sqlite3.connect(self.path / 'metadata.sqlite', timeout=30)
        db.execute('PRAGMA journal_mode=WAL')
        return db

    def put(self, kind, item, workspace=''):
        with self.lock, self.db() as db:
            db.execute('INSERT OR REPLACE INTO records VALUES(?,?,?,?)', (kind, item['id'], workspace, dumps(item)))
        return item

    def get(self, kind, ident, workspace=None):
        with self.db() as db:
            row = db.execute('SELECT workspace,data FROM records WHERE kind=? AND id=?', (kind, ident)).fetchone()
        if not row or (workspace is not None and row[0] != workspace):
            raise KeyError(f'{kind} not found')
        return json.loads(row[1])

    def list(self, kind, workspace=''):
        with self.db() as db:
            rows = db.execute('SELECT data FROM records WHERE kind=? AND workspace=? ORDER BY rowid', (kind, workspace)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def setting(self, key, default=None):
        with self.db() as db:
            row = db.execute('SELECT data FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        with self.lock, self.db() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, dumps(value)))

    def cache(self, key, value=None):
        with self.lock, self.db() as db:
            if value is not None:
                db.execute('INSERT OR REPLACE INTO ai_cache VALUES(?,?)', (key, dumps(value)))
                return value
            row = db.execute('SELECT data FROM ai_cache WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def write_revision(self, revision_id, rows):
        # Names are generated UUIDs, never user-provided SQL identifiers.
        table = 'revision_' + revision_id
        staged = self.path / (revision_id + '.json')
        with self.lock:
            try:
                staged.write_text(dumps(rows), encoding='utf-8')
                with duckdb.connect(str(self.path / 'datasets.duckdb')) as db:
                    if rows:
                        db.execute(f'CREATE TABLE "{table}" AS SELECT * FROM read_json_auto(?, format=\'array\', maximum_object_size=33554432)', [str(staged)])
                    else:
                        db.execute(f'CREATE TABLE "{table}" (_lineage JSON)')
            finally:
                staged.unlink(missing_ok=True)

    def rows(self, revision_id):
        if len(revision_id) != 32 or any(c not in '0123456789abcdef' for c in revision_id):
            raise ValueError('Invalid revision identifier')
        with self.lock, duckdb.connect(str(self.path / 'datasets.duckdb')) as db:
            values = db.execute(f'SELECT to_json(t) FROM "revision_{revision_id}" t').fetchall()
        return [json.loads(r[0]) for r in values]

    def audit(self, workspace, operation, **details):
        return self.put('audit', {'id': uid(), 'created_at': now(), 'operation': operation, **details}, workspace)
