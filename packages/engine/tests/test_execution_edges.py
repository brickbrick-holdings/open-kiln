"""Execution regressions: raw fidelity, join pinning, side-effect-free replay."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_revision_preserves_mixed_scalar_types_without_coercion(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Raw'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        d = c.post(base + '/ingest/rows', json={'name': 'Mixed', 'rows': [{'id': 1, 'value': 12}, {'id': 2, 'value': 'pending'}]}).json()
        values = c.get(base + '/datasets/' + d['id']).json()['rows']
        assert values[0]['value'] == 12 and values[1]['value'] == 'pending'


def test_join_replay_pins_right_revision_and_does_not_repeat_http(tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        calls = 0
        def do_POST(self):
            type(self).calls += 1
            payload = json.loads(self.rfile.read(int(self.headers['content-length'])))
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'received': payload}).encode())
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv('OPEN_KILN_ALLOWED_HOSTS', '127.0.0.1')
    try:
        with TestClient(create_app(tmp_path)) as c:
            w = c.post('/api/v1/workspaces', json={'name': 'Replay'}).json()['id']
            base = f'/api/v1/workspaces/{w}'
            left = c.post(base + '/ingest/rows', json={'name': 'L', 'rows': [{'id': 1, 'client': 'A'}]}).json()
            right = c.post(base + '/ingest/rows', json={'name': 'R', 'rows': [{'id': 'A', 'name': 'Original'}]}).json()
            flow = c.post(base + '/workflows', json={'name': 'Join and send', 'dataset_id': left['id'], 'nodes': [{'id': 'join', 'type': 'join', 'label': 'Join', 'inputs': [], 'config': {'dataset_id': right['id'], 'left_on': 'client', 'right_on': 'id', 'how': 'left'}}, {'id': 'post', 'type': 'http', 'execution_mode': 'auto', 'label': 'Send', 'inputs': ['join'], 'config': {'url': f'http://127.0.0.1:{server.server_port}/', 'method': 'POST', 'body_columns': ['name'], 'output_column': 'receipt'}}]}).json()
            run = c.post(base + '/workflows/' + flow['id'] + '/run?sync=true').json()
            assert run['status'] == 'completed', run
            c.post(base + '/ingest/rows', json={'name': 'R', 'dataset_id': right['id'], 'rows': [{'id': 'A', 'name': 'Changed'}]})
            replay = c.post(base + '/runs/' + run['id'] + '/replay?sync=true', json={}).json()
            assert replay['status'] == 'completed', replay
            assert replay['steps'][0]['output'][0]['name'] == 'Original'
            assert replay['steps'][1]['output'][0]['receipt']['received']['name'] == 'Original'
            assert Handler.calls == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


@pytest.mark.parametrize('query', ['hostaddr=127.0.0.1', 'host=127.0.0.1', 'service=hidden', 'options=-csearch_path%3Dpublic'])
def test_postgres_rejects_connection_overrides_before_connect(tmp_path, monkeypatch, query):
    monkeypatch.setenv('KILN_TEST_PG_DSN', 'postgresql://example.com/test?' + query)
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'PG'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        source = c.post(base + '/sources', json={'name': 'PG', 'kind': 'postgres', 'config': {'dsn_env': 'KILN_TEST_PG_DSN', 'table': 'events'}}).json()
        result = c.post(base + '/sources/' + source['id'] + '/sync?sync=true')
        assert result.status_code == 400, result.text
        assert 'not allowed' in result.json()['detail']
