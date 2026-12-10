"""Bounded file readers, immutable revisions and explicitly invoked connectors."""
import csv
import io
import json
import re
import sqlite3
import tempfile
from pathlib import Path
import duckdb
import openpyxl
from .storage import now, uid, mutation
from .security import MAX_BYTES, env_value, local_path, request_json, source_headers


def scalar(value):
    if value is None or not isinstance(value, str):
        return value
    if value == '':
        return None
    if value.lower() in ('true', 'false'):
        return value.lower() == 'true'
    if re.fullmatch(r'-?(0|[1-9][0-9]*)', value):
        return int(value)
    if re.fullmatch(r'-?(?:[0-9]+\.[0-9]*|[0-9]*\.[0-9]+)(?:[eE][+-]?[0-9]+)?', value):
        return float(value)
    return value


def parse_file(filename, data):
    if len(data) > MAX_BYTES:
        raise ValueError('File exceeds 25 MiB limit')
    ext = Path(filename or '').suffix.lower()
    if ext == '.csv':
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig')))
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError('CSV requires distinct column headers')
        rows = []
        for row in reader:
            if None in row:
                raise ValueError('CSV row has more fields than the header')
            rows.append({k: scalar(v) for k, v in row.items()})
    elif ext in ('.json', '.jsonl', '.ndjson'):
        text = data.decode('utf-8-sig')
        rows = [json.loads(line) for line in text.splitlines() if line.strip()] if ext != '.json' else json.loads(text)
        if isinstance(rows, dict):
            rows = rows.get('rows', [rows])
    elif ext == '.xlsx':
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            values = book.worksheets[0].iter_rows(values_only=True)
            headers = [str(x) if x is not None else '' for x in next(values)]
            if any(not x for x in headers) or len(headers) != len(set(headers)):
                raise ValueError('Excel requires distinct nonempty column headers')
            rows = []
            for row in values:
                rows.append({key: value.isoformat() if hasattr(value, 'isoformat') else value for key, value in zip(headers, row)})
                if len(rows) > 100000:
                    raise ValueError('Dataset exceeds 100,000 row limit')
        finally:
            book.close()
    elif ext == '.pdf':
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError('Encrypted PDFs must be decrypted before upload')
        if len(reader.pages) > 500:
            raise ValueError('PDF exceeds 500 page limit')
        rows = [{'id': i + 1, 'page': i + 1, 'filename': Path(filename).name, 'text': page.extract_text() or ''} for i, page in enumerate(reader.pages)]
        if not any(row['text'].strip() for row in rows):
            raise ValueError('PDF has no extractable text; scanned PDFs require OCR before upload')
    elif ext == '.eml':
        from email import policy
        from email.parser import BytesParser
        message = BytesParser(policy=policy.default).parsebytes(data)
        texts = []
        for part in message.walk():
            if part.get_content_type() == 'text/plain' and part.get_content_disposition() != 'attachment':
                texts.append(part.get_content())
        if not texts:
            raise ValueError('Email must contain a plain-text message body')
        rows = [{'id': 1, 'subject': str(message.get('Subject', '')), 'from': str(message.get('From', '')), 'to': str(message.get('To', '')), 'date': str(message.get('Date', '')), 'text': '\n'.join(texts)}]
    elif ext in ('.parquet', '.sqlite', '.sqlite3', '.db'):
        with tempfile.TemporaryDirectory(prefix='open-kiln-upload-') as tmp:
            path = Path(tmp) / ('upload' + ext)
            path.write_bytes(data)
            if ext == '.parquet':
                with duckdb.connect() as db:
                    result = db.execute('SELECT * FROM read_parquet(?) LIMIT 100001', [str(path)])
                    names = [c[0] for c in result.description]
                    rows = [dict(zip(names, row)) for row in result.fetchall()]
            else:
                with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                    tables = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
                    if len(tables) != 1:
                        raise ValueError('Uploaded SQLite database must contain one user table; use the SQLite connector to select a table')
                    table = tables[0][0].replace('"', '""')
                    result = db.execute(f'SELECT * FROM "{table}" LIMIT 100001')
                    names = [c[0] for c in result.description]
                    rows = [dict(zip(names, row)) for row in result.fetchall()]
    else:
        raise ValueError('Supported files: CSV, JSON, JSONL, XLSX, Parquet, SQLite, PDF and EML')
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('Input must contain an array of object records')
    if len(rows) > 100000:
        raise ValueError('Dataset exceeds 100,000 row limit')
    return rows


def schema(rows, primary_key=None):
    names = list(dict.fromkeys(k for row in rows for k in row if k != '_lineage'))
    result = []
    for name in names:
        vals = [r.get(name) for r in rows]
        kinds = set('boolean' if isinstance(v, bool) else 'integer' if isinstance(v, int) else 'number' if isinstance(v, float) else 'json' if isinstance(v, (dict, list)) else 'string' for v in vals if v is not None)
        typ = next(iter(kinds)) if len(kinds) == 1 else 'number' if kinds <= {'integer', 'number'} and kinds else 'string'
        result.append({'name': name, 'type': typ, 'nullable': any(v is None for v in vals), 'primary_key': name == primary_key})
    return result


def schema_diff(before, after):
    old, new = {c['name']: c for c in before}, {c['name']: c for c in after}
    return {'added': [c for name, c in new.items() if name not in old], 'removed': [c for name, c in old.items() if name not in new], 'changed': [{'name': name, 'before': old[name], 'after': c} for name, c in new.items() if name in old and old[name] != c]}


class Ingestion:
    def __init__(self, store):
        self.store = store

    @mutation
    def ingest(self, w, name, rows, primary_key=None, mode='replace', dataset_id=None, trusted=False, source=None,
               *, infer_primary_key=True, workflow_origin=None):
        self.store.get('workspace', w)
        if len(rows) > 100000 or any(not isinstance(r, dict) for r in rows):
            raise ValueError('Dataset must contain at most 100,000 object records')
        if not trusted and any('_lineage' in r for r in rows):
            raise ValueError('_lineage is engine-managed and cannot be supplied or overwritten')
        if any(not isinstance(k, str) or not k or len(k) > 200 for r in rows for k in r):
            raise ValueError('Column names must be nonempty strings of at most 200 characters')
        previous = self.store.get('dataset', dataset_id, w) if dataset_id else None
        if previous and name is None:
            name = previous['name']
        primary_key = primary_key or (previous or {}).get('primary_key')
        if infer_primary_key and not primary_key and rows:
            for candidate in [k for k in rows[0] if k == 'id' or k.endswith('_id')]:
                vals = [r.get(candidate) for r in rows]
                if all(v is not None and not isinstance(v, (dict, list)) for v in vals) and len({str(v) for v in vals}) == len(vals):
                    primary_key = candidate
                    break
        if mode == 'upsert' and not primary_key:
            raise ValueError('Upsert requires a primary key')
        d_id, revision_id = dataset_id or uid(), uid()
        new_rows = []
        for i, row in enumerate(rows):
            ref = {'dataset_id': d_id, 'revision_id': revision_id, 'row': i, **({'source_id': source} if source else {})}
            if workflow_origin:
                ref.update(run_id=workflow_origin['run_id'], node_id=workflow_origin['node_id'])
            new_rows.append({**row, '_lineage': [*row.get('_lineage', []), ref]})
        if previous and mode in ('append', 'upsert'):
            existing = self.store.rows(previous['revision_id'])
            if mode == 'append':
                new_rows = existing + new_rows
            else:
                existing_keys = [r.get(primary_key) for r in existing]
                if (any(v is None or isinstance(v, (dict, list)) for v in existing_keys)
                        or len({str(v) for v in existing_keys}) != len(existing_keys)):
                    raise ValueError('Existing rows must have a non-null, scalar and unique upsert key')
                merged = {str(r[primary_key]): r for r in existing}
                for row in new_rows:
                    if row.get(primary_key) is None or isinstance(row[primary_key], (dict, list)):
                        raise ValueError('Upsert row requires a non-null scalar primary key')
                    merged[str(row[primary_key])] = row
                new_rows = list(merged.values())
        if primary_key:
            keys = [r.get(primary_key) for r in new_rows]
            if any(v is None or isinstance(v, (dict, list)) for v in keys) or len({str(v) for v in keys}) != len(keys):
                raise ValueError('Primary key must be non-null, scalar and unique')
        if len(new_rows) > 100000:
            raise ValueError('Dataset exceeds 100,000 row limit')
        if previous and mode in ('append', 'upsert'):
            for index, row in enumerate(new_rows):
                history = row.get('_lineage', [])
                if history and history[-1].get('revision_id') == revision_id:
                    history[-1]['row'] = index
        columns = schema(new_rows, primary_key)
        if not new_rows and previous:
            columns = previous['schema']
        if hasattr(self, 'validate_revision'):
            self.validate_revision(w, d_id, new_rows)
        diff = schema_diff((previous or {}).get('schema', []), columns)
        stamp = now()
        item = {'id': d_id, 'workspace_id': w, 'name': name, 'row_count': len(new_rows), 'schema': columns, 'primary_key': primary_key, 'revision_id': revision_id, 'created_at': (previous or {}).get('created_at', stamp), 'updated_at': stamp, 'schema_diff': diff}
        revision = {'id': revision_id, 'dataset_id': d_id, 'row_count': len(new_rows), 'schema': columns, 'schema_diff': diff, 'created_at': stamp, 'parent_revision_id': (previous or {}).get('revision_id')}
        entries = [('revision', revision), ('dataset', item)]
        if workflow_origin:
            revision['workflow_origin'] = workflow_origin
            entries.append(('workflow_materialization', {**workflow_origin, 'dataset_id': d_id, 'revision_id': revision_id}))
        from .scheduler import revision_events
        events = revision_events(self.store, w, d_id, revision_id)
        entries.extend(events)
        with self.store.lock:
            self.store.write_revision(revision_id, new_rows)
            if hasattr(self.store, 'put_many'):
                self.store.put_many(entries, w)
            else:
                # The managed store's outer lock is a PostgreSQL transaction.
                for kind, record in entries:
                    self.store.put(kind, record, w)
        if events and getattr(self, 'notify_scheduler', None):
            self.notify_scheduler()
        return item

    def sync(self, w, source):
        source = self.store.get('source', source['id'], w)
        cfg, kind = source['config'], source['kind']
        if kind in ('rest', 'sheets'):
            data, content_type = request_json(cfg['url'], headers=source_headers(cfg))
            if kind == 'sheets' or 'csv' in content_type:
                rows = parse_file('export.csv', data)
            else:
                rows = json.loads(data)
                for key in cfg.get('records_path', '').split('.'):
                    if key:
                        rows = rows[int(key)] if isinstance(rows, list) else rows[key]
                if isinstance(rows, dict):
                    rows = [rows]
        elif kind == 'sqlite':
            path = local_path(cfg['path'])
            table = str(cfg['table']).replace('"', '""')
            with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                result = db.execute(f'SELECT * FROM "{table}" LIMIT 100001')
                names = [c[0] for c in result.description]
                rows = [dict(zip(names, row)) for row in result.fetchall()]
        elif kind == 'postgres':
            import psycopg
            from psycopg import sql
            from psycopg.conninfo import conninfo_to_dict
            from urllib.parse import urlparse
            from .security import destination
            dsn = env_value(cfg['dsn_env'])
            parsed = urlparse(dsn)
            if parsed.scheme not in ('postgres', 'postgresql') or not parsed.hostname:
                raise ValueError('Postgres DSN must use postgresql:// with an explicit host')
            try:
                options = conninfo_to_dict(dsn)
            except psycopg.Error:
                raise ValueError('Invalid Postgres DSN') from None
            actual_host = options.get('host', parsed.hostname)
            if any(k in options for k in ('hostaddr', 'service', 'options')) or actual_host != parsed.hostname or ',' in actual_host or ',' in options.get('port', '') or actual_host.startswith('/'):
                raise ValueError('Postgres DSN host overrides, hostaddr, services, options and multiple hosts are not allowed')
            checked, _, _ = destination(f'http://{actual_host}:{parsed.port or 5432}')
            hostaddr = urlparse(checked).hostname
            try:
                with psycopg.connect(dsn, hostaddr=hostaddr, connect_timeout=10) as db:
                    with db.cursor() as cur:
                        cur.execute(sql.SQL('SELECT * FROM {} LIMIT 100001').format(sql.Identifier(*cfg['table'].split('.'))))
                        rows = [dict(zip([c.name for c in cur.description], row)) for row in cur.fetchall()]
            except psycopg.Error:
                raise ValueError('Postgres connection or query failed; check server, environment DSN and table') from None
        else:
            raise ValueError('Webhook sources receive data through their webhook endpoint')
        # Fetch outside the mutation lock so queue submissions and cancellation
        # stay responsive while a remote service is answering. Merge against
        # the latest dataset and sync counter after taking the lock.
        with self.store.lock:
            source = self.store.get('source', source['id'], w)
            result = self.ingest(w, source['name'], rows, primary_key=cfg.get('primary_key'), mode=cfg.get('mode', 'upsert' if cfg.get('primary_key') else 'replace'), dataset_id=source.get('dataset_id'), source=source['id'])
            source.update(dataset_id=result['id'], last_sync_at=now(), last_error=None, sync_state={'revision_id': result['revision_id'], 'sync_count': source.get('sync_state', {}).get('sync_count', 0) + 1, 'row_count': result['row_count']})
            self.store.put('source', source, w)
            return result
