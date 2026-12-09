"""Connected-source configuration never persists literal credentials."""
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_custom_secret_header_requires_environment_reference(tmp_path, monkeypatch):
    monkeypatch.setenv('OPEN_KILN_ALLOWED_HOSTS', '127.0.0.1')
    with TestClient(create_app(tmp_path), raise_server_exceptions=False) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Secrets'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        result = c.post(base + '/sources', json={'name': 'Secret', 'kind': 'rest', 'config': {'url': 'http://127.0.0.1:1/', 'headers': {'X-Custom-Token': 'must-not-persist'}}})
        assert result.status_code == 400, result.text
        assert c.get(base + '/sources').json() == []


def test_malformed_source_headers_are_client_error(tmp_path, monkeypatch):
    monkeypatch.setenv('OPEN_KILN_ALLOWED_HOSTS', '127.0.0.1')
    with TestClient(create_app(tmp_path), raise_server_exceptions=False) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Headers'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        result = c.post(base + '/sources', json={'name': 'Bad', 'kind': 'rest', 'config': {'url': 'http://127.0.0.1:1/', 'headers': []}})
        assert result.status_code in (400, 422), result.text
