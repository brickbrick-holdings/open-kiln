"""Real file parsers and connector I/O, with an explicitly allowed local server."""
import io
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb
import openpyxl
import pytest
from fastapi.testclient import TestClient
from open_kiln.app import create_app


@pytest.mark.parametrize('extension', ['csv', 'json', 'jsonl', 'xlsx', 'parquet'])
def test_each_advertised_file_format_materializes_actual_rows(tmp_path, extension):
    rows = [{'id': 1, 'amount': 12.5}, {'id': 2, 'amount': 7.5}]
    if extension == 'csv':
        payload = b'id,amount\n1,12.5\n2,7.5\n'
    elif extension == 'json':
        payload = json.dumps(rows).encode()
    elif extension == 'jsonl':
        payload = '\n'.join(json.dumps(r) for r in rows).encode()
    elif extension == 'xlsx':
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(['id', 'amount'])
        sheet.append([1, 12.5])
        sheet.append([2, 7.5])
        stream = io.BytesIO()
        book.save(stream)
        payload = stream.getvalue()
    else:
        path = tmp_path / 'fixture.parquet'
        with duckdb.connect() as db:
            db.execute('COPY (SELECT 1 AS id, 12.5 AS amount UNION ALL SELECT 2, 7.5) TO ? (FORMAT PARQUET)', [str(path)])
        payload = path.read_bytes()
    with TestClient(create_app(data_dir=tmp_path / 'managed')) as client:
        workspace = client.post('/api/v1/workspaces', json={'name': extension}).json()['id']
        base = f'/api/v1/workspaces/{workspace}'
        imported = client.post(f'{base}/ingest/file', files={'file': (f'data.{extension}', payload)})
        assert imported.status_code < 300, imported.text
        dataset = imported.json()
        assert dataset['row_count'] == 2
        data = client.get(f'{base}/datasets/{dataset["id"]}').json()['rows']
        assert sorted(float(row['amount']) for row in data) == [7.5, 12.5]
        assert all(row['_lineage'] for row in data)


def test_sqlite_connector_and_webhook_persist_inputs(tmp_path, monkeypatch):
    source_path = tmp_path / 'source.sqlite'
    with sqlite3.connect(source_path) as db:
        db.execute('CREATE TABLE events (id INTEGER PRIMARY KEY, name TEXT)')
        db.execute("INSERT INTO events VALUES (1, 'Created')")
    monkeypatch.setenv('OPEN_KILN_ALLOWED_PATHS', str(tmp_path))
    monkeypatch.setenv('KILN_TEST_WEBHOOK_SECRET', 'test-only-webhook-secret')
    with TestClient(create_app(data_dir=tmp_path / 'managed')) as client:
        w = client.post('/api/v1/workspaces', json={'name': 'Connectors'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        source = client.post(f'{base}/sources', json={'name': 'Events', 'kind': 'sqlite',
            'config': {'path': str(source_path), 'table': 'events'}})
        assert source.status_code < 300, source.text
        synced = client.post(f'{base}/sources/{source.json()["id"]}/sync?sync=true')
        assert synced.status_code < 300, synced.text
        assert synced.json()['row_count'] == 1
        hook = client.post(f'{base}/sources', json={'name': 'Incoming', 'kind': 'webhook',
            'config': {'secret_env': 'KILN_TEST_WEBHOOK_SECRET'}}).json()
        target = f'{base}/sources/{hook["id"]}/webhook'
        assert client.post(target, json=[{'id': 2, 'name': 'Arrived'}]).status_code in (401, 403)
        accepted = client.post(target, json=[{'id': 2, 'name': 'Arrived'}],
            headers={'X-Webhook-Secret': 'test-only-webhook-secret'})
        assert accepted.status_code < 300, accepted.text
        assert accepted.json()['row_count'] == 1


def test_rest_connector_updates_incremental_state_only_after_materialization(tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        rows = [{'id': 1, 'value': 10}, {'id': 2, 'value': 20}]

        def do_GET(self):
            body = json.dumps({'records': self.rows}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv('OPEN_KILN_ALLOWED_HOSTS', '127.0.0.1')
    try:
        with TestClient(create_app(data_dir=tmp_path)) as client:
            w = client.post('/api/v1/workspaces', json={'name': 'REST'}).json()['id']
            base = f'/api/v1/workspaces/{w}'
            source = client.post(f'{base}/sources', json={'name': 'Public REST', 'kind': 'rest',
                'config': {'url': f'http://127.0.0.1:{server.server_port}/data', 'records_path': 'records',
                           'mode': 'upsert', 'primary_key': 'id'}}).json()
            first = client.post(f'{base}/sources/{source["id"]}/sync?sync=true')
            assert first.status_code < 300, first.text
            Handler.rows = [{'id': 2, 'value': 99}, {'id': 3, 'value': 30}]
            second = client.post(f'{base}/sources/{source["id"]}/sync?sync=true')
            assert second.status_code < 300, second.text
            assert second.json()['id'] == first.json()['id']
            assert second.json()['row_count'] == 3
            data = client.get(f'{base}/datasets/{second.json()["id"]}').json()['rows']
            assert {row['id']: row['value'] for row in data} == {1: 10, 2: 99, 3: 30}
            saved = client.get(f'{base}/sources').json()[0]
            assert saved['last_sync_at']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
