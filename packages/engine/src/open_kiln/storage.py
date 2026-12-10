"""SQLite metadata and immutable analytical tables in DuckDB."""
import json
import os
import sqlite3
import threading
import uuid
from typing import Protocol, ContextManager, runtime_checkable
from functools import wraps
from contextlib import contextmanager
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



@runtime_checkable
class StoreProtocol(Protocol):
    lock: ContextManager

    def put(self, kind, item, workspace=''): ...
    def get(self, kind, ident, workspace=None): ...
    def list(self, kind, workspace=''): ...
    def delete(self, kind, ident, workspace): ...
    def delete_workspace(self, workspace): ...
    def setting(self, key, default=None, *, workspace=None): ...
    def set_setting(self, key, value, *, workspace=None): ...
    def cache(self, key, value=None, *, workspace=None): ...
    def write_revision(self, revision_id, rows): ...
    def rows(self, revision_id, offset=0, limit=None): ...
    def write_snapshot(self, workspace, rows): ...
    def snapshot_rows(self, workspace, revision_id, offset=0, limit=None): ...
    def audit(self, workspace, operation, **details): ...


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

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path / 'metadata.sqlite', timeout=30)
        try:
            with db:
                db.execute('PRAGMA journal_mode=WAL')
                yield db
        finally:
            db.close()

    def put(self, kind, item, workspace=''):
        with self.lock, self.db() as db:
            db.execute('INSERT OR REPLACE INTO records VALUES(?,?,?,?)', (kind, item['id'], workspace, dumps(item)))
        return item

    def put_many(self, entries, workspace):
        """Publish related metadata together after the immutable data has been written."""
        if type(self).put is not Store.put:
            # Embedded stores may implement their own authorization/metadata hooks in put.
            for kind, item in entries:
                self.put(kind, item, workspace)
            return
        with self.lock, self.db() as db:
            db.executemany('INSERT OR REPLACE INTO records VALUES(?,?,?,?)',
                           [(kind, item['id'], workspace, dumps(item)) for kind, item in entries])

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

    def delete(self, kind, ident, workspace):
        with self.lock, self.db() as db:
            result = db.execute('DELETE FROM records WHERE kind=? AND id=? AND workspace=?', (kind, ident, workspace))
            if result.rowcount != 1:
                raise KeyError(f'{kind} not found')

    def delete_workspace(self, workspace):
        with self.lock, self.db() as db:
            revisions = db.execute("SELECT id FROM records WHERE workspace=? AND kind IN ('revision','review_snapshot')", (workspace,)).fetchall()
            file = self.path / 'datasets.duckdb'
            if file.exists():
                with duckdb.connect(str(file)) as warehouse:
                    warehouse.begin()
                    for (ident,) in revisions:
                        if len(ident) == 32 and all(c in '0123456789abcdef' for c in ident):
                            warehouse.execute(f'DROP TABLE IF EXISTS "revision_{ident}"')
                    if warehouse.execute("SELECT count(*) FROM information_schema.tables WHERE table_name='snapshots'").fetchone()[0]:
                        warehouse.execute('DELETE FROM snapshots WHERE workspace=?', (workspace,))
                    warehouse.commit()
            db.execute("DELETE FROM records WHERE workspace=? OR (kind='workspace' AND id=?)", (workspace, workspace))
            prefix = f'ws:{workspace}:'
            for table in ('settings', 'ai_cache'):
                db.execute(f'DELETE FROM {table} WHERE substr(key,1,?)=?', (len(prefix), prefix))

    def setting(self, key, default=None, *, workspace=None):
        key = f'ws:{workspace}:{key}' if workspace is not None else key
        with self.db() as db:
            row = db.execute('SELECT data FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value, *, workspace=None):
        key = f'ws:{workspace}:{key}' if workspace is not None else key
        with self.lock, self.db() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, dumps(value)))

    def cache(self, key, value=None, *, workspace=None):
        key = f'ws:{workspace}:{key}' if workspace is not None else key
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

    def rows(self, revision_id, offset=0, limit=None):
        if len(revision_id) != 32 or any(c not in '0123456789abcdef' for c in revision_id):
            raise ValueError('Invalid revision identifier')
        with self.lock, duckdb.connect(str(self.path / 'datasets.duckdb')) as db:
            values = db.execute(f'SELECT to_json(t) FROM "revision_{revision_id}" t LIMIT ? OFFSET ?', [limit, offset]).fetchall()
        return [json.loads(r[0]) for r in values]

    def write_snapshot(self, workspace, rows):
        """Store JSON without schema inference; mixed scalar types and missing keys matter for replay."""
        revision = uid()
        with self.lock, duckdb.connect(str(self.path / 'datasets.duckdb')) as db:
            db.execute('CREATE TABLE IF NOT EXISTS snapshots (workspace VARCHAR, revision VARCHAR, ordinal INTEGER, payload JSON)')
            db.execute('BEGIN')
            for start in range(0, len(rows), 1000):
                batch = [dumps(row) for row in rows[start:start + 1000]]
                db.execute('INSERT INTO snapshots SELECT ?, ?, ? + ordinal - 1, payload::JSON FROM unnest(?::VARCHAR[]) WITH ORDINALITY t(payload, ordinal)',
                           [workspace, revision, start, batch])
            db.execute('COMMIT')
        return revision

    def snapshot_rows(self, workspace, revision, offset=0, limit=None):
        with self.lock, duckdb.connect(str(self.path / 'datasets.duckdb')) as db:
            values = db.execute('SELECT payload FROM snapshots WHERE workspace=? AND revision=? ORDER BY ordinal LIMIT ? OFFSET ?',
                                [workspace, revision, limit, offset]).fetchall()
        return [json.loads(value) for value, in values]

    def audit(self, workspace, operation, **details):
        return self.put('audit', {'id': uid(), 'created_at': now(), 'operation': operation, **details}, workspace)
